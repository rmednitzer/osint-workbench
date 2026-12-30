"""Owned HTTP collection and real-clock freshness; no deployed scheduler claim."""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import httpcore
import pytest
from psycopg.conninfo import conninfo_to_dict

from osint_workbench import fetch as acquisition
from osint_workbench.collection import collect
from osint_workbench.contracts import Source
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.health import check
from osint_workbench.service import ReadService

pytestmark = pytest.mark.integration

AUTHORITY = "freshness.fixture.invalid"
ORIGIN = "http://freshness.fixture.invalid"
TITLE = "Temporal fixture"
TEXT = "Temporal evidence stays unchanged."
FUTURE = datetime(2099, 1, 1, tzinfo=UTC)
LIMITS = {"max_source_age_seconds": 300, "max_pending_jobs": 32, "max_failed_jobs": 0}


def _rss(identity, date=""):
    return (
        '<rss version="2.0"><channel><title>Owned fixture</title>'
        f"<link>{ORIGIN}/</link><description>Authored fixture</description>"
        f'<item><guid isPermaLink="false">{identity}</guid><title>{TITLE}</title>'
        f"<description>{TEXT}</description>{date}</item></channel></rss>"
    ).encode()


def _source(identity, path, *, enabled=True, html=False):
    return Source(
        source_id=identity,
        url=f"{ORIGIN}{path}",
        enabled=enabled,
        poll_seconds=60,
        freshness_seconds=60,
        **(
            {
                "adapter": "static-html/1",
                "rights": "all-existing-uses-permitted",
                "request_billing": "unmetered",
            }
            if html
            else {}
        ),
    )


@contextmanager
def _http_script(monkeypatch, responses):
    """Reuse the native HTTP test's TCP-only routing; retain real HTTP framing."""
    pending = deque(responses)
    lock, errors = threading.Lock(), set()
    peer = SimpleNamespace(requests=[])

    class Handler(BaseHTTPRequestHandler):
        timeout = 2

        def do_GET(self):
            with lock:
                if len(peer.requests) >= 32:
                    errors.add("request bound")
                    selected = None
                else:
                    request = (self.path, self.headers.get("If-None-Match"))
                    peer.requests.append(request)
                    selected = pending.popleft() if pending else None
                    if self.headers.get("Host") != AUTHORITY:
                        errors.add("unexpected authority")
                    if selected is None or request != selected[:2]:
                        errors.add("unexpected request")
                        selected = None
            status, body, etag = (500, b"", None) if selected is None else selected[2:]
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            if etag is not None:
                self.send_header("ETag", etag)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name="freshness-owned-http",
        )

        class RoutedBackend(acquisition._PublicBackend):
            def connect_tcp(self, host, port, timeout=None, **kwargs):
                assert host == AUTHORITY, "fixture received another destination"
                stream = httpcore.SyncBackend.connect_tcp(
                    self, "127.0.0.1", server.server_port, timeout=timeout, **kwargs
                )
                return acquisition._Stream(stream, self.deadline)

        thread.start()
        completed = False
        try:
            with monkeypatch.context() as routing:
                routing.setattr(acquisition, "_PublicBackend", RoutedBackend)
                yield peer
                completed = True
        finally:
            server.shutdown()
            thread.join(5)
            assert not thread.is_alive(), "owned HTTP server survived cleanup"
        if completed:
            assert not errors, "owned HTTP script failed"
            assert not pending, "owned HTTP script was not fully observed"


def _expected(source, identity, raw, *, published=None, html=False):
    """Derive immutable IDs from authored inputs, not collector/read output."""
    raw_sha = hashlib.sha256(raw).hexdigest()
    text_sha = hashlib.sha256(TEXT.encode()).hexdigest()
    extractor = "static-html/2" if html else "feedparser-html/4"
    snapshot = hashlib.sha256(
        json.dumps([source.source_id, raw_sha, text_sha, extractor]).encode()
    ).hexdigest()
    document = hashlib.sha256(
        json.dumps(
            [
                source.source_id,
                hashlib.sha256(identity.encode()).hexdigest(),
                snapshot,
                TITLE,
                published.isoformat() if published else None,
            ]
        ).encode()
    ).hexdigest()
    return {
        "document_id": document,
        "snapshot_id": snapshot,
        "raw_sha256": raw_sha,
        "text_sha256": text_sha,
        "extractor": extractor,
    }


