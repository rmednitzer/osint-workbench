"""Domain evidence stays independent of reviewer authority and of raw heads."""

import json
import os
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from osint_workbench import observations, recovery
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from tests.test_record_purge import apply, change
from tests.test_record_purge import context as context
from tests.test_recovery import _rewrite, policy_arguments
from tests.test_recovery import destination as destination


def snapshot(text="A", **overrides):
    data = {
        "format": "domain-snapshot/1",
        "canary": "fixture-v1",
        "complete": True,
        "member_count": 1,
        "members": {"section": text},
        "removed": [],
    }
    return json.dumps({**data, **overrides}).encode()


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        snapshot().replace(b'"section":', b'"section":"other","section":'),
        snapshot(member_count=True),
        snapshot(complete="false"),
        snapshot(removed=["section", "section"]),
        snapshot(members={"key": " "}),
        snapshot(members={"key": "\ud800"}),
        snapshot(unexpected="redaction-sentinel"),
        b"[" * 3000,
        b" " * observations.MAX_BYTES + snapshot(),
    ],
)
def test_refuse_ambiguous_snapshot_before_evidence_or_sql(raw):
    with pytest.raises(WorkbenchError, match="^INVALID_DOMAIN_SNAPSHOT$"):
        record({}, raw)


def record(c, raw, previous=None, *, operation=None, target="file"):
    return observations.record(
        c.get("writer"),
        c.get("store"),
        raw,
        source_id="fixture",
        target_id=target,
        operation_id=operation or str(uuid.uuid4()),
        after=previous["operation_id"] if previous else "first",
        canary="fixture-v1",
    )


def accept(c, receipt, *, identity="reviewer", target="file", canary="fixture-v1", confirm=False):
    return observations.accept(
        Database(c["roles"][identity]),
        EvidenceStore(c["store"].root, read_only=True),
        receipt["operation_id"],
        receipt["receipt_sha256"],
        source_id="fixture",
        target_id=target,
        canary=canary,
        confirm_removals=confirm,
    )


def history(c, **kwargs):
    return observations.history(Database(c["roles"]["reviewer"]), "fixture", "file", **kwargs)


@pytest.mark.integration
def test_repeated_transitions_reuse_content_without_collapsing_occurrences(context):
    previous = None
    visits = []
    for value in ("A", "B", "A", "B", "B"):
        visit = record(context, snapshot(value), previous)
        assert visit["previous_accepted"] == (previous and previous["operation_id"])
        assert accept(context, visit)["accepted"]
        assert history(context)["current"] == visit["operation_id"]
        visits.append(visit)
        previous = visit
    first = visits[0]
    assert first["evidence_sha256"] == digest(snapshot())
    assert first["document_id"] == visits[2]["document_id"]
    assert len({v["state_sha256"] for v in visits}) == 2
    assert len({v["receipt_sha256"] for v in visits}) == 5
    before = history(context)
    assert [r["transition"] for r in reversed(before["observations"])] == [
        "initial",
        "changed",
        "changed",
        "changed",
        "unchanged",
    ]
    assert record(context, snapshot(), operation=first["operation_id"])["replayed"]
    assert accept(context, first)["replayed"]
    with pytest.raises(WorkbenchError, match="OBSERVATION_CONFLICT"):
        record(context, snapshot("changed"), operation=first["operation_id"])
    with pytest.raises(WorkbenchError, match="STALE_OBSERVATION"):
        record(context, snapshot(), first)
    assert history(context) == before
    page = history(context, limit=2)
    assert page["observations"] == before["observations"][:2]
    assert (
        history(context, before=page["next_before"])["observations"] == before["observations"][2:]
    )
    with context["admin"].connect() as conn:
        counts = conn.execute("""SELECT (SELECT count(*) FROM ow.documents) AS docs,
            (SELECT count(*) FROM ow.jobs) AS jobs, count(*) AS decisions
            FROM ow.domain_acceptances WHERE database_principal='ow_test_reviewer'""").fetchone()
        assert counts == {"docs": 2, "jobs": 2, "decisions": 5}


