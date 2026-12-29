"""Transactional retired-record purge against disposable native PostgreSQL only."""

import asyncio
import concurrent.futures
import copy
import json
import os
import secrets
import stat
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from osint_workbench import (
    cloud,
    garbage_collection,
    intelligence,
    lifecycle,
    record_purge,
    recovery,
)
from osint_workbench.database import SCHEMA_VERSION, Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.jobs import Jobs
from osint_workbench.retrieval_profile import VERSION as RETRIEVAL_VERSION
from osint_workbench.service import ReadService
from osint_workbench.text import digest
from osint_workbench.vector_index import VectorIndex
from tests.test_cloud import policy, route
from tests.test_recovery import (
    _fixture,
    _input,
    legacy_bundle,
    policy_arguments,
    published_pair,
)
from tests.test_recovery import destination as destination

pytestmark = pytest.mark.integration


@pytest.fixture
def context(databases, tmp_path):
    writer, reader, roles = databases
    name = "ow_test_purger_" + uuid.uuid4().hex
    password = secrets.token_urlsafe(32)
    with psycopg.connect(roles["admin"], autocommit=True) as conn:
        conn.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS PASSWORD {}"
            ).format(sql.Identifier(name), sql.Literal(password))
        )
        conn.execute(sql.SQL("GRANT ow_purger TO {}").format(sql.Identifier(name)))
    try:
        yield {
            "writer": writer,
            "reader": reader,
            "roles": roles,
            "admin": Database(roles["admin"]),
            "operator": Database(roles["lifecycle"]),
            "purger": Database(make_conninfo(roles["admin"], user=name, password=password)),
            "login": name,
            "store": EvidenceStore(tmp_path / "objects"),
            "tmp": tmp_path,
        }
    finally:
        with psycopg.connect(roles["admin"], autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


def change(context, document, action, **kwargs):
    return lifecycle.apply(
        context["operator"],
        lifecycle.Change(
            action=action,
            document_id=document,
            operation_id=uuid.uuid4().hex,
            actor="synthetic-purge-reviewer",
            rationale="Synthetic retention decision",
            **kwargs,
        ),
    )


def plan(context, document, *, name="review.owpurge", operation=None, rationale=None):
    path = context["tmp"] / name
    receipt = record_purge.plan(
        context["purger"],
        path,
        document_id=document,
        operation_id=operation or uuid.uuid4().hex,
        actor="synthetic-purge-reviewer",
        rationale=rationale or "Remove retired synthetic SQL records after review",
    )
    return path, receipt


def apply(context, document, **kwargs):
    path, receipt = plan(context, document, **kwargs)
    return record_purge.apply(context["purger"], path, receipt["sha256"])


def state(context):
    names = (
        "sources",
        "snapshots",
        "documents",
        "document_heads",
        "jobs",
        "job_events",
        "chunks",
        "collection_runs",
        "collection_state",
        "enrichments",
        "assertions",
        "assertion_reviews",
        "briefings",
        "lifecycle_control",
        "lifecycle_items",
        "lifecycle_holds",
        "lifecycle_tombstones",
        "lifecycle_events",
        "retrieval_generations",
        "retrieval_members",
        "retrieval_vectors",
        "retrieval_active",
    )
    result = {}
    with context["admin"].connect() as conn:
        for name in names:
            if conn.execute("SELECT to_regclass(%s) AS relation", ("ow." + name,)).fetchone()[
                "relation"
            ]:
                result[name] = conn.execute(
                    sql.SQL(
                        "SELECT to_jsonb(t) AS value FROM ow.{} t ORDER BY to_jsonb(t)::text"
                    ).format(sql.Identifier(name))
                ).fetchall()
    return result


def retired_document(context):
    document = context["writer"].ingest(_input(), b"synthetic purge raw", context["store"])
    change(context, document, "retire")
    return document


def assert_absent(context, identifiers):
    with context["admin"].connect() as conn:
        for table in ("documents", "chunks", "enrichments", "assertions"):
            assert not conn.execute(
                sql.SQL("SELECT 1 FROM ow.{} WHERE document_id=ANY(%s)").format(
                    sql.Identifier(table)
                ),
                (identifiers,),
            ).fetchone()


def test_purge_with_populated_remote_ledger_preserves_attempts_and_settlements(context):
    document = retired_document(context)
    parsed, policy_sha = policy(route())
    ledger = cloud.Ledger(context["writer"])
    identifiers = []
    for status in ("denied", "reserved", "dispatched", "outcome_unknown", "settled"):
        identifier, decision, _ = ledger.record(
            operation_id="synthetic-purge-ledger-" + status,
            route=parsed.routes[0],
            policy_sha=policy_sha,
            task="structured_extraction",
            data_class="public",
            decision="denied" if status == "denied" else "conforming",
            reason="SYNTHETIC_DENIAL" if status == "denied" else None,
            packet_sha="a" * 64,
            reserve=Decimal("0.002000000"),
        )
        assert decision == ("denied" if status == "denied" else "conforming")
        identifiers.append(identifier)
        if status not in ("denied", "reserved"):
            ledger.transition(identifier, "reserved", "dispatched")
        if status in ("outcome_unknown", "settled"):
            ledger.transition(
                identifier, "dispatched", "outcome_unknown", error_code="REMOTE_OUTCOME_UNKNOWN"
            )
        if status == "settled":
            cloud.settle(
                Database(context["roles"]["accounting"]),
                cloud.Settlement.model_validate_json(
                    json.dumps(
                        {
                            "attempt_id": str(identifier),
                            "basis": "provider_statement",
                            "cost": "0.001234567",
                            "currency": "EUR",
                            "evidence_sha256": "b" * 64,
                            "actor": "synthetic-accountant",
                            "rationale": "Synthetic statement retained across unrelated SQL purge.",
                        }
                    )
                ),
            )

    def attempts():
        with context["admin"].connect() as conn:
            return conn.execute("SELECT * FROM ow.remote_operations ORDER BY attempt_id").fetchall()

    before = attempts()
    assert {row["attempt_id"] for row in before} == set(identifiers)
    assert next(row for row in before if row["settlement_basis"])["settled_cost"] == Decimal(
        "0.001234567"
    )
    exposure = cloud.exposure(context["writer"], "fixture-eu", "EUR")
    path, receipt = plan(context, document)
    assert attempts() == before
    result = record_purge.apply(context["purger"], path, receipt["sha256"])
    assert result["sql_deleted"] and result["counts"]["documents"] == 1
    assert_absent(context, [document])
    assert attempts() == before
    assert cloud.exposure(context["writer"], "fixture-eu", "EUR") == exposure
    assert record_purge.apply(context["purger"], path, receipt["sha256"])["replayed"]
    assert attempts() == before


def test_all_versions_and_sql_derivatives_purged_with_permanent_policy_and_real_mcp(context):
    writer, reader, store = context["writer"], context["reader"], context["store"]
    previous = writer.ingest(_input("Previous synthetic storage evidence."), b"previous", store)
    document, assertion, brief, unrelated_pending, unrelated_running, _ = _fixture(
        writer, store, context["roles"]
    )
    neighbour = writer.ingest(
        _input("Independent policy evidence.", "neighbour"), b"neighbour", store
    )
    with context["admin"].connect() as conn:
        snapshots = conn.execute(
            "SELECT DISTINCT snapshot_id FROM ow.documents WHERE document_id=ANY(%s)",
            ([previous, document],),
        ).fetchall()
        source_key = conn.execute(
            "SELECT source_id,external_key FROM ow.documents WHERE document_id=%s", (document,)
        ).fetchone()
    change(context, document, "retire")
    before = state(context)
    object_names = sorted(str(p.relative_to(store.root)) for p in store.root.rglob("*"))
    path, planned = plan(context, document)
    assert planned["classification"] == "private_purge_plan"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert state(context) == before
    result = record_purge.apply(context["purger"], path, planned["sha256"])
    assert result["kind"] == "retired_record_purge" and result["sql_deleted"]
    assert not result["physical_erasure"] and not result["backup_erasure"]
    assert result["cas_objects_deleted"] == 0 and not result["replayed"]
    assert result["revision"] == result["policy_revision_before"] + 1
    assert result["counts"]["documents"] == 2
    assert_absent(context, [previous, document])
    with context["admin"].connect() as conn:
        assert not conn.execute(
            "SELECT 1 FROM ow.assertion_reviews WHERE assertion_id=%s", (assertion,)
        ).fetchone()
        assert not conn.execute(
            "SELECT 1 FROM ow.briefings WHERE briefing_id=%s", (brief,)
        ).fetchone()
        assert not conn.execute(
            "SELECT 1 FROM ow.snapshots WHERE snapshot_id=ANY(%s)",
            ([r["snapshot_id"] for r in snapshots],),
        ).fetchone()
        assert conn.execute(
            "SELECT 1 FROM ow.lifecycle_tombstones WHERE source_id=%s AND external_key=%s",
            (source_key["source_id"], source_key["external_key"]),
        ).fetchone()
        event = conn.execute(
            "SELECT action,result FROM ow.lifecycle_events WHERE operation_id=%s",
            (result["operation_id"],),
        ).fetchone()
        assert event["action"] == "purge" and event["result"]["sql_deleted"]
    assert Jobs(writer).inspect(unrelated_pending)["status"] == "ready"
    assert Jobs(writer).inspect(unrelated_running)["status"] == "running"
    assert reader.document(neighbour)["document_id"] == neighbour
    assert sorted(str(p.relative_to(store.root)) for p in store.root.rglob("*")) == object_names
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    for identifier in (previous, document):
        with pytest.raises(WorkbenchError, match="DOCUMENT_NOT_FOUND"):
            service.document(identifier)
    with pytest.raises(WorkbenchError, match="BRIEFING_NOT_FOUND"):
        service.briefing(brief)
    with pytest.raises(WorkbenchError, match="RETIRED_OR_EXPIRED"):
        writer.ingest(_input("Attempted resurrection."), b"new raw", store)

    async def roundtrip():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "osint_workbench.cli", "mcp"],
            env={
                **os.environ,
                "OW_READER_DSN": context["roles"]["reader"],
                "OW_EVIDENCE_ROOT": str(store.root),
            },
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            response = await client.call_tool("get_document", {"document_id": document})
            assert response.is_error and "Straße storage" not in response.content[0].text
            inventory = await client.list_tools()
            assert len(inventory.tools) == 7 and not any(
                "purge" in tool.name for tool in inventory.tools
            )

    asyncio.run(roundtrip())


