"""Policy capacity at real PostgreSQL write and rollback boundaries."""

import concurrent.futures
import json
from datetime import UTC, datetime

import psycopg
import pytest

from osint_workbench import api_acquisition, database, lifecycle, record_purge, recovery
from osint_workbench.api_parser import parse
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from tests.test_api_acquisition import state as api_state
from tests.test_api_transport import source
from tests.test_record_purge import _waiting, change, plan, retired_document, state
from tests.test_record_purge import context as context
from tests.test_recovery import _input, isolated

pytestmark = pytest.mark.integration
LIMIT = "^LIFECYCLE_LIMIT_EXCEEDED$"


def fill(context, count):
    """Existing manual items, without the cost of 100,000 document versions."""
    with context["admin"].connect() as conn:
        conn.execute("SET LOCAL statement_timeout='60s'")
        conn.execute(
            "INSERT INTO ow.lifecycle_items(source_id,external_key) "
            "SELECT 'padding',lpad(to_hex(n),64,'0') FROM generate_series(1,%s) n",
            (count,),
        )


def usage(context):
    with context["admin"].connect() as conn:
        stored = conn.execute("SELECT * FROM ow_capacity.policy").fetchone()
        actual = conn.execute("SELECT * FROM ow_capacity.measure()").fetchone()
    assert set(stored.pop("nonempty")) == set(actual.pop("nonempty"))
    assert stored == actual
    return stored["policy_rows"], stored["policy_bytes"]


@pytest.fixture
def previous(roles, monkeypatch):
    with isolated(roles, retrieval=False) as target:
        with Database(target["admin"]).connect() as conn:
            conn.execute("DROP SCHEMA ow_capacity, ow CASCADE")
        with monkeypatch.context() as prior:
            prior.setattr(database, "MIGRATIONS", database.MIGRATIONS[:16])
            database.migrate(target["admin"])
        yield target


def test_core16_oversize_upgrade_refuses_without_discarding_history(previous, tmp_path):
    admin = Database(previous["admin"])
    with pytest.raises(WorkbenchError, match="^LIFECYCLE_CAPACITY_UNAVAILABLE$"):
        Database(previous["writer"]).ingest(_input(), b"old", EvidenceStore(tmp_path / "objects"))
    fill({"admin": admin}, lifecycle.MAX_POLICY_ROWS + 1)
    with pytest.raises(WorkbenchError, match=LIMIT):
        database.migrate(previous["admin"])
    with admin.connect() as conn:
        assert conn.execute("SELECT max(version) AS v FROM ow.migrations").fetchone()["v"] == 16
        assert not conn.execute("SELECT 1 FROM pg_namespace WHERE nspname='ow_capacity'").fetchone()
        assert (
            conn.execute("SELECT count(*) AS n FROM ow.lifecycle_items").fetchone()["n"]
            == lifecycle.MAX_POLICY_ROWS + 1
        )


def test_explicit_default_grants_cannot_publish_the_trigger(previous):
    admin = Database(previous["admin"])
    with admin.connect() as conn:
        conn.execute("CREATE ROLE ow_test_capacity_observer NOLOGIN")
        conn.execute(
            "ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO ow_test_capacity_observer"
        )
    try:
        with pytest.raises(WorkbenchError, match="^LIFECYCLE_CAPACITY_UNAVAILABLE$"):
            database.migrate(previous["admin"])
        with admin.connect() as conn:
            assert conn.execute("SELECT max(version) AS v FROM ow.migrations").fetchone()["v"] == 16
            assert not conn.execute(
                "SELECT 1 FROM pg_namespace WHERE nspname='ow_capacity'"
            ).fetchone()
    finally:
        with admin.connect() as conn:
            conn.execute(
                "ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS "
                "FROM ow_test_capacity_observer"
            )
            conn.execute("DROP ROLE ow_test_capacity_observer")
    database.migrate(previous["admin"])


def test_revision_ceiling_alone_rolls_back_an_in_progress_hold(context):
    document = context["writer"].ingest(_input(), b"raw", context["store"])
    # A complete history hits the row limit earlier. Isolate the revision constraint.
    with context["admin"].connect() as conn:
        conn.execute("UPDATE ow.lifecycle_control SET revision=%s", (lifecycle.MAX_REVISION,))
    before = state(context), usage(context)
    with pytest.raises(WorkbenchError, match=LIMIT):
        change(context, document, "hold", hold_id="revision")
    assert (state(context), usage(context)) == before


@pytest.mark.parametrize("rollback", [False, True])
def test_last_slot_serializes_writer_and_collector(context, rollback):
    writer, store = context["writer"], context["store"]
    collector = Database(context["roles"]["collector"])
    collector.validate_collector()
    fill(context, lifecycle.MAX_POLICY_ROWS - 1)
    first = _input("First.")
    other = _input("Second.").model_copy(update={"source_id": "other"})
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        with store.transaction(writer) as conn:
            sha = store.put(first.text.encode())
            one = writer.ingest_stored(conn, first, sha, sha, "text/1", store=store)
            second = pool.submit(collector.ingest, other, b"Second.", store)
            _waiting(context, "transactionid")
            if rollback:
                conn.rollback()
        if rollback:
            two = second.result(timeout=10)
            assert collector.ingest(other, b"Second.", store) == two
        else:
            with pytest.raises(WorkbenchError, match=LIMIT):
                second.result(timeout=10)
            assert writer.ingest(first, b"First.", store) == one
    with context["admin"].connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM ow.documents").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM ow.jobs").fetchone()["n"] == 1
    assert usage(context)[0] == lifecycle.MAX_POLICY_ROWS


