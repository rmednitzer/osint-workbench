"""Actual runtime principals must not acquire sibling mutation authority."""

import json
from decimal import Decimal

import psycopg
import pytest

from osint_workbench import cloud, intelligence
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.jobs import Jobs
from osint_workbench.local_api import LocalApiGenerator
from osint_workbench.worker import run_once
from tests.test_cloud import policy, route
from tests.test_intelligence import setup
from tests.test_local_api import api_peer, manifest
from tests.test_operational_recovery import cli

pytestmark = pytest.mark.integration


def test_unregistered_dispatcher_refused_even_on_an_empty_queue(databases, tmp_path):
    _, _, roles = databases
    config = tmp_path / "policy.json"
    config.write_text(json.dumps({"schema_version": 1, "routes": [route()]}))
    cli(
        ["enrich", "work-once", "--route", "fixture-eu", "--cloud-policy", str(config)],
        role="OW_DISPATCH_DSN",
        dsn=roles["dispatcher"],
        root=tmp_path,
        error="WORKER_REGISTRATION_MISSING",
    )


def test_wrong_generator_refused_before_local_readiness_or_claim(databases, tmp_path):
    writer, _, roles, store, document = setup(databases, tmp_path)
    with api_peer() as (url, calls):
        selected = manifest(url)
        config = tmp_path / "api.json"
        config.write_text(selected.model_dump_json())
        job = intelligence.enqueue(
            writer, LocalApiGenerator(selected), document, data_class="public"
        )
        with psycopg.connect(roles["admin"]) as conn:
            conn.execute(
                "INSERT INTO ow.worker_kinds VALUES ('ow_test_local_enricher',%s,'local')",
                ("document.enrich/" + "a" * 64,),
            )
        cli(
            ["enrich", "work", "--local-api-manifest", str(config)],
            role="OW_ENRICHMENT_DSN",
            dsn=roles["local_enricher"],
            root=store.root,
            error="WORKER_REGISTRATION_MISSING",
        )
        assert not calls
    with writer.connect() as conn:
        assert conn.execute(
            "SELECT status,attempt FROM ow.jobs WHERE job_id=%s", (job,)
        ).fetchone() == {"status": "ready", "attempt": 0}
        assert not conn.execute("SELECT 1 FROM ow.job_events WHERE job_id=%s", (job,)).fetchone()


def test_registration_must_match_both_login_and_execution_class(databases):
    _, _, roles = databases
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "INSERT INTO ow.worker_kinds VALUES ('ow_test_local_enricher',%s,'remote')",
            ("document.enrich/" + "a" * 64,),
        )
    with pytest.raises(WorkbenchError, match="^WORKER_REGISTRATION_MISSING$"):
        Database(roles["local_enricher"]).validate_worker("ow_local_enricher")
    with pytest.raises(WorkbenchError, match="^WORKER_REGISTRATION_MISSING$"):
        Database(roles["dispatcher"]).validate_worker("ow_dispatcher")


def test_only_the_claiming_login_can_renew_a_live_lease(databases):
    writer, _, roles = databases
    writer.enqueue("document.accepted", "lease", {})
    owner, peer = Database(roles["chunk"]), Database(roles["chunk_peer"])
    owner.validate_worker("ow_chunk_worker")
    peer.validate_worker("ow_chunk_worker")
    job = Jobs(owner).claim(kinds=["document.accepted"], lease_seconds=300)
    # Give the peer the real current fence so that only lease ownership differs.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        Jobs(peer).renew(job["job_id"], job["fence"])
    Jobs(owner).renew(job["job_id"], job["fence"])
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "UPDATE ow.jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s",
            (job["job_id"],),
        )
    reclaimed = Jobs(peer).claim(kinds=["document.accepted"])
    assert reclaimed["job_id"] == job["job_id"] and reclaimed["fence"] != job["fence"]
    Jobs(peer).renew(reclaimed["job_id"], reclaimed["fence"])