@pytest.mark.parametrize("role", ["writer", "reader", "lifecycle", "collector", "admin"])
def test_other_principals_cannot_plan_apply_or_read_purge_receipts(context, role):
    document = retired_document(context)
    path, receipt = plan(context, document)
    before = state(context)
    db = Database(context["roles"][role])
    with pytest.raises(WorkbenchError):
        record_purge.plan(
            db,
            context["tmp"] / "forbidden.owpurge",
            document_id=document,
            operation_id=uuid.uuid4().hex,
            actor="synthetic-reviewer",
            rationale="Synthetic unauthorized attempt",
        )
    with pytest.raises(WorkbenchError):
        record_purge.apply(db, path, receipt["sha256"])
    with pytest.raises(WorkbenchError, match="^PURGE_OPERATOR_REQUIRED$"):
        record_purge.receipt(db, path, receipt["sha256"])
    assert state(context) == before and not (context["tmp"] / "forbidden.owpurge").exists()


def test_purger_with_extra_writer_authority_is_refused(context):
    document = retired_document(context)
    with context["admin"].connect() as conn:
        conn.execute(sql.SQL("GRANT ow_writer TO {}").format(sql.Identifier(context["login"])))
    try:
        before = state(context)
        with pytest.raises(WorkbenchError):
            plan(context, document)
        assert state(context) == before
    finally:
        with context["admin"].connect() as conn:
            conn.execute(
                sql.SQL("REVOKE ow_writer FROM {}").format(sql.Identifier(context["login"]))
            )


@pytest.mark.parametrize("condition", ["active", "expired", "held"])
def test_visibility_loss_or_hold_is_not_retirement_authority(context, condition):
    document = context["writer"].ingest(_input(), b"raw", context["store"])
    if condition == "expired":
        change(
            context,
            document,
            "retention",
            retention_class="short",
            retain_until=datetime.now(UTC) - timedelta(seconds=1),
        )
    elif condition == "held":
        change(context, document, "hold", hold_id="target-hold")
    before = state(context)
    with pytest.raises(WorkbenchError, match="^PURGE_RETIREMENT_REQUIRED$"):
        plan(context, document)
    assert state(context) == before


def test_hold_on_retired_record_vetoes_plan_and_earlier_plan(context):
    writer, store = context["writer"], context["store"]
    earlier = writer.ingest(_input("Earlier synthetic storage evidence."), b"earlier", store)
    document, _, brief, *_ = _fixture(writer, store, context["roles"])
    change(context, document, "retire")
    path, receipt = plan(context, document)
    held = change(context, document, "hold", hold_id="late-hold")
    assert held["cancelled_jobs"] == 0 and not held["replayed"]
    before = state(context)
    with pytest.raises(WorkbenchError, match="^DOCUMENT_HELD$"):
        record_purge.apply(context["purger"], path, receipt["sha256"])
    for version in (earlier, document):
        with pytest.raises(WorkbenchError, match="^DOCUMENT_HELD$"):
            plan(context, version, name="held.owpurge")
    assert state(context) == before

    # The hold preserves the record and returns nothing to a reader.
    service = ReadService(context["reader"], EvidenceStore(store.root, read_only=True))
    assert service.search("storage")["results"] == []
    for version in (earlier, document):
        with pytest.raises(WorkbenchError, match="DOCUMENT_NOT_FOUND"):
            service.document(version)
    with pytest.raises(WorkbenchError, match="BRIEFING_NOT_FOUND"):
        service.briefing(brief)
    with pytest.raises(WorkbenchError, match="^DOCUMENT_RETIRED_OR_EXPIRED$"):
        writer.ingest(_input("Attempted resurrection."), b"again", store)
    with pytest.raises(WorkbenchError, match="^DOCUMENT_RETIRED$"):
        change(context, document, "retention", retention_class="manual")

    # Orphan collection keeps the held evidence.
    orphan = store.put(b"synthetic unreferenced object")
    old = datetime.now(UTC).timestamp() - 7200
    for item in store.root.glob("??/*"):
        os.utime(item, (old, old))
    gc_path = context["tmp"] / "held.owgc"
    garbage_collection.plan(
        context["admin"], store, gc_path, operation_id="held-gc", minimum_age_seconds=3600
    )
    planned = json.loads(gc_path.read_bytes())["payload"]["objects"]
    assert [item["sha256"] for item in planned] == [orphan]

    change(context, document, "release", hold_id="late-hold")
    with pytest.raises(WorkbenchError, match="^PURGE_STALE_PLAN$"):
        record_purge.apply(context["purger"], path, receipt["sha256"])
    assert apply(context, document, name="last.owpurge")["counts"]["documents"] == 2
    with pytest.raises(WorkbenchError, match="^DOCUMENT_PURGED$"):
        change(context, document, "hold", hold_id="too-late")
    # No receipt named the earlier version, so nothing links it to the purge.
    with pytest.raises(WorkbenchError, match="^DOCUMENT_NOT_FOUND$"):
        change(context, earlier, "hold", hold_id="too-late")

    # A history that places a hold after the purge is not one that apply can write.
    policy_path = context["tmp"] / "purged.owpolicy"
    lifecycle.export_policy(context["operator"], policy_path)
    payload = json.loads(policy_path.read_bytes())["payload"]
    tables = payload["tables"]
    placed = next(e for e in tables["lifecycle_events"] if e["action"] == "hold")
    forged = copy.deepcopy(placed)
    revision = payload["control"]["revision"] + 1
    request = lifecycle.Change(
        action="hold",
        document_id=document,
        operation_id="forged",
        actor=forged["actor"],
        rationale=forged["rationale"],
        hold_id="forged-hold",
    )
    forged.update(
        operation_id="forged",
        revision=revision,
        request_sha256=digest(request.model_dump_json().encode()),
    )
    forged["result"].update(operation_id="forged", revision=revision, hold_id="forged-hold")
    tables["lifecycle_events"].append(forged)
    tables["lifecycle_holds"].append(
        {**tables["lifecycle_holds"][0], "hold_id": "forged-hold", "released_at": None}
    )
    payload["control"]["revision"] = revision
    with pytest.raises(WorkbenchError, match="^LIFECYCLE_POLICY_HISTORY_MISMATCH$"):
        lifecycle.validate_policy(payload)


