"""Offline domain snapshots. Source evidence and accepted state have separate heads."""

import json
from functools import cached_property, lru_cache
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter

from . import lifecycle, reviewer
from .contracts import DocumentInput, Identifier, StrictModel
from .database import Database
from .errors import WorkbenchError
from .text import digest

FORMAT = "domain-snapshot/1"
MAX_BYTES = 262144
_ID = TypeAdapter(Identifier)


class Snapshot(StrictModel):
    format: Literal["domain-snapshot/1"]
    canary: Identifier
    complete: bool
    member_count: int = Field(ge=0, le=1024)
    members: dict[Identifier, Annotated[str, Field(min_length=1, max_length=16384)]] = Field(
        max_length=1024
    )
    removed: list[Identifier] = Field(max_length=1024)

    @cached_property
    def state_sha256(self):
        # Recovery may encounter many visits to the same retained document.
        return _hash(self.members)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _parse(raw):
    try:
        if not isinstance(raw, bytes) or len(raw) > MAX_BYTES or b"\0" in raw:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        snapshot = Snapshot.model_validate(data)
        if len(set(snapshot.removed)) != len(snapshot.removed) or any(
            not text.strip() or "\0" in text for text in snapshot.members.values()
        ):
            raise ValueError
        # Reject unpaired surrogates, including escaped ones, before persistence.
        for value in snapshot.members.values():
            value.encode()
        return snapshot
    except (ValueError, RecursionError):
        raise WorkbenchError("INVALID_DOMAIN_SNAPSHOT") from None


def _hash(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def _external(target_id):
    return FORMAT + ":" + _ID.validate_python(target_id, strict=True)


def _target(source_id, target_id):
    return _ID.validate_python(source_id, strict=True), digest(_external(target_id).encode())


def _canary(value):
    return digest(_ID.validate_python(value, strict=True).encode())


def _assessment(snapshot, prior, expected):
    missing = (prior.members.keys() - snapshot.members.keys()) if prior else set()
    if digest(snapshot.canary.encode()) != expected:
        outcome = "canary_failed"
    elif not snapshot.complete or snapshot.member_count != len(snapshot.members):
        outcome = "incomplete"
    elif set(snapshot.removed) != missing:
        outcome = "removal_mismatch"
    else:
        outcome = "eligible"
    return snapshot.state_sha256, outcome, len(missing)


def _receipt(row):
    # The operation identifies the event, even when both endpoint hashes repeat.
    return _hash(
        [
            FORMAT,
            row["source_id"],
            row["external_key"],
            row["generation"],
            str(row["operation_id"]),
            row["previous_operation"] and str(row["previous_operation"]),
            row["previous_accepted"] and str(row["previous_accepted"]),
            row["document_id"],
            row["raw_sha256"],
            row["state_sha256"],
            row["canary_sha256"],
            row["outcome"],
            row["removed_count"],
        ]
    )


def _lock(conn, key):
    # READ COMMITTED gives the checks after the wait a fresh snapshot.
    if conn.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"] != (
        "read committed"
    ):
        raise WorkbenchError("OBSERVATION_ISOLATION_REQUIRED")
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,14))", (":".join(key),))


def _operation(conn, operation):
    return conn.execute(
        "SELECT * FROM ow.domain_history WHERE operation_id=%s", (operation,)
    ).fetchone()


def _heads(conn, key):
    latest = conn.execute(
        """SELECT operation_id,generation FROM ow.domain_history
        WHERE source_id=%s AND external_key=%s ORDER BY generation DESC LIMIT 1""",
        key,
    ).fetchone()
    current = conn.execute(
        "SELECT * FROM ow.domain_current WHERE source_id=%s AND external_key=%s", key
    ).fetchone()
    return latest, current


def _result(row, replayed=None):
    return {
        "operation_id": str(row["operation_id"]),
        "document_id": row["document_id"],
        "evidence_sha256": row["raw_sha256"],
        "generation": row["generation"],
        "state_sha256": row["state_sha256"],
        "previous_operation": row["previous_operation"] and str(row["previous_operation"]),
        "previous_accepted": row["previous_accepted"] and str(row["previous_accepted"]),
        "outcome": row["outcome"],
        "removed_count": row["removed_count"],
        "receipt_sha256": row["receipt_sha256"],
        **({"replayed": replayed} if replayed is not None else {}),
    }


