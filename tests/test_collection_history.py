"""Pruning of collection run history on disposable native PostgreSQL only."""

import base64
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from importlib.resources import files

import psycopg
import pytest

from osint_workbench import collection_history, garbage_collection, recovery
from osint_workbench.database import MIGRATIONS, Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from tests.test_garbage_collection import orphan
from tests.test_record_purge import apply as purge
from tests.test_record_purge import change
from tests.test_record_purge import context as context
from tests.test_recovery import _input, isolated, legacy_item, policy_arguments
from tests.test_recovery import destination as destination

pytestmark = pytest.mark.integration


def run(context, name, raw, days, *, status="succeeded", source="fixture"):
    """One run that started and ended `days` ago."""
    identifier = uuid.uuid5(uuid.NAMESPACE_OID, name)
    ended = None if status == "running" else datetime.now(UTC) - timedelta(days=days)
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.sources(source_id) VALUES (%s) ON CONFLICT DO NOTHING", (source,)
        )
        conn.execute(
            "INSERT INTO ow.collection_runs(run_id,source_id,status,raw_sha256,started_at,"
            "finished_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (identifier, source, status, raw, datetime.now(UTC) - timedelta(days=days), ended),
        )
    return str(identifier)


def remaining(database):
    with database.connect() as conn:
        rows = conn.execute("SELECT run_id::text AS id FROM ow.collection_runs").fetchall()
    return {r["id"] for r in rows}


def references(context):
    with context["admin"].connect() as conn:
        return garbage_collection._state(conn)[2]


def history(context):
    """A snapshot body, a body that only runs name, failures and a running row."""
    store = context["store"]
    document = context["writer"].ingest(_input(), b"kept feed", store)
    held, only_runs = digest(b"kept feed"), store.put(b"feed that only runs name")
    kept, gone = set(), set()
    for source in ("fixture", "second"):
        kept.add(run(context, source + "first", only_runs, 90, source=source))
        gone.add(run(context, source + "again", only_runs, 80, source=source))
    kept.add(run(context, "snapshot-first", held, 70))
    gone.add(run(context, "snapshot-again", held, 60))
    gone.add(run(context, "failed", None, 50, status="failed"))
    kept.add(run(context, "recent", only_runs, 2))
    kept.add(run(context, "recent-failure", None, 2, status="failed"))
    kept.add(run(context, "running", None, 90, status="running"))
    return document, kept, gone


def test_prune_keeps_every_reference_and_the_checkpoint_brings_no_run_back(
    context, destination, tmp_path
):
    _, kept, gone = history(context)
    before = references(context)
    preview = collection_history.plan(context["purger"], 30)
    assert preview["runs"] == len(gone) and preview["next"] is None
    assert remaining(context["admin"]) == kept | gone
    # A collection after the preview leaves the reviewed rows the same.
    kept.add(run(context, "between", digest(b"kept feed"), 0))
    result = collection_history.apply(context["purger"], preview["cutoff"], preview["sha256"])
    assert result == {"runs_deleted": len(gone), "next": None, "cas_objects_deleted": 0}
    assert remaining(context["admin"]) == kept
    assert references(context) == before
    path = tmp_path / "pruned.owcp"
    sha = recovery.checkpoint(context["admin"], context["store"], path)["sha256"]
    recovery.restore(
        Database(destination["admin"]),
        path,
        sha,
        tmp_path / "restored",
        **policy_arguments(context["roles"], path),
    )
    assert remaining(Database(destination["admin"])) == kept


def test_changing_bodies_survive_pruning_and_orphan_cleanup(context, tmp_path):
    store, admin, purger = context["store"], context["admin"], context["purger"]
    # All files are old enough for collection. Only the runs name these bodies.
    bodies = {orphan(store, data)[0]: data for data in (b"one", b"two", b"three")}
    shared = digest(b"one")
    kept = {run(context, "stable-first", shared, 120, source="stable")}
    for i, key in enumerate(bodies):
        kept.add(run(context, f"changing-{i}", key, 120 - i, source="changing"))
        run(context, f"repeat-{i}", shared, 110 - i, source="stable")
    _, unreferenced = orphan(store)

    preview = collection_history.plan(purger, 90)
    result = collection_history.apply(purger, preview["cutoff"], preview["sha256"])
    assert result == {"runs_deleted": 3, "next": None, "cas_objects_deleted": 0}
    assert remaining(admin) == kept

    path = tmp_path / "old.owgc"
    batch = garbage_collection.plan(admin, store, path, operation_id="old", batch=True)
    assert batch["objects"] == 1 and not batch["more"]
    garbage_collection.apply(admin, store, path, batch["sha256"], tmp_path / "journal")
    assert not unreferenced.exists()
    assert {key: store.get(key) for key in bodies} == bodies