def test_chunk_login_executes_but_cannot_mutate_sibling_or_terminal_jobs(databases, tmp_path):
    writer, _, roles, store, _ = setup(databases, tmp_path)
    chunk = Database(roles["chunk"])
    chunk.validate_worker("ow_chunk_worker")
    sibling = writer.enqueue("document.enrich/" + "a" * 64, "sibling", {"fixture": True})
    with chunk.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.jobs SET status='cancelled' WHERE job_id=%s", (sibling,))
    with chunk.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.remote_operations SET status='released'")
    assert run_once(chunk, store)["status"] == "succeeded"
    with chunk.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.jobs SET status='ready' WHERE kind='document.accepted'")
    with pytest.raises(WorkbenchError, match="^UNSAFE_WORKER_IDENTITY$"):
        writer.validate_worker("ow_chunk_worker")


def test_enrichment_kind_registration_separates_local_and_remote_jobs(databases, tmp_path):
    writer, _, roles, _, _ = setup(databases, tmp_path)
    local_kind, remote_kind = "document.enrich/" + "a" * 64, "document.enrich/" + "b" * 64
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "INSERT INTO ow.worker_kinds VALUES ('ow_test_local_enricher',%s,'local') "
            "ON CONFLICT (database_principal) DO UPDATE SET kind=excluded.kind",
            (local_kind,),
        )
    local = Database(roles["local_enricher"])
    local.validate_worker("ow_local_enricher")
    writer.enqueue(local_kind, "local", {})
    remote = writer.enqueue(remote_kind, "remote", {})
    claimed = Jobs(local).claim(kinds=[local_kind])
    assert claimed["kind"] == local_kind
    with local.connect() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(
            "INSERT INTO ow.job_events(job_id,attempt,event) VALUES (%s,1,'failed')", (remote,)
        )
    with local.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.jobs SET status='failed' WHERE job_id=%s", (remote,))
    with local.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.worker_kinds SET kind=%s", (remote_kind,))
    with local.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE ow.remote_operations SET status='released'")


def test_dispatcher_cannot_release_another_principals_attempt(databases, tmp_path):
    writer, _, roles, _, _ = setup(databases, tmp_path)
    parsed, sha = policy(route())
    led = cloud.Ledger(writer)
    attempt, _, _ = led.record(
        operation_id="owner-test",
        route=parsed.routes[0],
        policy_sha=sha,
        task="structured_extraction",
        data_class="public",
        decision="conforming",
        reason=None,
        packet_sha="d" * 64,
        reserve=Decimal("0.01"),
    )
    led.transition(attempt, "reserved", "dispatched")
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "INSERT INTO ow.worker_kinds VALUES ('ow_test_dispatcher',%s,'remote')",
            ("document.enrich/" + "b" * 64,),
        )
    dispatcher = Database(roles["dispatcher"])
    dispatcher.validate_worker("ow_dispatcher")
    with dispatcher.connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "UPDATE ow.remote_operations SET status='released' WHERE attempt_id=%s", (attempt,)
            )
    assert cloud.exposure(dispatcher, "fixture-eu", "EUR") == Decimal("0.01")


def test_reported_usage_cannot_reopen_capacity_before_settlement(databases, tmp_path):
    writer, _, _, _, _ = setup(databases, tmp_path)
    parsed, sha = policy(route(cap="0.01"))
    led = cloud.Ledger(writer)
    args = dict(
        route=parsed.routes[0],
        policy_sha=sha,
        task="structured_extraction",
        data_class="public",
        decision="conforming",
        reason=None,
        packet_sha="d" * 64,
        reserve=Decimal("0.01"),
    )
    attempt, decision, _ = led.record(operation_id="first", **args)
    assert decision == "conforming"
    led.transition(attempt, "reserved", "dispatched")
    led.transition(
        attempt,
        "dispatched",
        "completed",
        usage="reported",
        input_tokens=1,
        output_tokens=0,
        estimated_cost=Decimal("0.000000001"),
    )
    _, decision, reason = led.record(operation_id="next", **args)
    assert (decision, reason) == ("denied", "BUDGET_EXHAUSTED")