def _waiting(context, kind):
    """Block until a second session really waits for a lock of this kind."""
    deadline = time.monotonic() + 4
    with psycopg.connect(context["roles"]["admin"], autocommit=True) as conn:
        while not conn.execute(
            # A wait for a row is a wait for a transaction, which names no database.
            "SELECT 1 FROM pg_locks WHERE locktype=%s AND NOT granted AND (database IS NULL "
            "OR database=(SELECT oid FROM pg_database WHERE datname=current_database()))",
            (kind,),
        ).fetchone():
            assert time.monotonic() < deadline, "no session waited"
            time.sleep(0.02)


@pytest.mark.parametrize("first", ["purge", "hold"])
def test_hold_and_running_purge_serialize(context, first):
    document = retired_document(context)
    path, receipt = plan(context, document)
    # An administrator lock stops the first session in the middle of its writes.
    blocker = (
        "LOCK TABLE ow.document_heads IN SHARE MODE"
        if first == "purge"
        else "SELECT 1 FROM ow.lifecycle_control FOR UPDATE"
    )
    actions = {
        "purge": lambda: record_purge.apply(context["purger"], path, receipt["sha256"]),
        "hold": lambda: change(context, document, "hold", hold_id="racing-hold"),
    }
    second = "hold" if first == "purge" else "purge"
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        with psycopg.connect(context["roles"]["admin"]) as conn:
            conn.execute(blocker)
            running = pool.submit(actions[first])
            _waiting(context, "relation" if first == "purge" else "transactionid")
            queued = pool.submit(actions[second])
            _waiting(context, "advisory")
        result = running.result(timeout=10)
        with pytest.raises(
            WorkbenchError, match="^DOCUMENT_PURGED$" if first == "purge" else "^DOCUMENT_HELD$"
        ):
            queued.result(timeout=10)
    assert result["action" if first == "hold" else "kind"] == (
        "hold" if first == "hold" else "retired_record_purge"
    )
    with context["admin"].connect() as conn:
        kept = conn.execute(
            "SELECT 1 FROM ow.documents WHERE document_id=%s", (document,)
        ).fetchone()
    assert bool(kept) == (first == "hold")


@pytest.mark.parametrize("captured", ["before-retirement", "after-retirement", "core-11"])
def test_restore_replays_a_hold_placed_after_retirement(context, destination, captured):
    document, *_ = _fixture(context["writer"], context["store"], context["roles"])
    if captured == "after-retirement":
        change(context, document, "retire")
    path = context["tmp"] / "older.owcp"
    sha = recovery.checkpoint(context["admin"], context["store"], path)["sha256"]
    if captured == "core-11":
        bundle = legacy_bundle(path)
        published_pair(bundle["payload"], 11)
        sha = bundle["sha256"] = digest(recovery._json(bundle["payload"]))
        path.write_bytes(recovery._json(bundle))
    if captured != "after-retirement":
        change(context, document, "retire")
    change(context, document, "hold", hold_id="late-hold")
    root = context["tmp"] / "restored"
    recovery.restore(
        Database(destination["admin"]),
        path,
        sha,
        root,
        **policy_arguments(context["roles"], path),
    )
    target = {
        **context,
        "operator": Database(destination["lifecycle"]),
        "purger": Database(
            make_conninfo(
                context["purger"]._dsn,
                dbname=conninfo_to_dict(destination["admin"])["dbname"],
            )
        ),
    }
    inspected = lifecycle.inspect(target["operator"], document)
    assert inspected["retired"] and [h["released_at"] for h in inspected["holds"]] == [None]
    reader = ReadService(Database(destination["reader"]), EvidenceStore(root, read_only=True))
    assert reader.search("storage")["results"] == []
    with pytest.raises(WorkbenchError, match="^DOCUMENT_HELD$"):
        plan(target, document, name="restored.owpurge")
    change(target, document, "release", hold_id="late-hold")
    assert apply(target, document, name="released.owpurge")["sql_deleted"]


def test_held_neighbour_in_shared_immutable_briefing_vetoes_purge(context):
    document, *_ = _fixture(context["writer"], context["store"], context["roles"])
    neighbour = context["writer"].ingest(
        _input("Independent held evidence.", "held-neighbour"), b"held", context["store"]
    )
    intelligence.create_briefing(context["writer"], [document, neighbour])
    change(context, neighbour, "hold", hold_id="neighbour-hold")
    change(context, document, "retire")
    before = state(context)
    with pytest.raises(WorkbenchError):
        plan(context, document)
    assert state(context) == before


def test_shared_snapshot_and_source_feed_receipts_survive_sql_purge(context):
    writer, store = context["writer"], context["store"]
    document = writer.ingest(_input(), b"shared raw feed", store)
    neighbour = writer.ingest(_input(external="neighbour"), b"shared raw feed", store)
    snapshot = context["reader"].document(document)["snapshot_id"]
    raw_sha = digest(b"shared raw feed")
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.collection_runs(run_id,source_id,status,raw_sha256) "
            "VALUES (%s,'fixture','succeeded',%s)",
            (uuid.uuid4(), raw_sha),
        )
        conn.execute(
            "INSERT INTO ow.collection_state(source_id,resource_sha256,etag,raw_sha256) "
            "VALUES ('fixture',%s,'\"shared\"',%s)",
            (digest(b"synthetic shared resource"), raw_sha),
        )
    change(context, document, "retire")
    apply(context, document)
    assert context["reader"].document(neighbour)["snapshot_id"] == snapshot
    with context["admin"].connect() as conn:
        assert conn.execute(
            "SELECT 1 FROM ow.snapshots WHERE snapshot_id=%s", (snapshot,)
        ).fetchone()
        assert (
            conn.execute("SELECT raw_sha256 FROM ow.collection_runs").fetchone()["raw_sha256"]
            == raw_sha
        )
        assert (
            conn.execute("SELECT raw_sha256 FROM ow.collection_state").fetchone()["raw_sha256"]
            == raw_sha
        )
    assert store.get(raw_sha) == b"shared raw feed"