def test_page_failure_holds_and_retirement_leave_the_last_slot_reusable(context, monkeypatch):
    fill(context, lifecycle.MAX_POLICY_ROWS - 2)
    doc = context["writer"].ingest(_input(), b"raw", context["store"])
    before = usage(context)
    page = json.dumps(
        {
            "items": [{"id": k, "title": k, "text": k} for k in ("first", "second")],
            "next_cursor": "advance",
        }
    ).encode()
    monkeypatch.setattr(api_acquisition, "_page", lambda *args: page)
    monkeypatch.setattr(
        api_acquisition,
        "_documents",
        lambda body, source_id, deadline, adapter: parse(body, source_id, adapter),
    )
    collector = Database(context["roles"]["collector"])
    with pytest.raises(WorkbenchError, match=LIMIT):
        api_acquisition.collect_api(source(), collector, context["store"])
    progress, _, heads = api_state(context["roles"])
    assert progress["api_cursor"] is None and progress["api_page"] == 0 and heads == 1
    with pytest.raises(WorkbenchError, match=LIMIT):
        change(context, doc, "hold", hold_id="hold")
    with pytest.raises(WorkbenchError, match=LIMIT):
        change(context, doc, "retire")
    with context["admin"].connect() as conn:
        assert not conn.execute("SELECT 1 FROM ow.lifecycle_holds").fetchone()
        assert not conn.execute("SELECT 1 FROM ow.lifecycle_tombstones").fetchone()
        assert not conn.execute("SELECT 1 FROM ow.lifecycle_events").fetchone()
        assert conn.execute("SELECT status FROM ow.jobs").fetchall() == [{"status": "ready"}]
        assert conn.execute(
            "SELECT accepted_documents,error_code FROM ow.collection_runs"
        ).fetchone() == {"accepted_documents": 0, "error_code": "LIFECYCLE_LIMIT_EXCEEDED"}
    assert usage(context) == before
    request = lifecycle.Change(
        action="retention",
        document_id=doc,
        operation_id="last",
        actor="fixture",
        rationale="one event",
        retention_class="manual",
    )
    accepted = lifecycle.apply(context["operator"], request)
    assert accepted["revision"] == 1
    assert lifecycle.apply(context["operator"], request) == {**accepted, "replayed": True}
    assert usage(context)[0] == lifecycle.MAX_POLICY_ROWS


def test_escaped_bytes_match_export_and_rollback_refused_purge(context):
    doc = context["writer"].ingest(_input(), b"raw", context["store"])
    note = 'quote" line\n\t\\\x7f\u0080\u07ff\u0800\uffff\U00010000\U0010ffff' + "\U0001f331" * 1900

    def check(index):
        path = context["tmp"] / f"policy-{index}"
        lifecycle.export_policy(context["operator"], path)
        measured = recovery.checkpoint(context["admin"], context["store"], None)["usage"]
        assert usage(context) == (measured["policy_rows"]["used"], path.stat().st_size)
        assert measured["policy_bytes"]["used"] == path.stat().st_size

    check(0)
    change(context, doc, "hold", hold_id="one")
    check(1)
    change(context, doc, "release", hold_id="one")
    for n in range(8):
        lifecycle.apply(
            context["operator"],
            lifecycle.Change(
                document_id=doc,
                action="retention",
                operation_id=f"retention-{n}",
                actor="fixture",
                retention_class="research",
                rationale=note,
                retain_until=datetime(2099, 1, 1, 12, 23, 9, 417000, tzinfo=UTC),
            ),
        )
    check(2)
    change(context, doc, "retention", retention_class="manual")
    change(context, doc, "retire")
    check(3)
    path, reviewed = plan(context, doc, rationale=note)
    args = context["purger"], path, reviewed["sha256"]
    before = state(context)
    # Force the final event past the real constraint after the deletion work.
    with context["admin"].connect() as conn:
        conn.execute("UPDATE ow_capacity.policy SET policy_bytes=%s", (lifecycle.MAX_POLICY,))
    with pytest.raises(WorkbenchError, match=LIMIT):
        record_purge.apply(*args)
    assert state(context) == before
    with pytest.raises(WorkbenchError, match="^PURGE_RECEIPT_NOT_FOUND$"):
        record_purge.receipt(*args)
    with context["admin"].connect() as conn:
        conn.execute(
            "UPDATE ow_capacity.policy SET policy_bytes=(ow_capacity.measure()).policy_bytes"
        )
    assert record_purge.apply(*args)["sql_deleted"]
    check(4)


def test_capacity_is_private_and_missing_guard_fails_closed(context):
    for db in (
        context["writer"],
        Database(context["roles"]["collector"]),
        context["operator"],
        context["purger"],
    ):
        with db.connect() as conn:
            assert not conn.execute(
                "SELECT has_schema_privilege(current_user,'ow_capacity','USAGE') OR "
                "has_function_privilege(current_user,'ow.guard_lifecycle_capacity()',"
                "'EXECUTE') AS access"
            ).fetchone()["access"]
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute("UPDATE ow_capacity.policy SET policy_rows=0")
    doc = retired_document(context)
    before = state(context)
    with context["admin"].connect() as conn:
        conn.execute("ALTER TABLE ow.lifecycle_items DISABLE TRIGGER reserve_policy_rows")
    try:
        with pytest.raises(WorkbenchError, match="^LIFECYCLE_CAPACITY_UNAVAILABLE$"):
            context["writer"].ingest(_input("More.", "other"), b"new", context["store"])
        with pytest.raises(WorkbenchError, match="^LIFECYCLE_CAPACITY_UNAVAILABLE$"):
            change(context, doc, "hold", hold_id="denied")
        assert state(context) == before
    finally:
        with context["admin"].connect() as conn:
            conn.execute("ALTER TABLE ow.lifecycle_items ENABLE TRIGGER reserve_policy_rows")