@pytest.mark.integration
def test_failed_checks_preserve_current_and_require_exact_removal_decision(context):
    first = record(context, snapshot())
    accept(context, first)
    prior = first
    for raw, reason in [
        (snapshot(complete=False), "incomplete"),
        (snapshot(member_count=2), "incomplete"),
        (snapshot(canary="other"), "canary_failed"),
        (snapshot(members={}, member_count=0), "removal_mismatch"),
        (snapshot(removed=["extra"]), "removal_mismatch"),
    ]:
        prior = record(context, raw, prior)
        assert prior["outcome"] == reason
        with pytest.raises(WorkbenchError, match="OBSERVATION_NOT_ELIGIBLE"):
            accept(context, prior)
        assert history(context)["current"] == first["operation_id"]
    final = record(context, snapshot(members={}, member_count=0, removed=["section"]), prior)
    assert final["removed_count"] == 1
    page = history(context, limit=1)
    assert page["current_document_id"] == first["document_id"]
    assert page["current_generation"] == 1 and page["observations"][0]["transition"] is None
    with pytest.raises(WorkbenchError, match="OBSERVATION_REMOVAL_DECISION_REQUIRED"):
        accept(context, final)
    with pytest.raises(WorkbenchError, match="OBSERVATION_RECEIPT_MISMATCH"):
        accept(context, {**final, "receipt_sha256": first["receipt_sha256"]}, confirm=True)
    with pytest.raises(WorkbenchError, match="OBSERVATION_RECEIPT_MISMATCH"):
        accept(context, final, canary="substitution", confirm=True)
    assert history(context)["current"] == first["operation_id"]
    accept(context, final, confirm=True)
    assert history(context)["current"] == final["operation_id"]