@pytest.mark.parametrize("mutation", ["inventory", "policy", "dataset"])
def test_exact_reviewed_plan_is_refused_after_inventory_or_policy_drift(context, mutation):
    document = retired_document(context)
    path, receipt = plan(context, document)
    if mutation == "policy":
        neighbour = context["writer"].ingest(
            _input("Other evidence.", "neighbour"), b"other", context["store"]
        )
        change(context, neighbour, "hold", hold_id="later-hold")
    else:
        with context["admin"].connect() as conn:
            if mutation == "inventory":
                conn.execute(
                    "UPDATE ow.jobs SET last_error='synthetic-inventory-drift' "
                    "WHERE payload->>'document_id'=%s",
                    (document,),
                )
            else:
                conn.execute("UPDATE ow.lifecycle_control SET dataset_id=gen_random_uuid()")
    before = state(context)
    with pytest.raises(WorkbenchError):
        record_purge.apply(context["purger"], path, receipt["sha256"])
    assert state(context) == before


@pytest.mark.parametrize("fault", ["wrong-hash", "corrupt-file"])
def test_corrupt_or_unreviewed_plan_never_deletes_records(context, fault):
    document = retired_document(context)
    path, receipt = plan(context, document)
    expected = receipt["sha256"]
    if fault == "wrong-hash":
        expected = "0" * 64
    else:
        path.write_bytes(b'{"synthetic-corrupt-plan":')
    before = state(context)
    with pytest.raises(WorkbenchError):
        record_purge.apply(context["purger"], path, expected)
    assert state(context) == before


@pytest.mark.parametrize("field", ["actor", "rationale"])
def test_endorsed_plan_with_blank_decision_metadata_is_rejected_before_mutation(context, field):
    document = retired_document(context)
    path, _ = plan(context, document)
    bundle = json.loads(path.read_bytes())
    bundle["payload"]["request"][field] = "   "
    bundle["sha256"] = digest(recovery._json(bundle["payload"]))
    path.write_bytes(recovery._json(bundle))
    before = state(context)
    with pytest.raises((WorkbenchError, ValidationError)):
        record_purge.apply(context["purger"], path, bundle["sha256"])
    assert state(context) == before


@pytest.mark.parametrize("schema_fault", ["row-security", "unknown-table", "migration-digest"])
def test_purge_refuses_incomplete_visibility_or_unknown_schema_before_deletion(
    context, schema_fault
):
    document = retired_document(context)
    path, receipt = plan(context, document)
    with context["admin"].connect() as conn:
        original_sha = conn.execute("SELECT sha256 FROM ow.migrations WHERE version=1").fetchone()[
            "sha256"
        ]
        if schema_fault == "row-security":
            conn.execute("ALTER TABLE ow.documents ENABLE ROW LEVEL SECURITY")
        elif schema_fault == "unknown-table":
            conn.execute("CREATE TABLE ow.synthetic_purge_unknown(value integer)")
        else:
            conn.execute("UPDATE ow.migrations SET sha256=%s WHERE version=1", ("0" * 64,))
    try:
        before = state(context)
        with pytest.raises(WorkbenchError):
            plan(context, document, name="rejected.owpurge")
        with pytest.raises(WorkbenchError) as denied:
            record_purge.apply(context["purger"], path, receipt["sha256"])
        with pytest.raises(WorkbenchError) as lookup:
            record_purge.receipt(context["purger"], path, receipt["sha256"])
        assert lookup.value.code == denied.value.code
        assert state(context) == before and not (context["tmp"] / "rejected.owpurge").exists()
    finally:
        with context["admin"].connect() as conn:
            if schema_fault == "row-security":
                conn.execute("ALTER TABLE ow.documents DISABLE ROW LEVEL SECURITY")
            elif schema_fault == "unknown-table":
                conn.execute("DROP TABLE ow.synthetic_purge_unknown")
            else:
                conn.execute("UPDATE ow.migrations SET sha256=%s WHERE version=1", (original_sha,))


@pytest.mark.parametrize("extra_authority", ["inherited-owner", "delete-policy", "delegation"])
def test_purger_rejects_reachable_ownership_extra_delete_or_delegation(context, extra_authority):
    document = retired_document(context)
    path, receipt = plan(context, document)
    owner_role = "ow_purge_owner_" + uuid.uuid4().hex
    with context["admin"].connect() as conn:
        original_owner = conn.execute(
            "SELECT pg_get_userbyid(relowner) AS owner FROM pg_class "
            "WHERE oid='ow.documents'::regclass"
        ).fetchone()["owner"]
        if extra_authority == "inherited-owner":
            conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(owner_role)))
            conn.execute(
                sql.SQL("ALTER TABLE ow.documents OWNER TO {}").format(sql.Identifier(owner_role))
            )
            conn.execute(
                sql.SQL("GRANT {} TO {}").format(
                    sql.Identifier(owner_role), sql.Identifier(context["login"])
                )
            )
        elif extra_authority == "delete-policy":
            conn.execute(
                sql.SQL("GRANT DELETE ON ow.lifecycle_tombstones TO {}").format(
                    sql.Identifier(context["login"])
                )
            )
        else:
            conn.execute(
                sql.SQL("GRANT ow_purger TO {} WITH ADMIN OPTION").format(
                    sql.Identifier(context["login"])
                )
            )
    try:
        before = state(context)
        with pytest.raises(WorkbenchError):
            plan(context, document, name="rejected.owpurge")
        with pytest.raises(WorkbenchError):
            record_purge.apply(context["purger"], path, receipt["sha256"])
        assert state(context) == before
    finally:
        with context["admin"].connect() as conn:
            if extra_authority == "inherited-owner":
                conn.execute(
                    sql.SQL("ALTER TABLE ow.documents OWNER TO {}").format(
                        sql.Identifier(original_owner)
                    )
                )
                conn.execute(
                    sql.SQL("REVOKE {} FROM {}").format(
                        sql.Identifier(owner_role), sql.Identifier(context["login"])
                    )
                )
                conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(owner_role)))
            elif extra_authority == "delete-policy":
                conn.execute(
                    sql.SQL("REVOKE DELETE ON ow.lifecycle_tombstones FROM {}").format(
                        sql.Identifier(context["login"])
                    )
                )
            else:
                conn.execute(
                    sql.SQL("REVOKE ADMIN OPTION FOR ow_purger FROM {}").format(
                        sql.Identifier(context["login"])
                    )
                )


def test_mid_delete_failure_rolls_back_actual_rows_and_policy_then_retry_succeeds(
    context, monkeypatch
):
    document, *_ = _fixture(context["writer"], context["store"], context["roles"])
    change(context, document, "retire")
    path, receipt = plan(context, document)
    before = state(context)
    deleted = []
    original = record_purge._delete_rows

    def fail_after_real_delete(conn, table, keys):
        result = original(conn, table, keys)
        if keys:
            deleted.append(table)
            raise WorkbenchError("SYNTHETIC_PURGE_DELETE_FAILURE")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(record_purge, "_delete_rows", fail_after_real_delete)
        with pytest.raises(WorkbenchError, match="^SYNTHETIC_PURGE_DELETE_FAILURE$"):
            record_purge.apply(context["purger"], path, receipt["sha256"])
    assert deleted and state(context) == before
    result = record_purge.apply(context["purger"], path, receipt["sha256"])
    assert result["sql_deleted"] and not result["replayed"]
    assert_absent(context, [document])


def test_same_plan_replays_durable_receipt_but_conflicting_plan_cannot_reuse_operation(context):
    document = retired_document(context)
    operation = uuid.uuid4().hex
    path, receipt = plan(context, document, operation=operation)
    conflict_path, conflict = plan(
        context,
        document,
        name="conflict.owpurge",
        operation=operation,
        rationale="A distinct reviewed rationale",
    )
    first = record_purge.apply(context["purger"], path, receipt["sha256"])
    before = state(context)
    replay = record_purge.apply(context["purger"], path, receipt["sha256"])
    assert replay["replayed"] and {**replay, "replayed": False} == first
    with pytest.raises(WorkbenchError):
        record_purge.apply(context["purger"], conflict_path, conflict["sha256"])
    with pytest.raises(WorkbenchError, match="^PURGE_OPERATION_CONFLICT$"):
        record_purge.receipt(context["purger"], conflict_path, conflict["sha256"])
    assert state(context) == before