def test_first_run_of_a_body_survives_the_purge_of_its_snapshot(context):
    document, kept, _ = history(context)
    preview = collection_history.plan(context["purger"], 30)
    collection_history.apply(context["purger"], preview["cutoff"], preview["sha256"])
    change(context, document, "retire")
    purge(context, document)
    assert digest(b"kept feed") in references(context)
    assert remaining(context["admin"]) == kept


@pytest.mark.parametrize("limit,batch", [(2, 10), (5, 2)])
def test_prune_refuses_a_stale_preview_and_works_in_bounded_steps(
    context, monkeypatch, limit, batch
):
    _, kept, gone = history(context)
    monkeypatch.setattr(collection_history, "MAX_SCAN", limit)
    monkeypatch.setattr(collection_history, "_BATCH", batch)
    preview = collection_history.plan(context["purger"], 30)
    assert preview["runs"] <= limit and preview["next"]
    with pytest.raises(WorkbenchError, match="^RUN_PRUNE_STALE_PLAN$"):
        collection_history.apply(context["purger"], preview["cutoff"], "0" * 64)
    assert remaining(context["admin"]) == kept | gone
    # The steps cross both sources, and each applies the rows of its own preview.
    deleted, after, steps = 0, None, 0
    while True:
        preview = collection_history.plan(context["purger"], 30, after)
        step = collection_history.apply(
            context["purger"], preview["cutoff"], preview["sha256"], after
        )
        deleted, steps = deleted + step["runs_deleted"], steps + 1
        assert step["runs_deleted"] == preview["runs"] <= limit
        assert step["next"] == preview["next"]
        if preview["runs"]:
            with pytest.raises(WorkbenchError, match="^RUN_PRUNE_STALE_PLAN$"):
                collection_history.apply(
                    context["purger"], preview["cutoff"], preview["sha256"], after
                )
        after = step["next"]
        if after is None:
            break
    # Eight runs started before the cutoff.
    assert steps == 8 // limit + 1 and deleted == len(gone)
    assert remaining(context["admin"]) == kept


def test_prune_preview_binds_its_start_and_refuses_an_unknown_one(context, monkeypatch):
    _, kept, gone = history(context)
    with monkeypatch.context() as patch:
        patch.setattr(collection_history, "MAX_SCAN", 1)
        step = collection_history.plan(context["purger"], 30)
    # The first run stays, so both starts select the same rows.
    preview = collection_history.plan(context["purger"], 30)
    other = collection_history.plan(context["purger"], 30, step["next"])
    assert step["runs"] == 0 and preview["runs"] == other["runs"] == len(gone)
    with pytest.raises(WorkbenchError, match="^RUN_PRUNE_STALE_PLAN$"):
        collection_history.apply(
            context["purger"], preview["cutoff"], preview["sha256"], step["next"]
        )
    for source in ("absent", "zzz"):
        place = [source, "2026-01-01T00:00:00Z", str(uuid.NAMESPACE_OID)]
        after = base64.urlsafe_b64encode(json.dumps(place).encode()).decode()
        with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
            collection_history.plan(context["purger"], 30, after)
        with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
            collection_history.apply(context["purger"], preview["cutoff"], preview["sha256"], after)
    assert remaining(context["admin"]) == kept | gone


def test_prune_preview_of_another_dataset_is_stale(context):
    _, kept, gone = history(context)
    preview = collection_history.plan(context["purger"], 30)
    with context["admin"].connect() as conn:
        conn.execute("UPDATE ow.lifecycle_control SET dataset_id=gen_random_uuid()")
    with pytest.raises(WorkbenchError, match="^RUN_PRUNE_STALE_PLAN$"):
        collection_history.apply(context["purger"], preview["cutoff"], preview["sha256"])
    assert remaining(context["admin"]) == kept | gone