def record(db, store, raw, *, source_id, target_id, operation_id, after, canary):
    """Record a fresh, explicitly ordered observation, including failed source checks."""
    key = _target(source_id, target_id)
    operation = UUID(operation_id)
    previous = None if after == "first" else UUID(after)
    expected = _canary(canary)
    snapshot = _parse(raw)
    raw_sha = digest(raw)
    doc = DocumentInput(
        source_id=source_id,
        external_id=_external(target_id),
        title=target_id,
        text=raw.decode(),
    )
    with store.transaction(db) as conn:
        _lock(conn, key)
        lifecycle.assert_key_visible(conn, *key)
        old = _operation(conn, operation)
        if old:
            if (
                (old["source_id"], old["external_key"]) != key
                or old["previous_operation"] != previous
                or old["raw_sha256"] != raw_sha
                or old["canary_sha256"] != expected
                or old["receipt_sha256"] != _receipt(old)
            ):
                raise WorkbenchError("OBSERVATION_CONFLICT")
            return _result(old, True)
        latest, current = _heads(conn, key)
        if (latest and latest["operation_id"]) != previous:
            raise WorkbenchError("STALE_OBSERVATION")
        prior = _parse(store.get(current["raw_sha256"])) if current else None
        state, outcome, removed = _assessment(snapshot, prior, expected)
        store.put(raw)
        document = Database.ingest_stored(
            conn, doc, raw_sha, raw_sha, FORMAT, store=store, observed_current=True
        )
        row = dict(
            operation_id=operation,
            source_id=source_id,
            external_key=key[1],
            generation=latest["generation"] + 1 if latest else 1,
            previous_operation=previous,
            previous_accepted=current and current["operation_id"],
            document_id=document,
            raw_sha256=raw_sha,
            state_sha256=state,
            canary_sha256=expected,
            outcome=outcome,
            removed_count=removed,
        )
        row["receipt_sha256"] = _receipt(row)
        conn.execute(
            """INSERT INTO ow.domain_observations
            (operation_id,source_id,external_key,generation,previous_operation,previous_accepted,
             document_id,state_sha256,canary_sha256,outcome,removed_count,receipt_sha256)
            VALUES (%(operation_id)s,%(source_id)s,%(external_key)s,%(generation)s,
            %(previous_operation)s,%(previous_accepted)s,%(document_id)s,%(state_sha256)s,
            %(canary_sha256)s,%(outcome)s,%(removed_count)s,%(receipt_sha256)s)""",
            row,
        )
        lifecycle.assert_key_visible(conn, *key)
        return _result(row, False)


def accept(
    db, store, operation_id, receipt_sha256, *, source_id, target_id, canary, confirm_removals=False
):
    """Revalidate a reviewed occurrence. Replaying a receipt never selects it again."""
    if not store.read_only:
        raise WorkbenchError("READ_ONLY_EVIDENCE_REQUIRED")
    operation = UUID(operation_id)
    expected = _canary(canary)
    key = _target(source_id, target_id)
    with store.transaction(db) as conn:
        reviewer.validate_connection(conn)
        _lock(conn, key)
        row = _operation(conn, operation)
        if not row or (row["source_id"], row["external_key"]) != key:
            raise WorkbenchError("OBSERVATION_NOT_FOUND")
        if (
            row["receipt_sha256"] != receipt_sha256
            or _receipt(row) != receipt_sha256
            or row["canary_sha256"] != expected
        ):
            raise WorkbenchError("OBSERVATION_RECEIPT_MISMATCH")
        if row["outcome"] != "eligible":
            raise WorkbenchError("OBSERVATION_NOT_ELIGIBLE")
        if confirm_removals is not bool(row["removed_count"]):
            raise WorkbenchError("OBSERVATION_REMOVAL_DECISION_REQUIRED")
        if row["accepted_at"] is not None:
            return {**_result(row, True), "accepted": True}
        latest, current = _heads(conn, key)
        if (
            not latest
            or latest["operation_id"] != operation
            or (current and current["operation_id"]) != row["previous_accepted"]
        ):
            raise WorkbenchError("STALE_OBSERVATION")
        snapshot = _parse(store.get(row["raw_sha256"]))
        prior = _parse(store.get(current["raw_sha256"])) if current else None
        if _assessment(snapshot, prior, expected) != (
            row["state_sha256"],
            row["outcome"],
            row["removed_count"],
        ):
            raise WorkbenchError("OBSERVATION_RECEIPT_MISMATCH")
        conn.execute(
            """INSERT INTO ow.domain_acceptances(operation_id,receipt_sha256,confirm_removals)
            VALUES (%s,%s,%s)""",
            (operation, receipt_sha256, confirm_removals),
        )
        return {**_result(row, False), "accepted": True}


