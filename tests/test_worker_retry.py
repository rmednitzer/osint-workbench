"""Native fenced job retry after temporary lifecycle/store admission failure."""

import pytest

from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.worker import run_once
from tests.test_recovery import _input

pytestmark = pytest.mark.integration


def test_worker_real_lifecycle_lock_contention_retries_then_completes(
    databases, tmp_path, monkeypatch
):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    document = writer.ingest(_input(), b"synthetic raw", store)
    original = writer.document

    def contended(identifier):
        # The claim has committed before this actual exclusive barrier. The
        # worker's new shared admission must hit its configured lock timeout.
        with Database(roles["admin"]).connect(lifecycle_exclusive=True):
            return original(identifier)

    with monkeypatch.context() as patch:
        patch.setattr(writer, "document", contended)
        result = run_once(writer, store)
    assert result["error"] == "LIFECYCLE_BUSY"
    with writer.connect() as conn:
        job = conn.execute("SELECT * FROM ow.jobs WHERE kind='document.accepted'").fetchone()
        assert job["status"] == "ready" and job["attempt"] == 1
        assert job["fence"] is None and job["lease_until"] is None
        assert conn.execute(
            "SELECT event,code FROM ow.job_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone() == {"event": "retry", "code": "LIFECYCLE_BUSY"}
        assert not conn.execute("SELECT 1 FROM ow.chunks").fetchone()
        conn.execute("UPDATE ow.jobs SET available_at=clock_timestamp()-interval '1 s'")
    assert run_once(writer, store)["status"] == "succeeded"
    with writer.connect() as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM ow.chunks WHERE document_id=%s", (document,)
            ).fetchone()["n"]
            > 0
        )
        assert (
            conn.execute("SELECT attempt FROM ow.jobs WHERE kind='document.accepted'").fetchone()[
                "attempt"
            ]
            == 2
        )


@pytest.mark.parametrize("attempts,expected", [(2, "ready"), (1, "failed")])
def test_worker_store_busy_uses_existing_retry_budget(
    databases, tmp_path, monkeypatch, attempts, expected
):
    writer, _, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(_input(), b"synthetic raw", store)
    with writer.connect() as conn:
        conn.execute("UPDATE ow.jobs SET max_attempts=%s", (attempts,))

    def busy(identifier):
        raise WorkbenchError("EVIDENCE_STORE_BUSY")

    monkeypatch.setattr(writer, "document", busy)
    result = run_once(writer, store)
    assert result["error"] == "EVIDENCE_STORE_BUSY"
    with writer.connect() as conn:
        assert conn.execute("SELECT status,last_error FROM ow.jobs").fetchone() == {
            "status": expected,
            "last_error": "EVIDENCE_STORE_BUSY",
        }
        assert not conn.execute("SELECT 1 FROM ow.chunks").fetchone()


def test_chunk_tick_checks_due_pairs_before_spending_attempts(databases, tmp_path):
    from tests.test_operational_recovery import cli

    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    root = tmp_path / "mounted"
    options = dict(role="OW_CHUNK_DSN", dsn=roles["chunk"], root=root)
    assert cli(["work-once"], **options) == {"status": "idle"}
    for key in ("first", "second"):
        writer.ingest(_input(key, key), key.encode() + b" raw", store)

    def blocked():
        cli(["work"], **options, error="EVIDENCE_UNAVAILABLE")
        with writer.connect() as conn:
            assert (
                conn.execute("SELECT status,attempt FROM ow.jobs").fetchall()
                == [{"status": "ready", "attempt": 0}] * 2
            )
            assert not conn.execute("SELECT 1 FROM ow.job_events WHERE event='claimed'").fetchone()

    blocked()  # No mount.
    unreadable = tmp_path / "unreadable"
    unreadable.mkdir(mode=0o300)
    options["root"] = unreadable
    blocked()
    options["root"] = root
    partial = EvidenceStore(root)
    blocked()  # Empty mount.
    partial.put(b"unrelated")
    blocked()  # Old store.
    partial.put(b"first")
    partial.put(b"second raw")
    blocked()  # Both kinds of object, but no complete pair.
    partial.put(b"second")
    result = cli(["work-once"], **options)
    assert result["error"] == "EVIDENCE_UNAVAILABLE"
    assert cli(["work"], **options)["succeeded"] == 1


def test_exhausted_leases_cannot_hide_the_next_claim_from_readiness(databases, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(_input(), b"synthetic raw", store)
    worker = Database(roles["chunk"])
    with writer.connect() as conn:
        conn.execute("""INSERT INTO ow.jobs
            (job_id,kind,dedup_key,payload,status,attempt,max_attempts,available_at,fence,lease_until)
            SELECT gen_random_uuid(),'document.accepted','expired-'||n,'{}'::jsonb,
              'running',5,5,clock_timestamp()-interval '1 day',gen_random_uuid(),
              clock_timestamp()-interval '1 hour' FROM generate_series(1,8) n""")

    with pytest.raises(WorkbenchError, match="^EVIDENCE_UNAVAILABLE$"):
        run_once(worker, EvidenceStore(tmp_path / "missing", read_only=True))
    with writer.connect() as conn:
        assert conn.execute(
            "SELECT status,attempt FROM ow.jobs WHERE payload <> '{}'::jsonb"
        ).fetchone() == {"status": "ready", "attempt": 0}
    assert run_once(worker, EvidenceStore(store.root, read_only=True))["status"] == "succeeded"