@pytest.mark.parametrize("role", ["writer", "reader", "lifecycle", "collector"])
def test_only_the_purge_operator_prunes_runs(context, role):
    _, kept, gone = history(context)
    preview = collection_history.plan(context["purger"], 30)
    other = Database(context["roles"][role])
    with pytest.raises(WorkbenchError, match="^PURGE_OPERATOR_REQUIRED$"):
        collection_history.plan(other, 30)
    with pytest.raises(WorkbenchError, match="^PURGE_OPERATOR_REQUIRED$"):
        collection_history.apply(other, preview["cutoff"], preview["sha256"])
    assert remaining(context["admin"]) == kept | gone


@pytest.mark.parametrize(
    "cutoff",
    [datetime.now(UTC).isoformat(), "2020-01-01T00:00:00", "yesterday", None],
)
def test_prune_refuses_invalid_requests_before_any_connection(cutoff):
    database = Database("host=database.invalid")
    with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
        collection_history.apply(database, cutoff, "0" * 64)
    for days in (0, True, collection_history.MAX_DAYS + 1, None):
        with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
            collection_history.plan(database, days)


@pytest.mark.parametrize(
    "position",
    [
        None,
        [],
        ["fixture", "2026-01-01T00:00:00", str(uuid.NAMESPACE_OID)],
        ["fixture", "2026-01-01T00:00:00Z", "1' OR true"],
        ["fixture\0", "2026-01-01T00:00:00Z", str(uuid.NAMESPACE_OID)],
    ],
)
def test_prune_refuses_an_invalid_start_before_any_connection(position):
    after = "no token"
    if position is not None:
        after = base64.urlsafe_b64encode(json.dumps(position).encode()).decode()
    database = Database("host=database.invalid")
    with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
        collection_history.plan(database, 30, after)
    with pytest.raises(WorkbenchError, match="^INVALID_RUN_PRUNE_REQUEST$"):
        collection_history.apply(database, "2020-01-01T00:00:00Z", "0" * 64, after)


def test_command_previews_and_prunes_with_the_purge_credential(context, monkeypatch):
    _, kept, gone = history(context)

    def command(*arguments):
        result = subprocess.run(
            [sys.executable, "-m", "osint_workbench.cli", "runs", *arguments],
            env={**os.environ, "OW_PURGE_DSN": context["purger"]._dsn},
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stdout
        return json.loads(result.stdout)

    # A place behind the first old run: both commands must start there.
    monkeypatch.setattr(collection_history, "MAX_SCAN", 3)
    step = collection_history.plan(context["purger"], 30)
    assert step["runs"] == 1
    place = ("--after", step["next"])
    preview = command("plan", "--older-than-days", "30", *place)
    reviewed = ("--cutoff", preview["cutoff"], "--sha256", preview["sha256"])
    result = command("apply", *reviewed, *place)
    assert result["runs_deleted"] == preview["runs"] == len(gone) - 1

    preview = command("plan", "--older-than-days", "30")
    result = command("apply", "--cutoff", preview["cutoff"], "--sha256", preview["sha256"])
    assert result["runs_deleted"] == 1 and result["next"] is None
    assert remaining(context["admin"]) == kept


def test_core15_upgrade_with_data_admits_purge_and_prune(context, tmp_path):
    with isolated(context["roles"], retrieval=False) as target:
        with psycopg.connect(target["admin"]) as conn:
            conn.execute("DROP SCHEMA ow_capacity, ow CASCADE")
            for version, name in enumerate(MIGRATIONS[:15], 1):
                script = files("osint_workbench").joinpath(name).read_text()
                conn.execute(script)
                conn.execute(
                    "INSERT INTO ow.migrations VALUES (%s,%s)", (version, digest(script.encode()))
                )
        store = EvidenceStore(tmp_path / "upgrade-objects")
        legacy_item(target)
        document = Database(target["writer"]).ingest(_input(), b"raw", store)
        upgraded = {**context, "admin": Database(target["admin"])}
        upgraded["operator"] = Database(target["lifecycle"])
        login = psycopg.conninfo.make_conninfo(
            context["purger"]._dsn,
            dbname=psycopg.conninfo.conninfo_to_dict(target["admin"])["dbname"],
        )
        upgraded["purger"], upgraded["tmp"] = Database(login), tmp_path
        for name, days in (("old-first", 90), ("old-again", 80)):
            run(upgraded, name, digest(b"raw"), days)
        migrate(target["admin"])
        preview = collection_history.plan(upgraded["purger"], 30)
        collection_history.apply(upgraded["purger"], preview["cutoff"], preview["sha256"])
        assert preview["runs"] == 1
        change(upgraded, document, "retire")
        assert purge(upgraded, document)["counts"]["documents"] == 1