def test_receipt_available_when_policy_replay_exceeds_its_limit(context, monkeypatch):
    path, reviewed = plan(context, retired_document(context))
    args = context["purger"], path, reviewed["sha256"]
    first = record_purge.apply(*args)
    first.pop("replayed")
    # A later decision can advance the revision without changing this receipt.
    neighbour = context["writer"].ingest(_input("More.", "another"), b"more", context["store"])
    change(context, neighbour, "retire")
    before = state(context)
    monkeypatch.setattr(lifecycle, "MAX_POLICY_ROWS", 6)
    with pytest.raises(WorkbenchError, match="^PURGE_LIMIT_EXCEEDED$"):
        record_purge.apply(*args)
    assert record_purge.receipt(*args) == {"status": "recorded", "receipt": first}
    assert state(context) == before


def test_receipt_waits_for_an_in_progress_purge_before_taking_its_snapshot(context):
    path, reviewed = plan(context, retired_document(context))
    args = context["purger"], path, reviewed["sha256"]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        with psycopg.connect(context["roles"]["admin"]) as conn:
            conn.execute("LOCK TABLE ow.document_heads IN SHARE MODE")
            applying = pool.submit(record_purge.apply, *args)
            _waiting(context, "relation")
            reading = pool.submit(record_purge.receipt, *args)
            _waiting(context, "advisory")
        committed = applying.result(timeout=10)
        assert committed.pop("replayed") is False
        assert reading.result(timeout=10) == {"status": "recorded", "receipt": committed}


@pytest.mark.parametrize(
    "fault", ["wrong-count", "missing-zero", "oversize", "wrong-dataset", "erasure-claim"]
)
def test_receipt_refuses_invalid_recorded_result(context, monkeypatch, fault):
    path, reviewed = plan(context, retired_document(context))
    args = context["purger"], path, reviewed["sha256"]
    result = record_purge.apply(*args)
    result.pop("replayed")
    if fault == "wrong-count":
        result["counts"]["documents"] += 1
    elif fault == "missing-zero":
        # This is a valid legacy count set, but the reviewed plan includes the table.
        assert result["counts"].pop("job_acknowledgements") == 0
    elif fault == "oversize":
        # A valid result smaller than the normal cap must still obey this bound.
        monkeypatch.setattr(record_purge, "MAX_RECEIPT_BYTES", 128)
    elif fault == "wrong-dataset":
        result["dataset_id"] = str(uuid.uuid4())
    else:
        result["physical_erasure"] = True
    with context["admin"].connect() as conn:
        conn.execute(
            "UPDATE ow.lifecycle_events SET result=%s WHERE operation_id=%s",
            (Jsonb(result), result["operation_id"]),
        )
    before = state(context)
    with pytest.raises(WorkbenchError, match="^INVALID_PURGE_RECEIPT$"):
        record_purge.receipt(*args)
    assert state(context) == before


@pytest.mark.parametrize("malformed", ["unknown-kind", "invalid-selection"])
def test_unknown_or_malformed_products_fail_closed_without_partial_purge(context, malformed):
    document = retired_document(context)
    content = {
        "schema_version": 1,
        "kind": "unknown",
        "selected_documents": [document],
        "items": [],
    }
    if malformed == "invalid-selection":
        content.update(kind="reviewed_assertion_digest", selected_documents="not-an-array")
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.briefings(briefing_id,content) VALUES (%s,%s)",
            (digest(json.dumps(content, sort_keys=True).encode()), Jsonb(content)),
        )
    before = state(context)
    with pytest.raises(WorkbenchError):
        plan(context, document)
    assert state(context) == before


def test_cross_item_enrichment_job_reference_is_not_deleted_by_inference(context):
    document, *_ = _fixture(context["writer"], context["store"], context["roles"])
    neighbour = context["writer"].ingest(
        _input("Independent evidence.", "neighbour"), b"other", context["store"]
    )
    with context["admin"].connect() as conn:
        conn.execute(
            "UPDATE ow.jobs SET payload=jsonb_build_object('document_id',%s::text) "
            "WHERE job_id IN (SELECT job_id FROM ow.enrichments WHERE document_id=%s)",
            (neighbour, document),
        )
    change(context, document, "retire")
    before = state(context)
    with pytest.raises(WorkbenchError):
        plan(context, document)
    assert state(context) == before


def test_native_profile_purge_invalidates_alias_and_preserves_other_vectors(
    context, encoder_bundle
):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("native optional retrieval profile unavailable")
    writer, store = context["writer"], context["store"]
    document = writer.ingest(_input("storage disk"), b"raw", store)
    neighbour = writer.ingest(_input("vulnerability patch", "neighbour"), b"other", store)
    index = VectorIndex(writer, encoder_bundle)
    generation = index.build(store)["generation_id"]
    index.activate(generation)
    change(context, document, "retire")
    apply(context, document)
    with context["admin"].connect() as conn:
        assert not conn.execute("SELECT 1 FROM ow.retrieval_active").fetchone()
        assert (
            conn.execute(
                "SELECT status FROM ow.retrieval_generations WHERE generation_id=%s", (generation,)
            ).fetchone()["status"]
            == "failed"
        )
        for table in ("retrieval_members", "retrieval_vectors"):
            assert not conn.execute(
                sql.SQL("SELECT 1 FROM ow.{} WHERE document_id=%s").format(sql.Identifier(table)),
                (document,),
            ).fetchone()
            assert conn.execute(
                sql.SQL("SELECT 1 FROM ow.{} WHERE document_id=%s").format(sql.Identifier(table)),
                (neighbour,),
            ).fetchone()
    with pytest.raises(WorkbenchError):
        index.activate(generation)


def test_purge_between_builder_transactions_revokes_late_encoder_admission(
    context, encoder_bundle, monkeypatch
):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("native optional retrieval profile unavailable")
    writer, store = context["writer"], context["store"]
    documents = [
        writer.ingest(_input(text, external), raw, store)
        for text, external, raw in (
            ("storage disk", "one", b"one"),
            ("vulnerability patch", "two", b"two"),
        )
    ]
    from osint_workbench.local_encoder import LocalEncoder

    target = min(documents)
    original_get, original_chunks = store.get, LocalEncoder.chunks
    reads, dispatched, invalidated = [], [], []

    def observe_chunks(self, text):
        dispatched.append(text)
        return original_chunks(self, text)

    def interleave(sha):
        reads.append(sha)
        if len(reads) == 3:
            change(context, target, "retire")
            apply(context, target)
            with context["admin"].connect() as conn:
                invalidated.extend(
                    conn.execute(
                        "SELECT generation_id,status,error_code FROM ow.retrieval_generations"
                    ).fetchall()
                )
        return original_get(sha)

    monkeypatch.setattr(store, "get", interleave)
    monkeypatch.setattr(LocalEncoder, "chunks", observe_chunks)
    with pytest.raises(WorkbenchError, match="^RETRIEVAL_GENERATION_INVALIDATED$"):
        VectorIndex(writer, encoder_bundle).build(store)
    assert len(dispatched) == 1 and len(invalidated) == 1 and invalidated[0]["status"] == "failed"
    with context["admin"].connect() as conn:
        assert (
            conn.execute(
                "SELECT generation_id,status,error_code FROM ow.retrieval_generations"
            ).fetchall()
            == invalidated
        )
        assert not conn.execute("SELECT 1 FROM ow.retrieval_members").fetchone()
        assert not conn.execute("SELECT 1 FROM ow.retrieval_vectors").fetchone()
    assert_absent(context, [target])


