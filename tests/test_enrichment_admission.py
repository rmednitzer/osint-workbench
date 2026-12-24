"""A fault that would stop every enrichment job is found before one is claimed.

Faults come from real files, sockets, HTTP servers, processes and PostgreSQL, and
the worker uses its least-privilege login. Model output is synthetic.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest

from osint_workbench import evidence, local_generation
from osint_workbench import intelligence as intel
from osint_workbench.contracts import DocumentInput
from osint_workbench.database import Database
from osint_workbench.evidence import EvidenceStore
from osint_workbench.inference_state import admission
from osint_workbench.jobs import Jobs
from osint_workbench.local_api import LocalApiGenerator
from osint_workbench.local_generation import LocalGenerator
from osint_workbench.text import digest
from tests.test_generation import fixture_server
from tests.test_intelligence import FixtureGenerator, setup
from tests.test_local_api import api_peer, completion
from tests.test_local_api import manifest as api_manifest

pytestmark = pytest.mark.integration

ABSTAIN = '{"claims":[]}'
EMPTY = completion(
    choices=[{"finish_reason": "stop", "message": {"role": "assistant", "content": ABSTAIN}}]
)
MODELS = b'{"data":[{"id":"synthetic"}]}'
EVIDENCE = "c" * 64
# The server check and the request share one limit. A busy test machine must not
# reach it, so only tests about time select a short one.
PATIENT = 60
CONTEXT = 4096  # Tokens of the native fixture server.


class Queue:
    """Enrichment jobs of one generator and the login that works on them."""

    def __init__(self, databases, tmp_path):
        self.writer, _, self.roles, self.objects, self.document = setup(databases, tmp_path)
        self.store = EvidenceStore(self.objects.root, read_only=True)
        self.db = Database(self.roles["local_enricher"])

    def fill(self, generator, *operations, data_class="public"):
        self.sql(
            "INSERT INTO ow.worker_kinds VALUES ('ow_test_local_enricher',%s,'local') "
            "ON CONFLICT (database_principal) DO UPDATE SET kind=excluded.kind",
            intel._kind(generator),
        )
        self.db.validate_worker("ow_local_enricher")
        return [
            intel.enqueue(self.writer, generator, self.document, operation, data_class)
            for operation in operations
        ]

    def ingest(self, text, original=None):
        """Store another document and return its ID and the path of its original."""
        original = original or text.encode()
        document = self.writer.ingest(
            DocumentInput(source_id="fixture", external_id=text, title="Synthetic", text=text),
            original,
            self.objects,
        )
        sha = digest(original)
        return document, Path(self.objects.root) / sha[:2] / sha

    def sql(self, statement, *values):
        with psycopg.connect(self.roles["admin"]) as conn:
            cursor = conn.execute(statement, values)
            return cursor.fetchall() if cursor.description else None

    def rows(self):
        return self.sql(
            "SELECT status,attempt,last_error FROM ow.jobs "
            "WHERE kind LIKE 'document.enrich/%%' ORDER BY created_at"
        )

    def state(self):
        """Every column and event that a claim, retry or failure would change."""
        return self.sql(
            "SELECT to_jsonb(j),(SELECT count(*) FROM ow.job_events e WHERE e.job_id=j.job_id) "
            "FROM ow.jobs j ORDER BY created_at"
        )

    def make_due(self):
        self.sql("UPDATE ow.jobs SET available_at=clock_timestamp() WHERE status='ready'")

    def expire_lease(self):
        # The table owner stands in for the elapsed lease; a worker login cannot do this.
        self.sql(
            "UPDATE ow.jobs SET lease_until=clock_timestamp()-interval '1 s' WHERE status='running'"
        )


@pytest.fixture
def queue(databases, tmp_path):
    return Queue(databases, tmp_path)


@pytest.fixture
def lock(tmp_path, monkeypatch):
    # A directory of its own, because one fault makes it unsafe.
    directory = tmp_path / "admission"
    directory.mkdir(mode=0o700)
    path = directory / "inference.lock"
    monkeypatch.setenv("OW_INFERENCE_LOCK", str(path))
    return path


class InterruptedStore(EvidenceStore):
    """Let something happen after the claim and before the request is reserved."""

    def __init__(self, root, action):
        super().__init__(root, read_only=True)
        self.action, self.checked = action, False

    def require_any(self, digests):
        super().require_any(digests)
        self.checked = True  # The next read follows the claim.

    def get(self, sha):
        if self.checked and self.action is not None:
            action, self.action = self.action, None
            action()
        return super().get(sha)


def manifest(*endpoint, timeout_seconds=PATIENT, **changes):
    return api_manifest(*endpoint, timeout_seconds=timeout_seconds, **changes)


@contextlib.contextmanager
def native_server(tmp_path, monkeypatch, *, timeout_seconds=PATIENT, **changes):
    with fixture_server(tmp_path, monkeypatch) as (generator, state, sock, root):
        changes["timeout_seconds"] = timeout_seconds
        selected = generator.manifest.model_copy(update=changes)
        yield LocalGenerator(selected), state, sock, root


def posts(calls):
    return sum(call["method"] == "POST" for call in calls)


@pytest.mark.parametrize(
    "fault,code",
    [
        ("receipt", "INFERENCE_OUTCOME_UNKNOWN"),
        ("busy", "INFERENCE_BUSY"),
        ("lock-path", "INFERENCE_LOCK_UNSAFE"),
        ("unreachable", "LOCAL_API_UNAVAILABLE"),
        ("model-list", "LOCAL_API_HTTP_FAILURE"),
        ("alias", "LOCAL_API_MODEL_UNAVAILABLE"),
        ("credential", "CREDENTIAL_UNAVAILABLE"),
        ("trust", "LOCAL_API_TRUST_INVALID"),
        ("input-limit", "LOCAL_API_INPUT_LIMIT"),
        ("unmounted-store", "EVIDENCE_UNAVAILABLE"),
        ("stale-store", "EVIDENCE_UNAVAILABLE"),
        ("busy-store", "EVIDENCE_STORE_BUSY"),
    ],
)
def test_local_api_fault_ends_the_tick_without_a_claim(
    queue, lock, tmp_path, monkeypatch, fault, code
):
    options = {
        "model-list": {"get_status": 503},
        "alias": {"models": {"data": [{"id": "other"}]}},
    }.get(fault, {})
    changes, store = {}, queue.store
    with contextlib.ExitStack() as held, api_peer(result=EMPTY, **options) as (url, calls):
        if fault == "unreachable":
            # Bound without listening: the port refuses and cannot be reused.
            unused = held.enter_context(socket.socket())
            unused.bind(("127.0.0.1", 0))
            url = "http:" + f"//127.0.0.1:{unused.getsockname()[1]}/v1/chat/completions"
        elif fault == "credential":
            changes = {"credential": {"kind": "file", "path": str(tmp_path / "absent")}}
        elif fault == "trust":
            url = url.replace("http:", "https:")
            changes = {"ca_path": str(tmp_path / "absent.pem"), "ca_sha256": "a" * 64}
        elif fault == "input-limit":
            # Room for some text, but not for the instruction of every job.
            changes = {"max_input_bytes": 64}
        elif fault == "busy-store":
            monkeypatch.setattr(evidence, "ADMISSION_SECONDS", 0.05)
            held.enter_context(queue.objects.admission(exclusive=True))
        elif fault.endswith("-store"):
            # An unmounted volume leaves its empty mount point. An old one is readable,
            # but it lacks the documents of the queue.
            root = tmp_path / fault
            root.mkdir(mode=0o700)
            if fault == "stale-store":
                EvidenceStore(root).put(b"Synthetic text of an earlier document")
            store = EvidenceStore(root, read_only=True)
        elif fault == "receipt":
            with admission() as state:
                state.create_api_marker("f" * 64, str(uuid.uuid4()), "d" * 64)
        elif fault == "busy":
            held.enter_context(admission())
        elif fault == "lock-path":
            lock.parent.chmod(0o777)
        generator = LocalApiGenerator(manifest(url, **changes))
        queue.fill(generator, "one", "two")
        before = queue.state()
        tick = intel.enrich_batch(queue.db, store, generator)
        assert tick["blocked"] == code
        assert tick["attempted"] == tick["failed"] == 0 and not tick["idle_observed"]
        assert queue.state() == before
        # At most the model list was requested, and only once: the fault ends the tick.
        assert posts(calls) == 0 and len(calls) <= 1


@pytest.mark.parametrize(
    "fault,code",
    [
        ("receipt", "INFERENCE_OUTCOME_UNKNOWN"),
        ("socket", "INFERENCE_UNAVAILABLE"),
        ("http", "INFERENCE_HTTP_FAILURE"),
        ("model", "MODEL_INTEGRITY_MISMATCH"),
        ("tokenizer", "INFERENCE_CAPABILITY_MISMATCH"),
        ("context", "GENERATION_CONTEXT_EXCEEDED"),
        ("hash-time", "FETCH_DEADLINE"),
    ],
)
def test_native_fault_leaves_every_job_unclaimed(queue, tmp_path, monkeypatch, fault, code):
    changes = {
        # A short text fits next to this reservation, the instruction of every job does not.
        "context": {"max_output_tokens": CONTEXT - len(intel._prompt("", "")) + 1},
        "hash-time": {"timeout_seconds": 1},
    }.get(fault, {})
    with native_server(tmp_path, monkeypatch, **changes) as (generator, state, sock, root):
        model = root / "fixture.gguf"
        if fault == "receipt":
            with admission() as held:
                held.create_marker("f" * 64, {"pid": os.getpid(), "start": "1"})
        elif fault == "socket":
            sock.unlink()
        elif fault == "http":
            state["refused"].add("/props")
        elif fault == "model":
            model.write_bytes(b"replaced")
        elif fault == "tokenizer":
            # An end marker after the text instead of a start marker before it.
            state["tokens"] = lambda body: [3, 4, 2] if body["add_special"] else [3, 4]
        elif fault == "context":
            state["tokens"] = lambda body: [5] * len(body["content"])
        elif fault == "hash-time":
            original = local_generation.file_digest

            def slow(path, *args, **kwargs):
                if path == str(model):
                    time.sleep(1.1)
                return original(path, *args, **kwargs)

            monkeypatch.setattr(local_generation, "file_digest", slow)
        queue.fill(generator, "one", "two", data_class=None)
        before = queue.state()
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "blocked", "error": code}
        assert queue.state() == before
        assert "/completion" not in [path for path, _ in state["calls"]]


def test_outage_during_a_tick_costs_no_queued_job(queue, lock):
    down = threading.Event()
    stop_after_first = iter([True, False, False])

    def forward(method, path, body):
        if method == "GET":
            return 503 if down.is_set() else 200, MODELS
        if next(stop_after_first):
            down.set()
        return 200, json.dumps(EMPTY).encode()

    with api_peer(forward=forward) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "one", "two", "three")
        tick = intel.enrich_batch(queue.db, queue.store, generator)
        assert (tick["attempted"], tick["abstained"], tick["failed"]) == (1, 1, 0)
        assert tick["blocked"] == "LOCAL_API_HTTP_FAILURE" and not tick["stopped_on_failure"]
        assert queue.rows() == [("succeeded", 1, None), ("ready", 0, None), ("ready", 0, None)]
        down.clear()
        tick = intel.enrich_batch(queue.db, queue.store, generator)
        assert tick["abstained"] == 2 and tick["idle_observed"] and tick["blocked"] is None
        assert queue.rows() == [("succeeded", 1, None)] * 3
        assert posts(calls) == 3


def test_refusal_of_the_job_itself_is_terminal(queue, lock):
    with api_peer(result=EMPTY) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "denied", data_class="internal")
        intel.enqueue(queue.writer, generator, queue.document, "allowed", "public")
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": "LOCAL_API_DATA_CLASS_DENIED"}
        assert posts(calls) == 0
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [
            ("failed", 1, "LOCAL_API_DATA_CLASS_DENIED"),
            ("succeeded", 1, None),
        ]


def test_document_over_the_native_context_is_terminal(queue, tmp_path, monkeypatch):
    # One token per character: the smallest prompt fits, that of the document does not.
    reserved = CONTEXT - len(intel._prompt("", "")) - 10
    with native_server(tmp_path, monkeypatch, max_output_tokens=reserved) as server:
        generator, state, _, _ = server
        state["tokens"] = lambda body: [5] * len(body["content"])
        queue.fill(generator, "one", data_class=None)
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": "GENERATION_CONTEXT_EXCEEDED"}
        assert queue.rows() == [("failed", 1, "GENERATION_CONTEXT_EXCEEDED")]


@pytest.mark.parametrize(
    "damage,code",
    [("lost", "EVIDENCE_UNAVAILABLE"), ("altered", "EVIDENCE_INTEGRITY_MISMATCH")],
)
def test_damaged_evidence_fails_its_job_once_the_store_serves_another(queue, lock, damage, code):
    with api_peer(result=EMPTY) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        damaged, path = queue.ingest("Synthetic text whose evidence is damaged.")
        path.unlink()
        if damage == "altered":
            path.write_bytes(b"Other text")
        queue.fill(generator)
        intel.enqueue(queue.writer, generator, damaged, "damaged", "public")
        # Nothing shows yet whether the store or this document is at fault.
        blocked = {"status": "blocked", "error": code}
        assert intel.enrich_once(queue.db, queue.store, generator) == blocked
        assert queue.rows() == [("ready", 0, None)]
        intel.enqueue(queue.writer, generator, queue.document, "intact", "public")
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": code}
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [("failed", 1, code), ("succeeded", 1, None)]
        assert posts(calls) == 1


def test_damaged_original_fails_its_job_because_the_store_serves_its_text(queue, lock):
    with api_peer(result=EMPTY) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        document, original = queue.ingest("Synthetic text.", b"<p>Synthetic text.</p>")
        original.unlink()
        queue.fill(generator)
        intel.enqueue(queue.writer, generator, document, "damaged", "public")
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": "EVIDENCE_UNAVAILABLE"}
        assert queue.rows() == [("failed", 1, "EVIDENCE_UNAVAILABLE")] and posts(calls) == 0


@pytest.mark.parametrize(
    "fault,code", [("hidden", "DOCUMENT_NOT_FOUND"), ("payload", "INVALID_MODEL_RESULT")]
)
def test_job_without_a_visible_document_neither_blocks_nor_vouches_for_the_store(
    queue, lock, tmp_path, fault, code
):
    with api_peer(result=EMPTY) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "intact")
        if fault == "hidden":
            hidden, _ = queue.ingest("Synthetic text past its retention.")
            intel.enqueue(queue.writer, generator, hidden, "hidden", "public")
            queue.sql(
                "UPDATE ow.lifecycle_items i SET retain_until=statement_timestamp() "
                "FROM ow.documents d WHERE d.document_id=%s AND d.external_key=i.external_key",
                hidden,
            )
        else:
            queue.writer.enqueue(intel._kind(generator), "malformed", {})
        empty = EvidenceStore(tmp_path / "unmounted", read_only=True)
        blocked = {"status": "blocked", "error": "EVIDENCE_UNAVAILABLE"}
        assert intel.enrich_once(queue.db, empty, generator) == blocked
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        # Its claim refuses it before anybody needs evidence for it.
        outcome = intel.enrich_once(queue.db, empty, generator)
        assert outcome == {"status": "failed", "error": code}
        assert queue.rows() == [("succeeded", 1, None), ("failed", 1, code)]
        assert posts(calls) == 1


@pytest.mark.parametrize(
    "fault,code",
    [
        ("read-time", "FETCH_DEADLINE"),
        ("lock-path", "INFERENCE_LOCK_UNSAFE"),
        ("store", "EVIDENCE_STORE_BUSY"),
        ("lost-store", "EVIDENCE_UNAVAILABLE"),
        ("maintenance", "LIFECYCLE_BUSY"),
    ],
)
def test_fault_between_claim_and_reservation_keeps_the_job(queue, lock, monkeypatch, fault, code):
    store, document, patience = queue.store, queue.db.document, intel.READ_SECONDS
    root, moved = store.root, store.root.with_name("moved")
    with api_peer(result=EMPTY) as (url, calls), contextlib.ExitStack() as held:
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "one")
        if fault == "read-time":
            monkeypatch.setattr(intel, "READ_SECONDS", 0.1)
            store = InterruptedStore(store.root, lambda: time.sleep(0.2))
        elif fault == "lock-path":
            store = InterruptedStore(store.root, lambda: lock.parent.chmod(0o777))
        elif fault == "store":
            monkeypatch.setattr(evidence, "ADMISSION_SECONDS", 0.05)
            store = InterruptedStore(
                store.root, lambda: held.enter_context(queue.objects.admission(exclusive=True))
            )
        elif fault == "lost-store":
            store = InterruptedStore(root, lambda: root.rename(moved))
            held.callback(lambda: moved.rename(root))
        else:

            def contended(identifier):
                with Database(queue.roles["admin"]).connect(lifecycle_exclusive=True):
                    return document(identifier)

            monkeypatch.setattr(queue.db, "document", contended)
        outcome = intel.enrich_once(queue.db, store, generator)
        assert outcome == {"status": "failed", "error": code}
        assert queue.rows() == [("ready", 1, code)]
        held.close()
        monkeypatch.setattr(queue.db, "document", document)
        monkeypatch.setattr(intel, "READ_SECONDS", patience)
        lock.parent.chmod(0o700)
        assert posts(calls) == 0 and not Path(str(lock) + ".unknown").exists()
        queue.make_due()
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [("succeeded", 2, None)] and posts(calls) == 1


def test_server_that_stops_after_the_check_leaves_no_receipt(queue, lock):
    # A receipt for a request that was never sent would stop all later work.
    with contextlib.ExitStack() as server:
        url, calls = server.enter_context(api_peer(result=EMPTY))
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "one", "two")
        store = InterruptedStore(queue.store.root, server.close)
        outcome = intel.enrich_once(queue.db, store, generator)
        assert outcome == {"status": "failed", "error": "LOCAL_API_UNAVAILABLE"}
        assert queue.rows() == [("ready", 1, "LOCAL_API_UNAVAILABLE"), ("ready", 0, None)]
        assert posts(calls) == 0 and not Path(str(lock) + ".unknown").exists()
        before = queue.state()
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "blocked", "error": "LOCAL_API_UNAVAILABLE"}
        assert queue.state() == before


def test_result_that_maintenance_keeps_out_is_requested_again(queue, lock, monkeypatch):
    over, fail = threading.Event(), Jobs.fail

    def maintain():
        # It gets its lock when the worker has the answer and closes its connection.
        with Database(queue.roles["admin"]).connect(lifecycle_exclusive=True):
            over.wait(30)

    def failed(self, *args, **kwargs):
        over.set()
        return fail(self, *args, **kwargs)

    maintenance = threading.Thread(target=maintain, daemon=True)

    def forward(method, path, body):
        if method == "GET":
            return 200, MODELS
        if not over.is_set():
            maintenance.start()
            for _ in range(500):
                if queue.sql(
                    "SELECT 1 FROM pg_locks l JOIN pg_database d ON d.oid=l.database "
                    "WHERE d.datname=current_database() AND l.locktype='advisory' AND NOT granted"
                ):
                    break
                time.sleep(0.01)
        return 200, json.dumps(EMPTY).encode()

    monkeypatch.setattr(Jobs, "fail", failed)
    with api_peer(forward=forward) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "one")
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": "LIFECYCLE_BUSY"}
        assert queue.rows() == [("ready", 1, "LIFECYCLE_BUSY")]
        maintenance.join()
        queue.make_due()
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [("succeeded", 2, None)] and posts(calls) == 2


def test_native_fault_after_the_claim_keeps_the_job(queue, tmp_path, monkeypatch):
    with native_server(tmp_path, monkeypatch) as (generator, state, _, root):
        state["content"] = ABSTAIN
        queue.fill(generator, "one", data_class=None)
        store = InterruptedStore(queue.store.root, lambda: state["refused"].add("/tokenize"))
        outcome = intel.enrich_once(queue.db, store, generator)
        assert outcome == {"status": "failed", "error": "INFERENCE_HTTP_FAILURE"}
        assert queue.rows() == [("ready", 1, "INFERENCE_HTTP_FAILURE")]
        assert not (root / "admission.lock.unknown").exists()
        state["refused"].clear()
        queue.make_due()
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [("succeeded", 2, None)]
        assert [path for path, _ in state["calls"]].count("/completion") == 1


@contextlib.contextmanager
def slow_server(adapter, tmp_path, monkeypatch, *, check, answer):
    """A generator with a limit of 3 s whose server needs these seconds."""
    if adapter == "api":
        replies = {
            "GET": (check, MODELS),
            "POST": (answer, json.dumps(EMPTY).encode()),
        }

        def forward(method, path, body):
            seconds, reply = replies[method]
            time.sleep(seconds)
            return 200, reply

        with api_peer(forward=forward) as (url, _):
            yield LocalApiGenerator(manifest(url, timeout_seconds=3))
        return
    original = local_generation.file_digest

    def slow(path, *args, **kwargs):
        if str(path).endswith(".gguf"):
            time.sleep(check)
        return original(path, *args, **kwargs)

    with native_server(tmp_path, monkeypatch, timeout_seconds=3) as (generator, state, _, _):
        monkeypatch.setattr(local_generation, "file_digest", slow)
        state["content"], state["delay"] = ABSTAIN, answer
        yield generator


@pytest.mark.parametrize("adapter", ["api", "native"])
def test_time_to_read_the_job_does_not_shorten_its_request(
    queue, lock, tmp_path, monkeypatch, adapter
):
    # Reading and answering together take longer than the limit for the server.
    with slow_server(adapter, tmp_path, monkeypatch, check=0, answer=1) as generator:
        queue.fill(generator, "one")
        store = InterruptedStore(queue.store.root, lambda: time.sleep(2.5))
        assert intel.enrich_once(queue.db, store, generator)["status"] == "abstained"
        assert queue.rows() == [("succeeded", 1, None)]


@pytest.mark.parametrize("adapter", ["api", "native"])
def test_server_check_and_request_share_one_limit(queue, lock, tmp_path, monkeypatch, adapter):
    with slow_server(adapter, tmp_path, monkeypatch, check=1.5, answer=2.5) as generator:
        queue.fill(generator, "one")
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "failed", "error": "INFERENCE_OUTCOME_UNKNOWN"}


def test_store_that_disappears_during_the_server_check_costs_no_job(queue, lock):
    root = queue.store.root

    def forward(method, path, body):
        root.rename(root.with_name("moved"))
        return 200, MODELS

    with api_peer(forward=forward) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "one")
        before = queue.state()
        outcome = intel.enrich_once(queue.db, queue.store, generator)
        assert outcome == {"status": "blocked", "error": "EVIDENCE_UNAVAILABLE"}
        assert queue.state() == before and posts(calls) == 0


def test_route_without_a_check_keeps_its_rules(queue, tmp_path, monkeypatch):
    # Like the remote route, this generator has no check before the claim.
    monkeypatch.setattr(intel, "READ_SECONDS", -1)
    generator = FixtureGenerator([])
    queue.fill(generator, "one", "two")
    assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
    unmounted = EvidenceStore(tmp_path / "unmounted", read_only=True)
    outcome = intel.enrich_once(queue.db, unmounted, generator)
    assert outcome == {"status": "failed", "error": "EVIDENCE_UNAVAILABLE"}
    assert queue.rows() == [("succeeded", 1, None), ("failed", 1, "EVIDENCE_UNAVAILABLE")]


# It takes the path over with the same account and program, but nobody checked its model.
REPLACEMENT = """import os, socket, sys
os.umask(0o177)
with socket.socket(socket.AF_UNIX) as server:
    server.bind(sys.argv[1])
    server.listen()
    print("ready", flush=True)
    sys.stdin.read()
