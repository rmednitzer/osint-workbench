"""Operator repair of failed jobs: listing, acknowledgement, fenced requeue and their limits."""

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from importlib.resources import files

import psycopg
import pytest
from psycopg.types.json import Jsonb

from osint_workbench import cloud, recovery
from osint_workbench.contracts import DocumentInput
from osint_workbench.database import MIGRATIONS, SCHEMA_VERSION, Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.health import check
from osint_workbench.jobs import Jobs
from osint_workbench.service import ReadService
from osint_workbench.text import digest
from osint_workbench.worker import run_once
from tests.test_lifecycle import change
from tests.test_record_purge import apply as purge
from tests.test_record_purge import context as context
from tests.test_recovery import _rewrite, isolated, policy_arguments, published_pair

pytestmark = pytest.mark.integration
LIMITS = {"max_source_age_seconds": 300, "max_pending_jobs": 0, "max_failed_jobs": 0}
ENRICH = "document.enrich/" + "a" * 64


def item(text="Synthetic repair evidence.", external="one"):
    return DocumentInput(source_id="manual", external_id=external, title="Fixture", text=text)


def fail(writer, job_id, code):
    """Claim one job and fail it for good, as a worker does."""
    jobs = Jobs(writer)
    with writer.connect() as conn:
        kind = conn.execute("SELECT kind FROM ow.jobs WHERE job_id=%s", (job_id,)).fetchone()[
            "kind"
        ]
    job = jobs.claim(kinds=[kind])
    assert str(job["job_id"]) == job_id
    jobs.fail(job_id, job["fence"], code, retryable=False)
    return job


@pytest.fixture
def failed(databases, tmp_path):
    writer, reader, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    receipt = writer.ingest(item(), b"raw", store, describe=True)
    job_id = receipt["processing"]["job_id"]
    lease = fail(writer, job_id, "EVIDENCE_UNAVAILABLE")
    return writer, reader, roles, store, receipt["document_id"], job_id, lease


def sample(reader, store):
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    return check(service, **LIMITS, profile_states=True)