def test_post_purge_checkpoint_restores_but_older_data_cannot_be_reintroduced(context, destination):
    document, *_ = _fixture(context["writer"], context["store"], context["roles"])
    old_path = context["tmp"] / "before.owcp"
    old_receipt = recovery.checkpoint(context["admin"], context["store"], old_path)
    change(context, document, "retire")
    result = apply(context, document)
    old_policy = policy_arguments(context["roles"], old_path)
    restored_root = context["tmp"] / "forbidden-old"
    with pytest.raises(WorkbenchError, match="^RECOVERY_PURGED_CONTENT_PRESENT$"):
        recovery.restore(
            Database(destination["admin"]),
            old_path,
            old_receipt["sha256"],
            restored_root,
            **old_policy,
        )
    assert not restored_root.exists()
    path = context["tmp"] / "after.owcp"
    receipt = recovery.checkpoint(context["admin"], context["store"], path)
    policy = policy_arguments(context["roles"], path)
    recovery.restore(
        Database(destination["admin"]),
        path,
        receipt["sha256"],
        context["tmp"] / "restored",
        **policy,
    )
    with Database(destination["admin"]).connect() as conn:
        assert not conn.execute(
            "SELECT 1 FROM ow.documents WHERE document_id=%s", (document,)
        ).fetchone()
        assert conn.execute(
            "SELECT result FROM ow.lifecycle_events WHERE operation_id=%s",
            (result["operation_id"],),
        ).fetchone()["result"]["sql_deleted"]
    with pytest.raises(WorkbenchError, match="RETIRED_OR_EXPIRED"):
        Database(destination["writer"]).ingest(
            _input(), b"resurrection", EvidenceStore(context["tmp"] / "restored")
        )


@pytest.mark.parametrize(
    "version,profile", [(6, 2), (7, 3), (8, 3), (8, 4), (9, 4), (10, 4), (11, 4), (15, 5)]
)
def test_known_core_checkpoint_adopts_into_current_schema(
    context, destination, encoder_bundle, version, profile
):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("native optional retrieval profile unavailable")
    document, assertion, _, _, _, _ = _fixture(
        context["writer"], context["store"], context["roles"]
    )
    neighbour = context["writer"].ingest(
        _input("vulnerability patch", "neighbour"), b"other", context["store"]
    )
    index = VectorIndex(context["writer"], encoder_bundle)
    generation = index.build(context["store"])["generation_id"]
    index.activate(generation)
    path = context["tmp"] / f"known-core-{version}-{profile}.owcp"
    recovery.checkpoint(context["admin"], context["store"], path)
    # Core7/profile3 add operator authority and event vocabulary; core8 adds
    # collector grants only. No purge event exists in this captured dataset.
    # Preserve real document/vector rows and change only the exact known
    # published migration pair for adoption.
    bundle = legacy_bundle(path)
    published_pair(bundle["payload"], version, profile)
    bundle["sha256"] = digest(recovery._json(bundle["payload"]))
    path.write_bytes(recovery._json(bundle))
    change(context, document, "retire")
    policy = policy_arguments(context["roles"], path)
    restored = context["tmp"] / f"adopted-core-{version}-{profile}"
    result = recovery.restore(
        Database(destination["admin"]), path, bundle["sha256"], restored, **policy
    )
    assert result[f"adopted_core_v{version}"] is True
    assert sum(result[f"adopted_core_v{v}"] for v in recovery.PUBLISHED_PAIRS) == 1
    service = ReadService(Database(destination["reader"]), EvidenceStore(restored, read_only=True))
    assert service.document(neighbour)["integrity"] == "verified"
    with pytest.raises(WorkbenchError, match="DOCUMENT_NOT_FOUND"):
        service.document(document)
    with Database(destination["admin"]).connect() as conn:
        assert (
            conn.execute("SELECT max(version) AS v FROM ow.migrations").fetchone()["v"]
            == SCHEMA_VERSION
        )
        assert conn.execute("SELECT count(*) AS n FROM ow.remote_operations").fetchone()["n"] == 0
        assert (
            conn.execute("SELECT max(version) AS v FROM ow.retrieval_migrations").fetchone()["v"]
            == RETRIEVAL_VERSION
        )
        # No profile before 4 recorded exclusions; adoption must not invent any.
        assert (
            conn.execute("SELECT count(*) AS n FROM ow.retrieval_exclusions").fetchone()["n"] == 0
        )
        assert conn.execute(
            "SELECT assertion_id FROM ow.assertions WHERE assertion_id=%s", (assertion,)
        ).fetchone()
        assert conn.execute(
            "SELECT document_id FROM ow.retrieval_members WHERE generation_id=%s "
            "ORDER BY document_id",
            (generation,),
        ).fetchall() == [{"document_id": d} for d in sorted([document, neighbour])]


@pytest.mark.parametrize("tamper", ["changed-plan-digest", "replayed-purge-event"])
def test_exported_purge_history_rejects_tampering_and_duplicate_logical_purge(context, tamper):
    document = retired_document(context)
    result = apply(context, document)
    path = context["tmp"] / "valid-purged-policy.owpolicy"
    lifecycle.export_policy(context["operator"], path)
    payload = json.loads(path.read_bytes())["payload"]
    lifecycle.validate_policy(payload)
    event = next(e for e in payload["tables"]["lifecycle_events"] if e["action"] == "purge")
    if tamper == "changed-plan-digest":
        event["result"]["plan_sha256"] = "f" * 64
    else:
        replay = copy.deepcopy(event)
        replay["operation_id"] = uuid.uuid4().hex
        replay["revision"] += 1
        replay["result"].update(
            operation_id=replay["operation_id"],
            policy_revision_before=result["revision"],
            revision=replay["revision"],
        )
        replay["request_sha256"] = lifecycle.purge_request_sha(
            replay["operation_id"],
            replay["source_id"],
            replay["external_key"],
            replay["actor"],
            replay["rationale"],
            replay["result"]["plan_sha256"],
        )
        payload["tables"]["lifecycle_events"].append(replay)
        payload["control"]["revision"] = replay["revision"]
    before = state(context)
    with pytest.raises(WorkbenchError, match="HISTORY_MISMATCH"):
        lifecycle.validate_policy(payload)
    assert state(context) == before


def test_purge_removes_an_excluded_member_and_records_its_count(context, encoder_bundle):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("native optional retrieval profile unavailable")
    writer, store = context["writer"], context["store"]
    excluded = writer.ingest(_input("\u2060"), b"zero width", store)
    writer.ingest(_input("vulnerability patch", "neighbour"), b"other", store)
    writer.ingest(_input("storage disk", "third"), b"third", store)
    built = VectorIndex(writer, encoder_bundle).build(store)
    assert built["excluded_documents"] == 1
    change(context, excluded, "retire")
    result = apply(context, excluded)
    assert result["counts"]["retrieval_exclusions"] == 1
    assert result["counts"]["retrieval_members"] == 1
    with context["admin"].connect() as conn:
        assert not conn.execute(
            "SELECT 1 FROM ow.retrieval_exclusions WHERE document_id=%s", (excluded,)
        ).fetchone()