@pytest.mark.integration
def test_racing_records_and_reviewers_serialize_on_target(context):
    first = record(context, snapshot())
    barrier = threading.Barrier(2)

    def race_record(label):
        barrier.wait(timeout=10)
        try:
            return record(context, snapshot(label), first)
        except WorkbenchError as error:
            assert error.code == "STALE_OBSERVATION"
            return None

    def race_accept(winner):
        barrier.wait(timeout=10)
        return accept(context, winner)["replayed"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        [winner] = filter(None, pool.map(race_record, ("B", "C")))
        assert sorted(pool.map(race_accept, (winner, winner))) == [False, True]
    with pytest.raises(WorkbenchError, match="STALE_OBSERVATION"):
        accept(context, first)
    assert history(context)["current"] == winner["operation_id"]
    assert len(history(context)["observations"]) == 2


@pytest.mark.integration
def test_database_denies_stale_direct_insert_and_changes_to_history(context):
    first = record(context, snapshot())
    second = record(context, snapshot("B"), first)
    insert = """INSERT INTO ow.domain_acceptances(operation_id,receipt_sha256,confirm_removals)
                VALUES (%s,%s,false)"""
    with pytest.raises(psycopg.errors.InsufficientPrivilege), context["writer"].connect() as conn:
        conn.execute(insert, (second["operation_id"], second["receipt_sha256"]))
    reviewer = Database(context["roles"]["reviewer"])
    with pytest.raises(psycopg.errors.CheckViolation), reviewer.connect() as conn:
        conn.execute(insert, (first["operation_id"], first["receipt_sha256"]))
    with pytest.raises(WorkbenchError, match="UNSAFE_REVIEWER_IDENTITY"):
        accept(context, second, identity="writer")
    assert history(context)["current"] is None
    accept(context, second)
    for db, query in [
        (reviewer, "DELETE FROM ow.domain_acceptances"),
        (reviewer, "UPDATE ow.domain_observations SET generation=10"),
        (context["writer"], "UPDATE ow.domain_observations SET generation=10"),
        (context["reader"], "SELECT * FROM ow.domain_history"),
    ]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.connect() as conn:
            conn.execute(query)


@pytest.mark.integration
def test_failed_acceptance_preserves_prior_generation_and_verified_evidence(context):
    first = record(context, snapshot())
    accept(context, first)
    second = record(context, snapshot("B"), first)
    # Force a write failure after validation, including the independent DB trigger.
    with context["admin"].connect() as conn:
        conn.execute(
            "ALTER TABLE ow.domain_acceptances ADD CONSTRAINT refuse CHECK (false) NOT VALID"
        )
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            accept(context, second)
        assert history(context)["current"] == first["operation_id"]
    finally:
        with context["admin"].connect() as conn:
            conn.execute("ALTER TABLE ow.domain_acceptances DROP CONSTRAINT refuse")
    with context["admin"].connect() as conn:
        sha = conn.execute(
            "SELECT raw_sha256 FROM ow.domain_history WHERE operation_id=%s",
            (second["operation_id"],),
        ).fetchone()["raw_sha256"]
    path = context["store"].root / sha[:2] / sha
    path.write_bytes(b"corrupt")
    with pytest.raises(WorkbenchError, match="EVIDENCE_INTEGRITY_MISMATCH"):
        accept(context, second)
    assert history(context)["current"] == first["operation_id"]


@pytest.mark.integration
def test_retirement_and_purge_cover_all_occurrences_of_only_one_target(context):
    first = record(context, snapshot())
    accept(context, first)
    record(context, snapshot("B"), first)
    other = record(context, snapshot(), target="neighbour")
    with pytest.raises(WorkbenchError, match="OBSERVATION_NOT_FOUND"):
        accept(context, other)
    accept(context, other, target="neighbour")
    change(context, first["document_id"], "retire")
    assert history(context)["observations"] == [] and history(context)["current"] is None
    with pytest.raises(WorkbenchError, match="OBSERVATION_NOT_FOUND"):
        accept(context, first)
    with pytest.raises(WorkbenchError, match="DOCUMENT_RETIRED_OR_EXPIRED"):
        record(context, snapshot(), operation=first["operation_id"])
    counts = apply(context, first["document_id"])["counts"]
    assert (counts["domain_observations"], counts["domain_acceptances"]) == (2, 1)
    result = observations.history(Database(context["roles"]["reviewer"]), "fixture", "neighbour")
    assert result["current"] == other["operation_id"]
    assert accept(context, other, target="neighbour")["replayed"]


@pytest.mark.integration
def test_private_checkpoint_preserves_observed_and_accepted_heads(context, destination):
    first = record(context, snapshot())
    accept(context, first)
    second = record(context, snapshot("B"), first)
    accept(context, second)
    record(context, snapshot(complete=False), second)
    path = context["tmp"] / "history.owcp"
    receipt = recovery.checkpoint(context["admin"], context["store"], path)
    policy = policy_arguments(context["roles"], path)
    admin = Database(destination["admin"])
    root = context["tmp"] / "recovered"
    original = path.read_bytes()

    # Removing a decision breaks the next occurrence's accepted predecessor.
    def drop_decisions(payload):
        payload["tables"]["domain_acceptances"].clear()

    rewritten = _rewrite(path, drop_decisions)
    with pytest.raises(WorkbenchError, match="RECOVERY_PROVENANCE_MISMATCH"):
        recovery.restore(admin, path, rewritten, root, **policy)
    assert not root.exists()
    path.write_bytes(original)
    recovery.restore(admin, path, receipt["sha256"], root, **policy)
    assert history({"roles": destination}) == history(context)
    assert accept({"roles": destination, "store": EvidenceStore(root)}, first)["replayed"]


@pytest.mark.integration
def test_cli_observation_receipt_and_private_history(context):
    path = context["tmp"] / "snapshot.json"
    path.write_bytes(snapshot("Private fixture text"))
    operation = str(uuid.uuid4())

    def run(role, *args):
        env = {
            "PATH": os.environ["PATH"],
            "OW_EVIDENCE_ROOT": str(context["store"].root),
            f"OW_{role.upper()}_DSN": context["roles"][role],
        }
        result = subprocess.run(
            [sys.executable, "-m", "osint_workbench.cli", "observation", *args],
            env=env,
            capture_output=True,
            timeout=30,
            check=True,
        )
        assert not result.stderr and b"Private fixture text" not in result.stdout
        return json.loads(result.stdout)

    stream = ["--source-id", "fixture", "--target-id", "file"]
    common = ["--canary", "fixture-v1", "--operation-id", operation]
    receipt = run("writer", "record", *stream, *common, "--after", "first", "--file", str(path))
    assert run("reviewer", "history", *stream)["current"] is None
    decision = run(
        "reviewer", "accept", *stream, *common, "--receipt-sha256", receipt["receipt_sha256"]
    )
    assert decision["accepted"] and not decision["replayed"]
    summary = run("reviewer", "history", *stream)
    assert summary["current"] == operation and "database_principal" not in str(summary)


@pytest.mark.integration
def test_sql_writer_cannot_fork_the_observation_chain(context):
    first = record(context, snapshot())
    accept(context, first)
    second = record(context, snapshot("B"), first)
    # A stale producer submits generation three naming the first visit again.
    with pytest.raises(psycopg.errors.CheckViolation), context["writer"].connect() as conn:
        conn.execute(
            """INSERT INTO ow.domain_observations
            (operation_id,source_id,external_key,generation,previous_operation,previous_accepted,
             document_id,state_sha256,canary_sha256,outcome,removed_count,receipt_sha256)
            SELECT gen_random_uuid(),source_id,external_key,3,previous_operation,previous_accepted,
             document_id,state_sha256,canary_sha256,outcome,removed_count,receipt_sha256
            FROM ow.domain_history WHERE operation_id=%s""",
            (second["operation_id"],),
        )
    assert history(context)["latest"] == second["operation_id"]