def history(db, source_id, target_id, *, before=None, limit=20):
    key = _target(source_id, target_id)
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or (before is not None and (type(before) is not int or not 1 <= before < 2**63))
    ):
        raise WorkbenchError("INVALID_OBSERVATION_PAGE")
    with db.connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        reviewer.validate_connection(conn)
        latest, current = _heads(conn, key)
        rows = conn.execute(
            """SELECT h.*,
            CASE WHEN h.accepted_at IS NULL THEN NULL
                 WHEN h.previous_accepted IS NULL THEN 'initial'
                 WHEN h.state_sha256=p.state_sha256 THEN 'unchanged'
                 ELSE 'changed' END AS transition
            FROM ow.domain_history h LEFT JOIN ow.domain_history p
              ON p.operation_id=h.previous_accepted AND p.source_id=h.source_id
              AND p.external_key=h.external_key
            WHERE h.source_id=%s AND h.external_key=%s
            AND (%s::bigint IS NULL OR h.generation<%s) ORDER BY h.generation DESC LIMIT %s""",
            (*key, before, before, limit + 1),
        ).fetchall()
        # A retention deadline can pass between statements without a policy write.
        if latest and not _operation(conn, latest["operation_id"]):
            raise WorkbenchError("DOCUMENT_RETIRED_OR_EXPIRED")
        return {
            "latest": latest and str(latest["operation_id"]),
            "current": current and str(current["operation_id"]),
            "current_document_id": current and current["document_id"],
            "current_generation": current and current["generation"],
            "observations": [
                {
                    **_result(row),
                    "transition": row["transition"],
                    "observed_at": row["observed_at"],
                    "accepted_at": row["accepted_at"],
                }
                for row in rows[:limit]
            ],
            "next_before": rows[limit - 1]["generation"] if len(rows) > limit else None,
        }


def verify_history(conn):
    """Check the entire accepted chain that this transaction sees, one stream at a time."""
    error = WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")
    key = latest = current = None

    # A document can have many observations. Read its body once, not once for each.
    @lru_cache(maxsize=8)
    def state(document_id):
        body = conn.execute(
            "SELECT body FROM ow.documents WHERE document_id=%s", (document_id,)
        ).fetchone()["body"]
        return _parse(body.encode())

    with conn.cursor(name="observation_history") as cursor:
        cursor.itersize = 64
        cursor.execute(
            "SELECT row_to_json(o) AS row, row_to_json(a) AS decision, d.source_id, "
            "d.external_key, d.title, s.source_id AS snapshot_source, s.extractor, "
            "s.raw_sha256, s.text_sha256 FROM ow.domain_observations o "
            "JOIN ow.documents d USING (document_id) "
            "JOIN ow.snapshots s USING (snapshot_id) "
            "LEFT JOIN ow.domain_acceptances a USING (operation_id) "
            "ORDER BY o.source_id, o.external_key, o.generation"
        )
        for item in cursor:
            row, decision = item["row"], item["decision"]
            if key != (row["source_id"], row["external_key"]):
                key = row["source_id"], row["external_key"]
                latest = current = None
            prior, previous = current if current else (None, None)
            if (
                key != (item["source_id"], item["external_key"])
                or key != _target(item["source_id"], item["title"])
                or item["snapshot_source"] != key[0]
                or item["extractor"] != FORMAT
                or item["raw_sha256"] != item["text_sha256"]
                or row["generation"] != (latest["generation"] + 1 if latest else 1)
                or row["previous_operation"] != (latest and latest["operation_id"])
                or row["previous_accepted"] != (prior and prior["operation_id"])
                or row["receipt_sha256"] != _receipt({**row, "raw_sha256": item["raw_sha256"]})
            ):
                raise error
            snapshot = state(row["document_id"])
            if _assessment(snapshot, previous, row["canary_sha256"]) != (
                row["state_sha256"],
                row["outcome"],
                row["removed_count"],
            ):
                raise error
            latest = row
            if decision:
                if (
                    row["outcome"] != "eligible"
                    or decision["receipt_sha256"] != row["receipt_sha256"]
                    or decision["confirm_removals"] is not bool(row["removed_count"])
                ):
                    raise error
                current = row, snapshot