def test_profile3_purge_event_counts_remain_valid():
    """Historical events recorded before retrieval profile 4 have no exclusion count."""
    base = {
        "format": 1,
        "kind": "retired_record_purge",
        "operation_id": "historical",
        "plan_sha256": "a" * 64,
        "dataset_id": str(uuid.uuid4()),
        "source_id": "fixture",
        "external_key": "b" * 64,
        "policy_revision_before": 1,
        "revision": 2,
        "sql_deleted": True,
        "physical_erasure": False,
        "cas_objects_deleted": 0,
        "backup_erasure": False,
    }
    current = {key: 0 for key in lifecycle.PURGE_COUNT_KEYS} | {"documents": 1}
    core15 = {k: v for k, v in current.items() if k != "job_acknowledgements"}
    prior = {k: v for k, v in core15.items() if k not in recovery.DOMAIN_TABLES}
    historical = {k: v for k, v in prior.items() if k != "retrieval_exclusions"}
    for counts in (current, core15, prior, historical):
        lifecycle.PurgeResult.model_validate_json(recovery._json({**base, "counts": counts}))
    for counts in ({**current, "unknown": 0}, {k: v for k, v in historical.items() if k != "jobs"}):
        with pytest.raises(ValueError):
            lifecycle.PurgeResult.model_validate_json(recovery._json({**base, "counts": counts}))


BULK = """
WITH n AS (SELECT i,
  encode(sha256(convert_to(%(tag)s||'-k'||(i %% %(keys)s),'UTF8')),'hex') AS k,
  encode(sha256(convert_to(%(tag)s||'-s'||i,'UTF8')),'hex') AS s,
  encode(sha256(convert_to(%(tag)s||'-d'||i,'UTF8')),'hex') AS d
  FROM generate_series(1,%(count)s) i),
item AS (INSERT INTO ow.lifecycle_items(source_id,external_key)
  SELECT DISTINCT 'fixture',k FROM n ON CONFLICT DO NOTHING),
snap AS (INSERT INTO ow.snapshots(snapshot_id,source_id,raw_sha256,text_sha256,extractor)
  SELECT s,'fixture',s,s,'text/1' FROM n),
doc AS (INSERT INTO ow.documents(document_id,source_id,external_key,snapshot_id,title,body)
  SELECT d,'fixture',k,s,'bulk','bulk' FROM n),
job AS (INSERT INTO ow.jobs(job_id,kind,dedup_key,payload,status)
  SELECT gen_random_uuid(),'document.accepted',d,jsonb_build_object('document_id',d),'succeeded'
  FROM n RETURNING job_id)
INSERT INTO ow.job_events(job_id,attempt,event)
  SELECT job_id,1,e FROM job CROSS JOIN (VALUES ('claimed'),('succeeded')) x(e)
"""


def bulk(context, tag, count, *, keys=None):
    """Documents with a snapshot, a job and two events, made on the server."""
    with context["admin"].connect() as conn:
        conn.execute(BULK, {"tag": tag, "count": count, "keys": keys or count + 1})


def collection_run(context, raw=b"unrelated feed"):
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.collection_runs(run_id,source_id,status,raw_sha256) "
            "VALUES (%s,'fixture','succeeded',%s)",
            (uuid.uuid4(), digest(raw)),
        )


def briefing(context, document):
    """A supported briefing without accepted assertions that selects one document."""
    content = {
        "schema_version": 1,
        "kind": "reviewed_assertion_digest",
        "corpus_cutoff": "2026-01-01T00:00:00+00:00",
        "selected_documents": [document],
        "items": [],
        "diversity": "not_assessed",
        "degraded": True,
        "omission_reason": "no_reviewed_assertions",
    }
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.briefings(briefing_id,content) VALUES (%s,%s)",
            (digest(json.dumps(content, sort_keys=True).encode()), Jsonb(content)),
        )


def test_dataset_far_above_the_closure_ceilings_can_be_purged(context):
    document = retired_document(context)
    bulk(context, "corpus", 2_000)
    with context["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.collection_runs(run_id,source_id,status) "
            "SELECT gen_random_uuid(),'fixture','succeeded' FROM generate_series(1,%s)",
            (record_purge.MAX_ROWS,),
        )
        total = conn.execute(
            "SELECT (SELECT count(*) FROM ow.documents)*5+"
            "(SELECT count(*) FROM ow.collection_runs) AS n"
        ).fetchone()["n"]
    assert total > 2 * record_purge.MAX_ROWS
    result = apply(context, document)
    assert result["counts"]["documents"] == 1 and result["counts"]["jobs"] == 1
    assert_absent(context, [document])
    with context["admin"].connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM ow.documents").fetchone()["n"] == 2_000


@pytest.mark.parametrize("ceiling", ["rows", "bytes", "plan", "policy"])
def test_every_remaining_purge_ceiling_still_refuses(context, monkeypatch, ceiling):
    document = retired_document(context)
    module, name = {
        "rows": (record_purge, "MAX_ROWS"),
        "bytes": (record_purge, "MAX_METADATA"),
        "plan": (record_purge, "MAX_PLAN"),
        "policy": (lifecycle, "MAX_POLICY_ROWS"),
    }[ceiling]
    monkeypatch.setattr(module, name, 2)
    with pytest.raises(WorkbenchError, match="^PURGE_LIMIT_EXCEEDED$"):
        plan(context, document)


def test_unrelated_work_between_plan_and_apply_keeps_the_plan_valid(context):
    document = retired_document(context)
    collection_run(context, b"synthetic purge raw")
    path, receipt = plan(context, document)
    collection_run(context, b"synthetic purge raw")
    neighbour = context["writer"].ingest(
        _input("Other evidence.", "neighbour"), b"other", context["store"]
    )
    briefing(context, neighbour)
    assert record_purge.apply(context["purger"], path, receipt["sha256"])["sql_deleted"]
    assert_absent(context, [document])
    assert context["reader"].document(neighbour)


@pytest.mark.parametrize("arrival", ["briefing", "job", "chunk", "shared-snapshot"])
def test_new_reference_to_the_target_makes_the_plan_stale(context, arrival):
    document = retired_document(context)
    path, receipt = plan(context, document)
    with context["admin"].connect() as conn:
        if arrival == "job":
            conn.execute(
                "INSERT INTO ow.jobs(job_id,kind,dedup_key,payload) VALUES (%s,'late','late',%s)",
                (uuid.uuid4(), Jsonb({"document_id": document})),
            )
        elif arrival == "chunk":
            conn.execute(
                "INSERT INTO ow.chunks VALUES (%s,%s,'late/1',0,0,1,%s,'x')",
                ("c" * 64, document, "c" * 64),
            )
        elif arrival == "shared-snapshot":
            conn.execute(
                "INSERT INTO ow.documents(document_id,source_id,external_key,snapshot_id,title,"
                "body) SELECT %s,source_id,%s,snapshot_id,title,body FROM ow.documents "
                "WHERE document_id=%s",
                ("d" * 64, "e" * 64, document),
            )
    if arrival == "briefing":
        briefing(context, document)
    before = state(context)
    with pytest.raises(WorkbenchError, match="^PURGE_STALE_PLAN$"):
        record_purge.apply(context["purger"], path, receipt["sha256"])
    assert state(context) == before