def _now(reader):
    with reader.connect() as conn:
        return conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]


def _row(reader, source):
    rows = reader.sources()
    return next(row for row in rows if row["source_id"] == source.source_id)


def _sample(reader, service):
    before = _now(reader)
    value = check(service, **LIMITS, profile_states=True)
    after = _now(reader)
    assert 0 <= (after - before).total_seconds() < 10, "health clock bracket changed"
    return value


def _successful_collect(source, collector, reader, store, expected, *, due_only):
    before = _now(reader)
    result = collect(source, collector, store, due_only=due_only)
    after = _now(reader)
    state = _row(reader, source)
    assert before <= state["last_attempt"] <= state["last_success"] <= after
    assert state["last_error"] is None and state["freshness"] == "fresh"
    assert result["document_ids"] == [expected["document_id"]]
    return result, state


def _assert_document(service, store, expected, raw, published):
    document = service.document(expected["document_id"])
    assert document["snapshot_id"] == expected["snapshot_id"]
    assert document["text"] == TEXT and document["title"] == TITLE
    assert document["published_at"] == published and document["integrity"] == "verified"
    evidence = service.evidence(expected["snapshot_id"])
    for key in ("raw_sha256", "text_sha256", "extractor"):
        assert evidence[key] == expected[key]
    assert evidence["integrity"] == "verified"
    assert store.get(expected["raw_sha256"]) == raw
    assert store.get(expected["text_sha256"]) == TEXT.encode()


def _retained(writer, store):
    cas = {}
    for path in sorted(store.root.rglob("*")):
        assert not path.is_symlink(), "unexpected CAS link"
        if path.is_file():
            assert path.stat().st_nlink == 1, "unexpected CAS hardlink"
            value = path.read_bytes()
            cas[str(path.relative_to(store.root))] = (len(value), hashlib.sha256(value).hexdigest())
        else:
            assert path.is_dir(), "unexpected CAS node"
    with writer.connect() as conn:
        return {
            "cas": cas,
            "documents": conn.execute(
                "SELECT document_id,snapshot_id,title,body,published_at FROM ow.documents "
                "ORDER BY document_id"
            ).fetchall(),
            "heads": conn.execute(
                "SELECT source_id,external_key,document_id FROM ow.document_heads "
                "ORDER BY source_id,external_key"
            ).fetchall(),
            "snapshots": conn.execute(
                "SELECT snapshot_id,raw_sha256,text_sha256,extractor FROM ow.snapshots "
                "ORDER BY snapshot_id"
            ).fetchall(),
            "jobs": conn.execute(
                "SELECT job_id,kind,dedup_key,payload,status FROM ow.jobs ORDER BY job_id"
            ).fetchall(),
        }


def _wait_without_dispatch(reader, last_success):
    """Wait using independent monotonic and DB clocks; never rewrite source time."""
    with reader.connect() as conn:
        conn.execute("SET LOCAL statement_timeout=1000")
        first = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        started = time.monotonic()
        deadline = started + 90
        previous = first
        while time.monotonic() < deadline - 2:
            now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
            elapsed = time.monotonic() - started
            assert now >= previous, "database clock moved backwards"
            assert abs((now - first).total_seconds() - elapsed) < 5, "clock drift exceeded bound"
            previous = now
            if elapsed >= 65 and (now - last_success).total_seconds() >= 65:
                assert (now - last_success).total_seconds() < 300
                return
            time.sleep(min(1, max(0, deadline - 2 - time.monotonic())))
    pytest.fail("stopped test dispatch did not cross source policy within 90 seconds")


def _cli_stale_health(reader_dsn, store):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OW_", "PG"))}
    env.pop("PYTHONPATH", None)
    env.update(OW_READER_DSN=reader_dsn, OW_EVIDENCE_ROOT=str(store.root))
    process = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "osint_workbench.cli",
            "health",
            "--max-source-age-seconds",
            "300",
            "--max-pending-jobs",
            "32",
            "--max-failed-jobs",
            "0",
            "--profile-states",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert process.returncode == 1, "stale health CLI did not refuse readiness"
    diagnostic = process.stdout + process.stderr
    assert len(diagnostic.encode()) <= 16384, "health CLI diagnostic exceeded bound"
    sensitive = (reader_dsn, conninfo_to_dict(reader_dsn)["password"], str(store.root), TEXT)
    assert not any(value in diagnostic for value in sensitive)
    value = json.loads(process.stdout)
    assert value["reasons"] == ["HEALTH_SOURCE_STALE"] and not value["ready"]
    assert value["profiles"]["acquisition"] == "degraded"
    assert value["facts"]["fresh_sources"] == 0