def test_import_only_work_leaves_a_ready_installation(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(item(), b"raw", store)
    assert sample(reader, store)["reasons"] == ["HEALTH_PENDING_JOBS_EXCEEDED"]
    assert run_once(writer, store)["status"] == "succeeded"
    result = sample(reader, store)
    assert result["ready"] and result["reasons"] == []
    assert result["facts"]["pending_jobs"] == 0
    assert result["facts"]["uncollected_sources"] == result["facts"]["enabled_sources"] == 1
    assert result["profiles"]["acquisition"] == "manual"


def test_chunk_worker_records_its_event_as_done(databases, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(item(), b"raw", store)
    worker = Database(roles["chunk"])
    result = run_once(worker, store)
    assert result["status"] == "succeeded"
    event = Jobs(writer).inspect(result["downstream_enqueue"]["job_id"])
    assert (event["kind"], event["status"], event["attempt"]) == (
        "document.chunked",
        "succeeded",
        0,
    )


def test_listing_is_bounded_and_filtered(failed):
    writer, *_, document, job_id, _ = failed
    jobs = Jobs(writer)
    other = writer.enqueue(ENRICH, "other", {})
    fail(writer, other, "INVALID_MODEL_RESULT")
    listed = jobs.failed()
    assert [str(row["job_id"]) for row in listed["jobs"]] == [job_id, other]
    assert listed["jobs"][0]["document_id"] == document and not listed["truncated"]
    assert listed["jobs"][0]["attempt"] == 1 and listed["jobs"][0]["max_attempts"] == 5
    assert jobs.failed(limit=1)["truncated"] and len(jobs.failed(limit=1)["jobs"]) == 1
    assert [str(r["job_id"]) for r in jobs.failed(kind=ENRICH)["jobs"]] == [other]
    assert [str(r["job_id"]) for r in jobs.failed(code="EVIDENCE_UNAVAILABLE")["jobs"]] == [job_id]
    for bad in (0, 501, True):
        with pytest.raises(WorkbenchError, match="INVALID_LIST_LIMIT"):
            jobs.failed(limit=bad)


def test_acknowledgement_is_append_only_and_ends_at_the_next_event(failed):
    writer, reader, roles, store, _, job_id, _ = failed
    jobs = Jobs(writer)
    assert sample(reader, store)["reasons"] == ["HEALTH_FAILED_JOBS_EXCEEDED"]
    with pytest.raises(WorkbenchError, match="JOB_ATTEMPT_CHANGED"):
        jobs.acknowledge(job_id, 2, "operator", "wrong failure")
    for actor, why in ((" ", "x"), ("a" * 97, "x"), ("a", ""), ("a", "x" * 2001)):
        with pytest.raises(WorkbenchError, match="INVALID_ACKNOWLEDGEMENT"):
            jobs.acknowledge(job_id, 1, actor, why)
    assert jobs.acknowledge(job_id, 1, "operator", "store was unmounted")["recorded"]
    assert not jobs.acknowledge(job_id, 1, "operator", "again")["recorded"]
    result = sample(reader, store)
    assert result["ready"] and result["profiles"]["jobs"] == "ready"
    assert result["facts"]["failed_jobs"] == result["facts"]["acknowledged_failed_jobs"] == 1
    assert jobs.failed()["jobs"] == []
    assert jobs.failed(include_acknowledged=True)["jobs"][0]["acknowledged"]
    [record] = jobs.inspect(job_id)["acknowledgements"]
    assert record["rationale"] == "store was unmounted"
    assert record["database_principal"] == "ow_test_writer"
    for statement in (
        "UPDATE ow.job_acknowledgements SET rationale='rewritten'",
        "DELETE FROM ow.job_acknowledgements",
        "INSERT INTO ow.job_acknowledgements(job_id,event_id,actor,rationale,database_principal)"
        " SELECT job_id,0,'a','b','forged' FROM ow.jobs",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), writer.connect() as conn:
            conn.execute(statement)
    # A row that names an event number far ahead hides nothing, now or later.
    other = writer.enqueue("document.unknown", "forged", {})
    fail(writer, other, "BOOM")
    with writer.connect() as conn:
        conn.execute(
            "INSERT INTO ow.job_acknowledgements(job_id,event_id,actor,rationale)"
            " VALUES (%s,9000000000000000000,'a','b')",
            (other,),
        )
    assert [str(row["job_id"]) for row in jobs.failed()["jobs"]] == [other]
    assert sample(reader, store)["facts"]["acknowledged_failed_jobs"] == 1
    jobs.cancel(other)  # A failed job stays failed.
    # A new failure after a requeue counts again.
    jobs.requeue(job_id, 1)
    fail(writer, job_id, "EVIDENCE_UNAVAILABLE")
    assert sample(reader, store)["reasons"] == ["HEALTH_FAILED_JOBS_EXCEEDED"]
    assert not jobs.failed()["jobs"][0]["acknowledged"]


def test_concurrent_requeues_of_one_job_act_once(failed):
    writer, _, roles, _, _, job_id, _ = failed
    outcomes = []

    def requeue():
        try:
            outcomes.append(Jobs(writer).requeue(job_id, 1)["status"])
        except WorkbenchError as exc:
            outcomes.append(exc.code)

    threads = [threading.Thread(target=requeue) for _ in range(2)]
    with psycopg.connect(roles["admin"]) as holder:
        holder.execute("SELECT 1 FROM ow.jobs WHERE job_id=%s FOR UPDATE", (job_id,))
        for thread in threads:
            thread.start()
        with psycopg.connect(roles["admin"], autocommit=True) as observer:
            deadline = time.monotonic() + 4
            while observer.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                "AND wait_event_type='Lock'"
            ).fetchone() != (2,):
                assert time.monotonic() < deadline
                time.sleep(0.01)
    for thread in threads:
        thread.join(10)
    assert sorted(outcomes) == ["JOB_NOT_FAILED", "ready"]
    events = [e["event"] for e in Jobs(writer).inspect(job_id)["events"]]
    assert events.count("requeued") == 1


def test_requeue_keeps_fencing_attempt_bound_and_history(failed):
    writer, _, roles, store, _, job_id, old = failed
    jobs = Jobs(writer)
    with pytest.raises(WorkbenchError, match="JOB_ATTEMPT_CHANGED"):
        jobs.requeue(job_id, 0)
    assert jobs.requeue(job_id, 1)["status"] == "ready"
    with pytest.raises(WorkbenchError, match="JOB_NOT_FAILED"):
        jobs.requeue(job_id, 1)
    before = jobs.inspect(job_id)
    for act in (
        lambda: jobs.finish(job_id, old["fence"], {}),
        lambda: jobs.fail(job_id, old["fence"], "LATE"),
        lambda: jobs.renew(job_id, old["fence"]),
    ):
        with pytest.raises(WorkbenchError, match="STALE_JOB_LEASE"):
            act()
    new = jobs.claim(kinds=["document.accepted"])
    assert new["attempt"] == 2 and new["fence"] != old["fence"]
    with pytest.raises(WorkbenchError, match="STALE_JOB_LEASE"):
        jobs.fail(job_id, old["fence"], "LATE")
    jobs.fail(job_id, new["fence"], "EVIDENCE_UNAVAILABLE", retryable=False)
    for attempt in (2, 3, 4):
        jobs.requeue(job_id, attempt)
        fail(writer, job_id, "EVIDENCE_UNAVAILABLE")
    with pytest.raises(WorkbenchError, match="JOB_ATTEMPTS_EXHAUSTED"):
        jobs.requeue(job_id, 5)
    history = jobs.inspect(job_id)["events"]
    assert history[: len(before["events"])] == before["events"]
    assert before["events"][-1]["event"] == "requeued"
    assert before["events"][-1]["code"] == "EVIDENCE_UNAVAILABLE"
    assert [e["attempt"] for e in history if e["event"] == "claimed"] == [1, 2, 3, 4, 5]


def test_requeued_job_completes_under_the_chunk_worker(failed):
    writer, _, roles, store, _, job_id, _ = failed
    Jobs(writer).requeue(job_id, 1)
    result = run_once(Database(roles["chunk"]), store)
    assert (result["status"], result["job_id"]) == ("succeeded", job_id)


@pytest.mark.parametrize("login", ["chunk", "local_enricher", "dispatcher", "reader", "collector"])
def test_workers_readers_and_collectors_cannot_repair(failed, login):
    writer, _, roles, *_, job_id, _ = failed
    jobs = Jobs(writer)
    before = jobs.inspect(job_id)
    other = Database(roles[login])
    for act in (
        lambda: Jobs(other).requeue(job_id, 1),
        lambda: Jobs(other).acknowledge(job_id, 1, "a", "b"),
        lambda: Jobs(other).failed(),
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            act()
    for statement in (
        "INSERT INTO ow.job_acknowledgements(job_id,event_id,actor,rationale)"
        " VALUES (%s,9223372036854775807,'a','b')",
        "UPDATE ow.jobs SET status='ready' WHERE job_id=%s",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), other.connect() as conn:
            conn.execute(statement, (job_id,))
    assert jobs.inspect(job_id) == before


def test_requeue_refuses_work_that_cannot_or_must_not_run_again(databases, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    jobs = Jobs(writer)
    old = writer.ingest(item("Old text."), b"old", store, describe=True)
    latest = writer.ingest(item("Current text."), b"new", store, describe=True)
    current = latest["document_id"]
    jobs.cancel(latest["processing"]["job_id"])
    gone = writer.ingest(item("Retired text.", "two"), b"gone", store, describe=True)
    jobs.cancel(old["processing"]["job_id"])
    jobs.cancel(gone["processing"]["job_id"])

    def failed_job(kind, name, document, code):
        job_id = writer.enqueue(kind, name, {"document_id": document})
        fail(writer, job_id, code)
        return job_id

    def refused(job_id, code):
        before = jobs.inspect(job_id)
        with pytest.raises(WorkbenchError, match=f"^{code}$"):
            jobs.requeue(job_id, 1)
        assert jobs.inspect(job_id) == before

    for code, expected in (
        ("CHUNK_INTEGRITY_MISMATCH", "JOB_CANNOT_SUCCEED"),
        ("REMOTE_DATA_CLASS_NOT_ALLOWED", "JOB_CANNOT_SUCCEED"),
        ("GENERATION_CONTEXT_EXCEEDED", "JOB_CANNOT_SUCCEED"),
        ("INVALID_GENERATION_INPUT", "JOB_CANNOT_SUCCEED"),
        ("REMOTE_ROUTE_DISABLED", "JOB_CANNOT_SUCCEED"),
        ("INFERENCE_OUTCOME_UNKNOWN", "JOB_OUTCOME_UNKNOWN"),
    ):
        refused(failed_job(ENRICH, code, current, code), expected)
    refused(failed_job("document.unknown", "kind", current, "BOOM"), "JOB_KIND_NOT_REQUEUEABLE")
    refused(
        failed_job(ENRICH, "stale", old["document_id"], "INFERENCE_UNAVAILABLE"),
        "STALE_ENRICHMENT_SOURCE",
    )
    retired = failed_job(ENRICH, "retired", gone["document_id"], "INFERENCE_UNAVAILABLE")
    accepted = failed_job("document.accepted", "gone", gone["document_id"], "BOOM")
    change(Database(roles["lifecycle"]), gone["document_id"], "retire")
    refused(retired, "DOCUMENT_RETIRED_OR_EXPIRED")
    refused(accepted, "DOCUMENT_RETIRED_OR_EXPIRED")
    # A restore cannot show what happened to inference work after the checkpoint.
    refused(
        failed_job(ENRICH, "restored", current, "RECOVERY_RECONCILIATION_REQUIRED"),
        "JOB_RECOVERY_UNSAFE",
    )
    # Chunking is local and repeatable, also after a restore.
    chunk = failed_job(
        "document.accepted", "restored-chunk", current, "RECOVERY_RECONCILIATION_REQUIRED"
    )
    assert jobs.requeue(chunk, 1)["status"] == "ready"


@pytest.mark.parametrize(
    "status,settled,allowed",
    [
        ("denied", False, True),
        ("released", False, True),
        ("outcome_unknown", False, False),
        ("completed", False, False),
        ("dispatched", False, False),
        ("outcome_unknown", True, True),
    ],
)
def test_requeue_follows_the_replay_rule_of_the_cloud_ledger(
    databases, tmp_path, status, settled, allowed
):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    document = writer.ingest(item(), b"raw", store)
    job_id = writer.enqueue(ENRICH, "remote", {"document_id": document})
    fail(writer, job_id, "REMOTE_HTTP_FAILURE")
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "INSERT INTO ow.remote_operations(attempt_id,operation_id,route_id,policy_sha256,"
            "task,decision,packet_sha256,currency,reserved,status) "
            "VALUES (%s,%s,'fixture',%s,'structured_extraction',%s,%s,'EUR',0,%s)",
            (
                uuid.uuid4(),
                job_id,
                "a" * 64,
                "denied" if status == "denied" else "conforming",
                "b" * 64,
                status,
            ),
        )
    if settled:
        [row] = cloud.unsettled(Database(roles["accounting"]))["attempts"]
        cloud.settle(
            Database(roles["accounting"]),
            cloud.Settlement(
                attempt_id=uuid.UUID(row["attempt_id"]),
                basis="provider_statement",
                cost="0",
                currency="EUR",
                evidence_sha256="c" * 64,
                actor="fixture",
                rationale="synthetic",
            ),
        )
    if allowed:
        assert Jobs(writer).requeue(job_id, 1)["status"] == "ready"
    else:
        with pytest.raises(WorkbenchError, match="^JOB_REMOTE_UNSETTLED$"):
            Jobs(writer).requeue(job_id, 1)


def test_cli_lists_acknowledges_and_requeues(failed):
    *_, roles, _, _, job_id, _ = failed
    env = {k: v for k, v in os.environ.items() if not k.startswith("OW_")}
    env["OW_WRITER_DSN"] = roles["writer"]

    def cli(*arguments):
        done = subprocess.run(
            [sys.executable, "-I", "-m", "osint_workbench.cli", "job", *arguments],
            capture_output=True,
            text=True,
            timeout=15,
            env=env,
        )
        return json.loads(done.stdout or done.stderr)

    listed = cli("list", "--error-code", "EVIDENCE_UNAVAILABLE", "--limit", "5")
    assert [row["job_id"] for row in listed["jobs"]] == [job_id]
    assert cli("acknowledge", job_id, "--attempt", "1") == {"error": "INVALID_ACKNOWLEDGEMENT"}
    recorded = cli(
        "acknowledge", job_id, "--attempt", "1", "--actor", "operator", "--rationale", "seen"
    )
    assert recorded["recorded"]
    assert cli("list")["jobs"] == []
    assert cli("list", "--include-acknowledged")["jobs"][0]["acknowledged"]
    assert cli("requeue", job_id) == {"error": "JOB_ATTEMPT_CHANGED"}
    assert cli("requeue", job_id, "--attempt", "1")["status"] == "ready"
    assert cli("inspect") == {"error": "INVALID_JOB_IDENTITY"}


def test_upgrade_from_core15_records_stored_chunk_events(roles):
    with isolated(roles, retrieval=False) as target:
        with psycopg.connect(target["admin"]) as conn:
            conn.execute("DROP SCHEMA ow_capacity, ow CASCADE")
            for version, name in enumerate(MIGRATIONS[:15], 1):
                script = files("osint_workbench").joinpath(name).read_text()
                conn.execute(script)
                conn.execute(
                    "INSERT INTO ow.migrations VALUES (%s,%s)", (version, digest(script.encode()))
                )
            for name, kind, status, code in (
                ("ready", "document.chunked", "ready", None),
                ("running", "document.chunked", "running", None),
                ("restored", "document.chunked", "failed", "RECOVERY_RECONCILIATION_REQUIRED"),
                ("cancelled", "document.chunked", "cancelled", None),
                ("work", "document.accepted", "ready", None),
                ("broken", "document.accepted", "failed", "RECOVERY_RECONCILIATION_REQUIRED"),
            ):
                conn.execute(
                    "INSERT INTO ow.jobs(job_id,kind,dedup_key,payload,status,last_error)"
                    " VALUES (gen_random_uuid(),%s,%s,%s,%s,%s)",
                    (kind, name, Jsonb({}), status, code),
                )
            # Only a row with a history gets a closing event.
            conn.execute(
                "INSERT INTO ow.job_events(job_id,attempt,event,code) "
                "SELECT job_id,0,'failed',last_error FROM ow.jobs WHERE dedup_key='restored'"
            )
        migrate(target["admin"])
        migrate(target["admin"])
        with psycopg.connect(target["admin"]) as conn:
            assert dict(conn.execute("SELECT dedup_key,status FROM ow.jobs").fetchall()) == {
                "ready": "succeeded",
                "running": "succeeded",
                "restored": "succeeded",
                "cancelled": "cancelled",
                "work": "ready",
                "broken": "failed",
            }
            assert conn.execute(
                "SELECT j.dedup_key FROM ow.job_events e JOIN ow.jobs j USING(job_id) "
                "WHERE e.code='EVENT_RECORDED'"
            ).fetchall() == [("restored",)]
        Database(target["reader"]).validate_reader()
        Database(target["collector"]).validate_collector()
        Database(target["chunk"]).validate_worker("ow_chunk_worker")


@pytest.mark.parametrize("core", [15, 16, SCHEMA_VERSION])
def test_restore_keeps_acknowledgements_and_records_old_chunk_events(databases, tmp_path, core):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    receipt = writer.ingest(item(), b"raw", store, describe=True)
    job_id = receipt["processing"]["job_id"]
    fail(writer, job_id, "EVIDENCE_UNAVAILABLE")
    if core >= 16:
        Jobs(writer).acknowledge(job_id, 1, "operator", "retained")
    event = writer.enqueue("document.chunked", "event", {"document_id": receipt["document_id"]})
    path = tmp_path / "checkpoint.owcp"
    sha = recovery.checkpoint(Database(roles["admin"]), store, path)["sha256"]
    if core == 15:

        def older(payload):
            published_pair(payload, 15)
            # Core 15 stored the event as unfinished work.
            for row in payload["tables"]["jobs"]:
                if row["job_id"] == event:
                    row["status"] = "ready"

        sha = _rewrite(path, older)
    elif core == 16:
        sha = _rewrite(path, lambda payload: published_pair(payload, 16))
    retrieval = os.environ.get("OW_TEST_RETRIEVAL") == "1"
    with isolated(roles, retrieval=retrieval) as target:
        result = recovery.restore(
            Database(target["admin"]),
            path,
            sha,
            tmp_path / "restored",
            **policy_arguments(roles, path),
        )
        assert result["quarantined_jobs"] == 0
        assert result["adopted_core_v16"] == (core == 16)
        jobs = Jobs(Database(target["writer"]))
        assert jobs.inspect(event)["status"] == "succeeded"
        assert len(jobs.inspect(job_id)["acknowledgements"]) == (core >= 16)
        assert len(jobs.failed()["jobs"]) == (core == 15)


def test_purge_removes_acknowledgements_with_their_job(context):
    writer, store = context["writer"], context["store"]
    receipt = writer.ingest(item(), b"raw", store, describe=True)
    job_id = receipt["processing"]["job_id"]
    fail(writer, job_id, "EVIDENCE_UNAVAILABLE")
    Jobs(writer).acknowledge(job_id, 1, "operator", "retired next")
    change(context["operator"], receipt["document_id"], "retire")
    result = purge(context, receipt["document_id"])
    assert result["counts"]["job_acknowledgements"] == result["counts"]["jobs"] == 1
    with context["admin"].connect() as conn:
        assert not conn.execute("SELECT 1 FROM ow.job_acknowledgements").fetchone()