@pytest.mark.parametrize(
    "fault,code",
    [
        ("malformed-briefing", "PURGE_UNSUPPORTED_PRODUCT"),
        ("foreign-enrichment", "PURGE_CROSS_ITEM_REFERENCE"),
        ("foreign-assertion", "PURGE_CROSS_ITEM_REFERENCE"),
        ("returned-content", "RECOVERY_PURGED_CONTENT_PRESENT"),
        ("policy-history", "LIFECYCLE_POLICY_HISTORY_MISMATCH"),
    ],
)
def test_refusals_found_outside_the_rows_of_the_target(context, fault, code):
    """Each fault sits in a row that the closure does not select by the target."""
    document = retired_document(context)
    writer, store = context["writer"], context["store"]
    neighbour = writer.ingest(_input("Other evidence.", "neighbour"), b"other", store)
    if fault == "returned-content":
        earlier = writer.ingest(_input("Earlier evidence.", "earlier"), b"earlier", store)
        with context["admin"].connect() as conn:
            row = conn.execute(
                "SELECT source_id,external_key,snapshot_id FROM ow.documents WHERE document_id=%s",
                (earlier,),
            ).fetchone()
        change(context, earlier, "retire")
        apply(context, earlier, name="earlier.owpurge")
    with context["admin"].connect() as conn:
        job = conn.execute(
            "SELECT job_id FROM ow.jobs WHERE payload->>'document_id'=%s", (document,)
        ).fetchone()["job_id"]
        if fault == "malformed-briefing":
            conn.execute(
                "INSERT INTO ow.briefings(briefing_id,content) VALUES (%s,'{}')", ("f" * 64,)
            )
        elif fault == "foreign-enrichment":
            conn.execute(
                "INSERT INTO ow.enrichments VALUES ('foreign',%s,%s,'g','p','s','r','proposed')",
                (neighbour, job),
            )
        elif fault == "foreign-assertion":
            conn.execute(
                "INSERT INTO ow.enrichments VALUES ('own',%s,%s,'g','p','s','r','proposed')",
                (document, job),
            )
            conn.execute(
                "INSERT INTO ow.assertions VALUES ('foreign','own',%s,'s','mentions','o','st',"
                "'asserted',0,5,'Other')",
                (neighbour,),
            )
        elif fault == "returned-content":
            conn.execute(
                "INSERT INTO ow.snapshots(snapshot_id,source_id,raw_sha256,text_sha256,extractor)"
                " VALUES (%s,%s,%s,%s,'text/1')",
                (row["snapshot_id"], row["source_id"], "1" * 64, "1" * 64),
            )
            conn.execute(
                "INSERT INTO ow.documents(document_id,source_id,external_key,snapshot_id,title,"
                "body) VALUES (%s,%s,%s,%s,'returned','returned')",
                (earlier, row["source_id"], row["external_key"], row["snapshot_id"]),
            )
        else:
            conn.execute(
                "UPDATE ow.lifecycle_items SET retention_class='unrecorded' WHERE external_key="
                "(SELECT external_key FROM ow.documents WHERE document_id=%s)",
                (neighbour,),
            )
    before = state(context)
    with pytest.raises(WorkbenchError, match=f"^{code}$"):
        plan(context, document)
    assert state(context) == before
    if fault == "returned-content":  # A checkpoint capture has a check of its own.
        with pytest.raises(WorkbenchError, match=f"^{code}$"):
            recovery.checkpoint(context["admin"], context["store"], None)


def test_whole_dataset_plan_of_an_earlier_release_replays_but_never_deletes(context):
    document = retired_document(context)
    path, _ = plan(context, document)
    payload = json.loads(path.read_bytes())["payload"]
    payload.update(format=1, inventory_sha256="a" * 64)
    sha = digest(recovery._json(payload))
    path.write_bytes(recovery._json({"payload": payload, "sha256": sha}))
    before = state(context)
    with pytest.raises(WorkbenchError, match="^PURGE_PLAN_FORMAT_UNSUPPORTED$"):
        record_purge.apply(context["purger"], path, sha)
    assert state(context) == before
    # The earlier release applied it and lost the acknowledgement: the event holds its digest.
    current, receipt = plan(context, document, name="current.owpurge", operation="lost-reply")
    record_purge.apply(context["purger"], current, receipt["sha256"])
    payload.update(request=json.loads(current.read_bytes())["payload"]["request"])
    sha = digest(recovery._json(payload))
    path.write_bytes(recovery._json({"payload": payload, "sha256": sha}))
    with context["admin"].connect() as conn:
        event = conn.execute(
            "SELECT * FROM ow.lifecycle_events WHERE operation_id='lost-reply'"
        ).fetchone()
        request = lifecycle.purge_request_sha(
            event["operation_id"],
            event["source_id"],
            event["external_key"],
            event["actor"],
            event["rationale"],
            sha,
        )
        conn.execute(
            "UPDATE ow.lifecycle_events SET request_sha256=%s,result=%s "
            "WHERE operation_id='lost-reply'",
            (request, Jsonb({**event["result"], "plan_sha256": sha})),
        )
    replay = record_purge.apply(context["purger"], path, sha)
    assert replay.pop("replayed") is True
    assert record_purge.receipt(context["purger"], path, sha)["receipt"] == replay


def test_citing_briefing_behind_the_first_batch_is_still_deleted(context):
    document = retired_document(context)
    neighbour = context["writer"].ingest(
        _input("Other evidence.", "neighbour"), b"other", context["store"]
    )

    def content(cited, cutoff):
        return {
            "schema_version": 1,
            "kind": "reviewed_assertion_digest",
            "corpus_cutoff": cutoff,
            "selected_documents": [cited],
            "items": [],
            "diversity": "not_assessed",
            "degraded": True,
            "omission_reason": "no_reviewed_assertions",
        }

    def identifier(value):
        return digest(json.dumps(value, sort_keys=True).encode())

    others = [content(neighbour, f"cutoff-{i}") for i in range(45)]
    last = max(identifier(value) for value in others)
    cutoffs = (content(document, f"citing-{i}") for i in range(10_000))
    citing = next(value for value in cutoffs if identifier(value) > last)
    with context["admin"].connect() as conn:
        for value in [*others, citing]:
            conn.execute(
                "INSERT INTO ow.briefings(briefing_id,content) VALUES (%s,%s)",
                (identifier(value), Jsonb(value)),
            )
    assert apply(context, document)["counts"]["briefings"] == 1
    with context["admin"].connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM ow.briefings").fetchone()["n"] == 45


FOREIGN_KEYS = """SELECT r.relname AS source, t.relname AS target,
  (SELECT array_agg(a.attname::text ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY k(num,n)
   JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num) AS columns,
  EXISTS(SELECT 1 FROM pg_index i WHERE i.indrelid=c.conrelid AND i.indisvalid
    AND i.indpred IS NULL AND (
      -- The leading columns of the index are the columns of the key, in any order,
      (i.indnkeyatts>=cardinality(c.conkey)
        AND (i.indkey::int2[])[0:cardinality(c.conkey)-1] @> c.conkey)
      -- or a unique index on some of them finds at most one row.
      OR (i.indisunique AND c.conkey @> (i.indkey::int2[])[0:i.indnkeyatts-1]))) AS indexed
FROM pg_constraint c JOIN pg_class r ON r.oid=c.conrelid JOIN pg_class t ON t.oid=c.confrelid
JOIN pg_namespace n ON n.oid=t.relnamespace WHERE c.contype='f' AND n.nspname='ow'"""

UNINDEXED = {
    # The primary key starts with generation_id. PostgreSQL 18 skips over its few values,
    # so a lookup by document alone stays fast (measured in ADR-0077).
    ("retrieval_members", ("document_id",)),
}


def test_every_key_checked_by_a_purge_delete_has_an_index(context):
    """A deleted row without one makes PostgreSQL read the whole referencing table."""
    with context["admin"].connect() as conn:
        keys = conn.execute(FOREIGN_KEYS).fetchall()
    checked = [k for k in keys if k["target"] in record_purge.DELETE_ORDER]
    assert len(checked) > 10
    missing = {(k["source"], tuple(k["columns"])) for k in checked if not k["indexed"]}
    expected = UNINDEXED if os.environ.get("OW_TEST_RETRIEVAL") == "1" else set()
    assert missing == expected