"""


def test_native_request_goes_only_to_the_process_that_was_checked(queue, tmp_path, monkeypatch):
    with (
        native_server(tmp_path, monkeypatch) as (generator, _, sock, root),
        contextlib.ExitStack() as held,
    ):
        queue.fill(generator, "one", data_class=None)

        def replace():
            sock.unlink()
            child = held.enter_context(
                subprocess.Popen(
                    [sys.executable, "-c", REPLACEMENT, str(sock)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                )
            )
            assert child.stdout.readline() == b"ready\n"

        store = InterruptedStore(queue.store.root, replace)
        outcome = intel.enrich_once(queue.db, store, generator)
        assert outcome == {"status": "failed", "error": "INFERENCE_PEER_MISMATCH"}
        assert queue.rows() == [("ready", 1, "INFERENCE_PEER_MISMATCH")]
        assert not (root / "admission.lock.unknown").exists()


def test_shared_admission_is_free_while_an_outcome_is_stored(queue, lock, monkeypatch):
    # Search encoders refuse at once while the lock is held, so do not hold it longer.
    stored = []

    def observe(name):
        original = getattr(Jobs, name)

        def checked(self, *args, **kwargs):
            with admission():
                stored.append(name)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Jobs, name, checked)

    observe("fail")
    observe("finish_locked")
    with api_peer(result=EMPTY) as (url, _):
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator, "denied", data_class="internal")
        intel.enqueue(queue.writer, generator, queue.document, "allowed", "public")
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "failed"
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
    assert stored == ["fail", "finish_locked"]


class SlowImport:
    """Stand in for a worker process that loads the schema library for the first time."""

    def find_spec(self, name, path=None, target=None):
        if name == "jsonschema":
            time.sleep(2.1)


@pytest.mark.parametrize("adapter", ["api", "native"])
def test_slow_first_import_costs_neither_an_attempt_nor_the_deadline(
    lock, tmp_path, monkeypatch, adapter
):
    with contextlib.ExitStack() as held:
        if adapter == "api":
            url, _ = held.enter_context(api_peer())
            generator = LocalApiGenerator(manifest(url, timeout_seconds=2))
        else:
            server = native_server(tmp_path, monkeypatch, timeout_seconds=2)
            generator, _, _, _ = held.enter_context(server)
        monkeypatch.delitem(sys.modules, "jsonschema")
        monkeypatch.setattr(sys, "meta_path", [SlowImport(), *sys.meta_path])
        with generator.ready("Synthetic"):
            assert "jsonschema" in sys.modules


def test_empty_queue_needs_neither_lock_nor_server(queue, lock):
    with api_peer() as (url, calls), admission():
        generator = LocalApiGenerator(manifest(url))
        queue.fill(generator)
        assert intel.enrich_once(queue.db, queue.store, generator) == {"status": "idle"}
    assert calls == []


def test_due_agrees_with_claim_and_changes_nothing(queue, lock):
    generator = LocalApiGenerator(manifest())
    jobs, kinds = Jobs(queue.db), [intel._kind(generator)]

    def agrees(*operations):
        """The jobs that are due, in the order in which they are claimed."""
        before = queue.state()
        due = jobs.due(kinds=kinds, limit=8)
        assert [payload["operation_id"] for payload in due] == list(operations)
        assert jobs.due(kinds=kinds) == due[:1]
        assert queue.state() == before
        claimed = jobs.claim(kinds=kinds)
        assert ([claimed["payload"]] if claimed else []) == due[:1]
        return claimed

    queue.fill(generator)
    agrees()
    for operation in ("one", "two"):
        intel.enqueue(queue.writer, generator, queue.document, operation, "public")
    # The later entry waits longer, so neither age nor storage order decides.
    queue.sql(
        "UPDATE ow.jobs SET available_at=available_at-interval '1 h' "
        "WHERE payload->>'operation_id'='two'"
    )
    agrees("two", "one")
    agrees("one")
    agrees()  # Other workers hold live leases.
    queue.expire_lease()
    job = agrees("two", "one")
    jobs.fail(job["job_id"], job["fence"], "FIXTURE_FAILURE")
    agrees("one")  # The retry delay of the other has not passed.
    queue.make_due()
    assert jobs.due(kinds=["document.enrich/" + "0" * 64], limit=8) == []
    agrees("two")


def _worker(queue, tmp_path, action, selected, *flags):
    """Command and environment of the installed worker entry point."""
    config = tmp_path / "manifest.json"
    config.write_text(selected.model_dump_json())
    return [sys.executable, "-m", "osint_workbench.cli", "enrich", action, *flags, str(config)], {
        **os.environ,
        "OW_ENRICHMENT_DSN": queue.roles["local_enricher"],
        "OW_EVIDENCE_ROOT": str(queue.store.root),
    }


def _run(command, environment):
    return subprocess.run(
        command, env=environment, capture_output=True, text=True, timeout=30, check=False
    )


def test_request_of_a_killed_api_worker_is_never_sent_again(queue, lock, tmp_path):
    entered, release = threading.Event(), threading.Event()
    with api_peer(result=EMPTY, entered=entered, release=release) as (url, calls):
        generator = LocalApiGenerator(manifest(url))
        sent, _ = queue.fill(generator, "one", "two")
        flag = "--local-api-manifest"
        work, environment = _worker(queue, tmp_path, "work", generator.manifest, flag)
        once, _ = _worker(queue, tmp_path, "work-once", generator.manifest, flag)
        child = subprocess.Popen(work, env=environment, stdout=subprocess.DEVNULL)
        try:
            assert entered.wait(20)
        finally:
            child.kill()
            child.wait(timeout=5)
            release.set()
        assert queue.rows() == [("running", 1, None), ("ready", 0, None)]
        queue.expire_lease()
        before = queue.state()

        # The receipt stops every claim, including that of the expired lease.
        tick = _run(work, environment)
        value = json.loads(tick.stdout)
        assert tick.returncode == 1 and value["blocked"] == "INFERENCE_OUTCOME_UNKNOWN"
        assert value["attempted"] == value["failed"] == 0
        single = _run(once, environment)
        assert single.returncode == 0
        assert json.loads(single.stdout) == {
            "status": "blocked",
            "error": "INFERENCE_OUTCOME_UNKNOWN",
        }
        assert queue.state() == before and posts(calls) == 1

        # The attestation ends that request, whose outcome stays unknown.
        assert (
            generator.reconcile(operation_id=sent, evidence_sha256=EVIDENCE, confirmed=True)[
                "status"
            ]
            == "resolved"
        )
        tick = _run(work, environment)
        value = json.loads(tick.stdout)
        assert tick.returncode == 1 and value["blocked"] is None
        assert value["attempted"] == value["failed"] == 1 and value["stopped_on_failure"]
        assert queue.rows() == [("failed", 2, "INFERENCE_OUTCOME_UNKNOWN"), ("ready", 0, None)]
        assert posts(calls) == 1 and not Path(str(lock) + ".unknown").exists()

        tick = _run(work, environment)
        assert tick.returncode == 0 and json.loads(tick.stdout)["abstained"] == 1
        assert queue.rows()[1] == ("succeeded", 1, None) and posts(calls) == 2


def test_job_of_a_killed_native_worker_runs_again_after_verified_termination(
    queue, tmp_path, monkeypatch
):
    with native_server(tmp_path, monkeypatch) as (generator, state, _, _):
        state["mode"], state["content"] = "hold", ABSTAIN
        queue.fill(generator, "one", data_class=None)
        command, environment = _worker(
            queue, tmp_path, "work-once", generator.manifest, "--manifest"
        )
        child = subprocess.Popen(command, env=environment, stdout=subprocess.DEVNULL)
        try:
            assert state["entered"].wait(20)
        finally:
            child.kill()
            child.wait(timeout=5)
            state["release"].set()
        state["mode"] = "valid"
        queue.expire_lease()
        before = queue.state()
        blocked = {"status": "blocked", "error": "INFERENCE_OUTCOME_UNKNOWN"}
        assert intel.enrich_once(queue.db, queue.store, generator) == blocked
        assert queue.state() == before

        # The server reports an idle slot, so this computation cannot still run.
        assert generator.reconcile()["status"] == "idle"
        assert intel.enrich_once(queue.db, queue.store, generator)["status"] == "abstained"
        assert queue.rows() == [("succeeded", 2, None)]
        assert [path for path, _ in state["calls"]].count("/completion") == 2