def test_real_clock_unchanged_collection_stopped_dispatch_failure_and_disabled(
    databases, tmp_path, monkeypatch
):
    writer, reader, roles = databases
    collector = Database(roles["collector"])
    store = EvidenceStore(tmp_path / "objects")
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    source = _source("ops12-temporal", "/temporal")
    raw = _rss("urn:ops12:steady")
    expected = _expected(source, "urn:ops12:steady", raw)
    empty = _sample(reader, service)
    assert empty["reasons"] == ["HEALTH_UNCONFIGURED"]
    assert empty["profiles"]["acquisition"] == "unconfigured"
    assert empty["facts"]["fresh_sources"] == empty["facts"]["enabled_sources"] == 0
    with writer.connect() as conn:
        conn.execute(
            "INSERT INTO ow.sources(source_id,enabled,freshness_seconds) VALUES (%s,true,60)",
            (source.source_id,),
        )
    unknown = _row(reader, source)
    assert unknown["freshness"] == "unknown"
    assert unknown["last_attempt"] is unknown["last_success"] is None
    manual = _sample(reader, service)
    assert manual["ready"] and manual["profiles"]["acquisition"] == "manual"
    assert manual["facts"]["fresh_sources"] == manual["facts"]["successful_sources"] == 0
    assert manual["facts"]["uncollected_sources"] == 1
    script = [
        ("/temporal", None, 200, raw, '"ops12-v1"'),
        ("/temporal", '"ops12-v1"', 304, b"", '"ops12-v1"'),
        ("/temporal", None, 200, raw, '"ops12-v1"'),
        ("/temporal", None, 503, b"", None),
    ]
    with _http_script(monkeypatch, script) as peer:
        first, first_state = _successful_collect(
            source, collector, reader, store, expected, due_only=True
        )
        assert first["status"] == "success" and first["documents"] == 1
        baseline = _retained(writer, store)
        assert all(len(baseline[name]) == 1 for name in ("documents", "heads", "snapshots", "jobs"))
        assert set(baseline["cas"]) == {
            ".allocation-lock",
            f"{expected['raw_sha256'][:2]}/{expected['raw_sha256']}",
            f"{expected['text_sha256'][:2]}/{expected['text_sha256']}",
        }
        assert baseline["jobs"][0]["kind"] == "document.accepted"
        assert baseline["jobs"][0]["dedup_key"] == expected["document_id"]
        assert _sample(reader, service)["facts"]["fresh_sources"] == 1
        assert collect(source, collector, store, due_only=True)["status"] == "not_due"
        assert len(peer.requests) == 1 and _row(reader, source) == first_state

        _wait_without_dispatch(reader, first_state["last_success"])
        stopped = _row(reader, source)
        assert stopped["last_attempt"] == first_state["last_attempt"]
        assert stopped["last_success"] == first_state["last_success"]
        assert stopped["freshness"] == "stale" and len(peer.requests) == 1
        stale = _sample(reader, service)
        assert stale["reasons"] == ["HEALTH_SOURCE_STALE"]
        assert stale["facts"]["stale_sources"] == 1 and stale["facts"]["fresh_sources"] == 0
        assert stale["profiles"]["acquisition"] == "degraded"
        _cli_stale_health(roles["reader"], store)
        assert _retained(writer, store) == baseline
        _assert_document(service, store, expected, raw, None)

        before = _now(reader)
        unchanged = collect(source, collector, store, due_only=True)
        after = _now(reader)
        revalidated = _row(reader, source)
        assert unchanged["status"] == "not_modified" and unchanged["documents"] == 0
        assert before <= revalidated["last_attempt"] <= revalidated["last_success"] <= after
        assert revalidated["last_success"] > stopped["last_success"]
        assert revalidated["freshness"] == "fresh" and revalidated["last_error"] is None
        assert _retained(writer, store) == baseline
        same, same_state = _successful_collect(
            source, collector, reader, store, expected, due_only=False
        )
        assert same["status"] == "success" and same["documents"] == 1
        assert same_state["last_success"] > revalidated["last_success"]
        assert _sample(reader, service)["profiles"]["acquisition"] == "ready"
        assert _retained(writer, store) == baseline
        _assert_document(service, store, expected, raw, None)

        before = _now(reader)
        with pytest.raises(WorkbenchError, match="^SOURCE_HTTP_ERROR$"):
            collect(source, collector, store)
        after = _now(reader)
        failed = _row(reader, source)
        assert before <= failed["last_attempt"] <= after
        assert failed["last_attempt"] > same_state["last_attempt"]
        assert failed["last_success"] == same_state["last_success"]
        assert failed["last_error"] == "SOURCE_HTTP_ERROR" and failed["freshness"] == "degraded"
        unhealthy = _sample(reader, service)
        assert unhealthy["reasons"] == ["HEALTH_SOURCE_ERROR"]
        assert not unhealthy["ready"] and unhealthy["profiles"]["acquisition"] == "degraded"
        assert unhealthy["facts"]["error_sources"] == 1
        assert unhealthy["facts"]["retained_after_error_sources"] == 1
        assert unhealthy["facts"]["unmatched_attempts"] == 1
        assert unhealthy["facts"]["fresh_sources"] == 0
        assert _retained(writer, store) == baseline
        _assert_document(service, store, expected, raw, None)

        assert collect(_source(source.source_id, "/temporal", enabled=False), collector, store) == {
            "status": "disabled",
            "documents": 0,
        }
        disabled = _row(reader, source)
        assert disabled["freshness"] == "disabled" and not disabled["enabled"]
        assert disabled["last_attempt"] == failed["last_attempt"]
        assert disabled["last_success"] == failed["last_success"]
        final = _sample(reader, service)
        assert final["reasons"] == ["HEALTH_UNCONFIGURED"]
        assert final["profiles"]["acquisition"] == "unconfigured"
        assert final["facts"]["sources"] == 1 and final["facts"]["enabled_sources"] == 0
        assert final["facts"]["fresh_sources"] == final["facts"]["error_sources"] == 0
        assert len(peer.requests) == 4 and _retained(writer, store) == baseline


