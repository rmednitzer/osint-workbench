"""Explicit pruning of collection run history; every evidence reference stays."""

import base64
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import AwareDatetime, TypeAdapter

from . import record_purge, recovery
from .contracts import Identifier
from .errors import WorkbenchError
from .text import digest

# One step reads at most this many runs, prunable or not, so its time and the time it
# holds the exclusive lock do not grow with the history. A preservation hold waits 5 s.
MAX_SCAN = 50_000
_BATCH = 10_000
MAX_DAYS = 3650
# A run goes if it ended before the cutoff and names no object, or if an earlier run
# of its source names the same object. The first run of each body therefore stays, so
# garbage collection and checkpoints see the same references, also after a later purge
# removes a snapshot of that body. Newer runs never change which rows are first.
# OFFSET 0 keeps one index probe for each run. A join would read the whole history of
# the source before the first row.
_SCAN = """SELECT r.run_id::text AS run_id,r.started_at,
  r.status<>'running' AND coalesce(r.finished_at,r.started_at)<%s
  AND (r.raw_sha256 IS NULL OR EXISTS (
    SELECT 1 FROM ow.collection_runs o
    WHERE o.source_id=r.source_id AND o.raw_sha256=r.raw_sha256
      AND (o.started_at,o.run_id)<(r.started_at,r.run_id) OFFSET 0)) AS prunable
FROM ow.collection_runs r
WHERE r.source_id=%s AND r.started_at<%s AND (r.started_at,r.run_id)>(%s::timestamptz,%s::uuid)
ORDER BY r.started_at,r.run_id LIMIT %s"""
_START = ("-infinity", "00000000-0000-0000-0000-000000000000")
# The place where a step stopped: source, start time and identifier of the last run read.
_POSITION = TypeAdapter(tuple[Identifier, AwareDatetime, UUID])


def _position(after):
    if after is None:
        return "", *_START
    try:
        source, started, run = _POSITION.validate_json(base64.urlsafe_b64decode(after))
    except ValueError:
        raise WorkbenchError("INVALID_RUN_PRUNE_REQUEST") from None
    return source, started, str(run)


def _selection(conn, cutoff, after, start):
    """Read runs by source and start; return the prunable ones and where the step stopped."""
    dataset = conn.execute("SELECT dataset_id::text AS id FROM ow.lifecycle_control").fetchone()
    first, started, run = start
    sources = conn.execute(
        "SELECT source_id FROM ow.sources WHERE source_id>=%s ORDER BY source_id", (first,)
    ).fetchall()
    if after is not None and (not sources or sources[0]["source_id"] != first):
        raise WorkbenchError("INVALID_RUN_PRUNE_REQUEST")
    runs, left, stopped = [], MAX_SCAN, None
    for source in (row["source_id"] for row in sources):
        place = (started, run) if source == first else _START
        while left:
            wanted = min(_BATCH, left)
            rows = conn.execute(_SCAN, (cutoff, source, cutoff, *place, wanted)).fetchall()
            runs += [row["run_id"] for row in rows if row["prunable"]]
            left -= len(rows)
            if rows:
                place = (rows[-1]["started_at"], rows[-1]["run_id"])
            if len(rows) < wanted:
                break
        if not left:
            value = [source, place[0].isoformat(), place[1]]
            stopped = base64.urlsafe_b64encode(recovery._json(value)).decode()
            break
    reviewed = {
        "kind": "collection_run_prune",
        "dataset_id": dataset["id"],
        "cutoff": cutoff.isoformat(),
        "after": after,
        "runs": runs,
    }
    return runs, stopped, digest(recovery._json(reviewed))


def plan(db, older_than_days, after=None):
    """Preview. The digest binds the dataset, the cutoff, the start and the exact rows."""
    if type(older_than_days) is not int or not 1 <= older_than_days <= MAX_DAYS:
        raise WorkbenchError("INVALID_RUN_PRUNE_REQUEST")
    start = _position(after)
    with db.connect(lifecycle_exclusive=True) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        record_purge._admit(conn)
        now = conn.execute("SELECT transaction_timestamp() AS t").fetchone()["t"]
        cutoff = now.astimezone(UTC) - timedelta(days=older_than_days)
        runs, stopped, sha = _selection(conn, cutoff, after, start)
    return {
        "cutoff": cutoff.isoformat(),
        "runs": len(runs),
        "next": stopped,
        "sha256": sha,
    }


def apply(db, cutoff, expected_sha, after=None):
    try:
        cutoff = TypeAdapter(AwareDatetime).validate_python(cutoff).astimezone(UTC)
    except (ValueError, TypeError, OverflowError):
        raise WorkbenchError("INVALID_RUN_PRUNE_REQUEST") from None
    # History of the last day always stays.
    if cutoff > datetime.now(UTC) - timedelta(days=1):
        raise WorkbenchError("INVALID_RUN_PRUNE_REQUEST")
    start = _position(after)
    with db.connect(lifecycle_exclusive=True) as conn:
        record_purge._admit(conn)
        runs, stopped, sha = _selection(conn, cutoff, after, start)
        if sha != expected_sha:
            raise WorkbenchError("RUN_PRUNE_STALE_PLAN")
        deleted = conn.execute(
            "DELETE FROM ow.collection_runs WHERE run_id=ANY(%s::uuid[])", (runs,)
        ).rowcount
        if deleted != len(runs):
            raise WorkbenchError("RUN_PRUNE_CHANGED_DURING_APPLY")
    return {"runs_deleted": deleted, "next": stopped, "cas_objects_deleted": 0}