def test_publisher_dates_preserve_source_policy_and_do_not_supply_collection_time(
    databases, tmp_path, monkeypatch
):
    _, reader, roles = databases
    collector = Database(roles["collector"])
    store = EvidenceStore(tmp_path / "objects")
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    assert _now(reader) < FUTURE, "declared publisher-date fixture is no longer future"
    atom = (
        '<feed version="0.3"><title>Owned fixture</title>'
        f"<entry><id>urn:ops12:future</id><title>{TITLE}</title><summary>{TEXT}</summary>"
        "<published>2099-01-01T00:00:00Z</published></entry></feed>"
    ).encode()
    html = (
        f'<html><head><title>{TITLE}</title><meta name="date" '
        f'content="2099-01-01T00:00:00Z"></head><body><p>{TEXT}</p></body></html>'
    ).encode()
    cases = [
        ("ops12-missing", "/missing", _rss("urn:ops12:missing"), "urn:ops12:missing", None, False),
        ("ops12-future", "/future", atom, "urn:ops12:future", FUTURE, False),
        (
            "ops12-malformed",
            "/malformed",
            _rss("urn:ops12:malformed", "<pubDate>not-a-date</pubDate>"),
            "urn:ops12:malformed",
            None,
            False,
        ),
        ("ops12-html", "/html", html, f"{ORIGIN}/html", None, True),
    ]
    responses = [(path, None, 200, raw, None) for _, path, raw, _, _, _ in cases]
    with _http_script(monkeypatch, responses) as peer:
        for identity, path, raw, external, published, is_html in cases:
            source = _source(identity, path, html=is_html)
            expected = _expected(source, external, raw, published=published, html=is_html)
            result, state = _successful_collect(
                source, collector, reader, store, expected, due_only=True
            )
            assert result["status"] == "success" and result["documents"] == 1
            assert state["last_success"] < FUTURE
            _assert_document(service, store, expected, raw, published)
        assert len(peer.requests) == 4
    health = _sample(reader, service)
    assert health["ready"] and health["profiles"]["acquisition"] == "ready"
    assert health["facts"]["fresh_sources"] == 4
    assert health["facts"]["future_source_successes"] == 0
    assert health["facts"]["future_source_attempts"] == 0
    # This proves declared syntactic date and collection-time states, not article
    # recency/meaning, source independence, empty/error-page admission or full E05.
