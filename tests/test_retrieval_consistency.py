"""Native transport recovery and activation consistency, not semantic quality."""

import asyncio
import hashlib
import json
import os
import select
import socket
import sys
import tempfile
import threading
import time
from contextlib import suppress
from queue import Queue

import pytest
from mcp import Client, StdioServerParameters
from mcp.client import stdio
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from osint_workbench.contracts import DocumentInput
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from osint_workbench.vector_index import VectorIndex

pytestmark = pytest.mark.integration


def _ingest_expected(writer, store, *, external, title, text):
    """Derive citations from authored inputs, independently of search/DB output."""
    source = "retrieval-consistency"
    raw = text.encode()
    body_sha = hashlib.sha256(raw).hexdigest()
    external_sha = hashlib.sha256(external.encode()).hexdigest()
    snapshot = hashlib.sha256(
        json.dumps([source, body_sha, body_sha, "text/1"]).encode()
    ).hexdigest()
    document = hashlib.sha256(
        json.dumps([source, external_sha, snapshot, title, None]).encode()
    ).hexdigest()
    assert (
        writer.ingest(
            DocumentInput(source_id=source, external_id=external, title=title, text=text),
            raw,
            store,
        )
        == document
    )
    return {"document_id": document, "snapshot_id": snapshot}


class _DatabaseRelay:
    """Forward real PostgreSQL bytes; refuse only new test-owned connections."""

    def __init__(self, reader_dsn):
        parameters = conninfo_to_dict(reader_dsn)
        host = parameters.get("hostaddr") or parameters.get("host")
        # This transport fixture deliberately targets the owned loopback profile.
        if host not in ("127.0.0.1", "::1"):
            raise RuntimeError("relay requires a numeric loopback fixture endpoint")
        self.upstream = (host, int(parameters.get("port", "5432")))
        self.stop = threading.Event()
        self.refusing = threading.Event()
        self.lock = threading.Lock()
        self.sockets = set()
        self.threads = []
        self.errors = []
        self.forwarded = self.rejected = self.bytes_forwarded = 0
        self.listener = None

    def __enter__(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.listener.bind(("127.0.0.1", 0))
            self.listener.listen(16)
            self.listener.settimeout(0.05)
            self.endpoint = self.listener.getsockname()
            self.acceptor = threading.Thread(target=self._accept, name="retrieval-relay-accept")
            self.acceptor.start()
        except BaseException:
            self.listener.close()
            raise
        return self

    def counts(self):
        with self.lock:
            return self.forwarded, self.rejected, self.bytes_forwarded

    def _accept(self):
        while not self.stop.is_set():
            try:
                client, _ = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if not self.stop.is_set():
                    self.errors.append("accept failed")
                return
            with self.lock:
                if self.refusing.is_set():
                    self.rejected += 1
                    client.close()
                    continue
                if len(self.sockets) >= 32 or len(self.threads) >= 64:
                    self.errors.append("relay connection limit")
                    client.close()
                    continue
                self.sockets.add(client)
                thread = threading.Thread(
                    target=self._forward, args=(client,), name="retrieval-relay-forward"
                )
                self.threads.append(thread)
            thread.start()

    def _forward(self, client):
        upstream = None
        try:
            upstream = socket.create_connection(self.upstream, timeout=2)
            with self.lock:
                self.sockets.add(upstream)
                self.forwarded += 1
            client.settimeout(0.5)
            upstream.settimeout(0.5)
            peers = {client: upstream, upstream: client}
            while not self.stop.is_set():
                readable, _, _ = select.select(list(peers), [], [], 0.05)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    peers[source].sendall(data)
                    with self.lock:
                        self.bytes_forwarded += len(data)
        except (ConnectionError, OSError, ValueError) as exc:
            if not self.stop.is_set():
                # Socket resets at normal client shutdown are not backend rows/errors.
                if not isinstance(exc, ConnectionError):
                    self.errors.append(type(exc).__name__)
        finally:
            for connection in (client, upstream):
                if connection is not None:
                    with suppress(OSError):
                        connection.close()
                    with self.lock:
                        self.sockets.discard(connection)

    def __exit__(self, *_):
        self.stop.set()
        self.listener.close()
        with self.lock:
            connections = tuple(self.sockets)
        for connection in connections:
            with suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
            connection.close()
        deadline = time.monotonic() + 5
        self.acceptor.join(max(0, deadline - time.monotonic()))
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        assert not self.acceptor.is_alive(), "relay accept thread survived cleanup"
        assert not any(thread.is_alive() for thread in self.threads), (
            "relay worker survived cleanup"
        )
        assert not self.sockets, "relay sockets survived cleanup"
        assert not self.errors, "relay transport failed"


def _decoded(result):
    assert len(result.content) == 1 and result.content[0].type == "text"
    return json.loads(result.content[0].text)


def test_lexical_mcp_distinguishes_empty_database_outage_and_recovery(
    databases, tmp_path, monkeypatch
):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    source_text = "storage disk"
    citation = _ingest_expected(
        writer, store, external="positive", title="Positive fixture", text=source_text
    )
    spawned = []
    spawn = stdio._create_platform_compatible_process

    async def observe_spawn(*args, **kwargs):
        # Observe the actual SDK-owned process without replacing its transport.
        process = await spawn(*args, **kwargs)
        spawned.append(process)
        return process

    monkeypatch.setattr(stdio, "_create_platform_compatible_process", observe_spawn)
    with (
        _DatabaseRelay(roles["reader"]) as relay,
        tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr,
    ):
        endpoint = relay.endpoint
        relay_dsn = make_conninfo(
            roles["reader"], host=endpoint[0], hostaddr=endpoint[0], port=str(endpoint[1])
        )
        env = {**os.environ, "OW_READER_DSN": relay_dsn, "OW_EVIDENCE_ROOT": str(store.root)}
        env.pop("OW_ENCODER_MANIFEST", None)
        env.pop("OW_RERANKER_MANIFEST", None)
        parameters = StdioServerParameters(
            command=sys.executable, args=["-m", "osint_workbench.cli", "mcp"], env=env
        )

        async def run():
            async with Client(
                stdio.stdio_client(parameters, errlog=stderr), read_timeout_seconds=15
            ) as client:
                assert len(spawned) == 1 and spawned[0].returncode is None

                async def search(query):
                    result = await client.call_tool(
                        "search_documents", {"query": query, "view": "references"}
                    )
                    assert not result.is_error
                    value = _decoded(result)
                    assert value["strategy"] == "lexical" and not value["degraded"]
                    return value

                before = relay.counts()
                positive = await search("disk")
                assert positive["results"] == [citation]
                empty = await search("nomatchsentinel")
                assert empty["results"] == []
                available = relay.counts()
                assert available[0] > before[0] and available[2] > before[2]

                relay.refusing.set()
                try:
                    result = await client.call_tool(
                        "search_documents", {"query": "disk", "view": "references"}
                    )
                    assert result.is_error is True
                    assert _decoded(result) == {"error": "BACKEND_UNAVAILABLE"}
                    assert len(result.content[0].text.encode()) < 128
                    rejected = relay.counts()
                    assert rejected[1] > available[1]
                    assert rejected[0] == available[0]
                    assert spawned[0].returncode is None
                finally:
                    relay.refusing.clear()

                assert relay.endpoint == endpoint
                assert await search("disk") == positive
                assert await search("nomatchsentinel") == empty
                recovered = relay.counts()
                assert recovered[0] > rejected[0] and recovered[2] > rejected[2]
                assert recovered[1] == rejected[1]
                assert len(spawned) == 1 and spawned[0].returncode is None
                return result.model_dump_json()

        try:
            bounded_error = asyncio.run(run())
        finally:
            # The real SDK transport closes stdin, escalates if needed, and reaps.
            assert len(spawned) == 1 and spawned[0].returncode is not None
        stderr.seek(0)
        diagnostic = stderr.read(16385)
        assert len(diagnostic.encode()) <= 16384, "MCP diagnostic exceeded fixture bound"
        sensitive = (
            roles["reader"],
            relay_dsn,
            conninfo_to_dict(roles["reader"])["password"],
            str(store.root),
            source_text,
        )
        assert not any(value in diagnostic + bounded_error for value in sensitive)


def test_activation_during_native_read_keeps_accepted_generation_and_exact_citations(
    databases, encoder_bundle, tmp_path, monkeypatch
):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("pgvector profile unavailable; not verified")
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    previous_text = "disk storage"
    previous = _ingest_expected(
        writer, store, external="replaced", title="Previous fixture", text=previous_text
    )
    unchanged = _ingest_expected(
        writer, store, external="unchanged", title="Unchanged fixture", text="patch vulnerability"
    )
    builder = VectorIndex(writer, encoder_bundle)
    first = builder.build(store)
    assert first["status"] == "ready" and first["documents"] == 2
    builder.activate(first["generation_id"])
    replacement = _ingest_expected(
        writer, store, external="replaced", title="Replacement fixture", text="vulnerability patch"
    )
    second = builder.build(store)
    assert second["status"] == "ready" and second["documents"] == 2
    assert first["generation_id"] != second["generation_id"]
    service = ReadService(reader, EvidenceStore(store.root, read_only=True), encoder=encoder_bundle)
    owned_encoder = service.index.encoder
    assert owned_encoder is not encoder_bundle
    native_query = owned_encoder.query
    query = "disk"
    # Real authored native weights give this query a nonzero vector. Neither
    # current title/body contains it, so G1 semantic membership is C, G2 is B/C.
    assert any(component != 0 for component in native_query(query))
    entered, release = threading.Event(), threading.Event()
    result = Queue(maxsize=1)

    def pause_native_query(text):
        assert text == query
        # The real index has already admitted its repeatable-read G1 snapshot.
        # Only timing changes; the original bound native method supplies vectors.
        entered.set()
        if not release.wait(30):
            raise RuntimeError("activation timing barrier expired")
        return native_query(text)

    def search():
        try:
            result.put((service.search(query), None))
        except BaseException as exc:
            result.put((None, type(exc).__name__))

    thread = threading.Thread(target=search, name="retrieval-paused-native-read")
    with monkeypatch.context() as timing:
        timing.setattr(owned_encoder, "query", pause_native_query)
        thread.start()
        try:
            assert entered.wait(10), "native read did not reach the timing barrier"
            # Both builds precede this pause: build needs the exclusive lifecycle
            # lock, while real activation uses a compatible shared connection.
            activated = builder.activate(second["generation_id"])
            assert activated == {"generation_id": second["generation_id"], "status": "active"}
            assert thread.is_alive()
        finally:
            release.set()
            thread.join(60)
            assert not thread.is_alive(), "native read survived barrier cleanup"
    paused, failure = result.get_nowait()
    assert failure is None, "native read failed"
    assert paused["strategy"] == "hybrid-exact"
    assert paused["generation_id"] == first["generation_id"]
    assert paused["corpus_state"] == "changed"
    assert paused["degraded"] is True and paused["degradation_reason"] == "CORPUS_CHANGED"
    assert paused["omitted_candidates"] == paused["excluded_documents"] == 0
    assert [
        {"document_id": row["document_id"], "snapshot_id": row["snapshot_id"]}
        for row in paused["results"]
    ] == [unchanged]
    assert all(row["lexical_rank"] is None for row in paused["results"])

    current = service.search(query)
    assert current["strategy"] == "hybrid-exact"
    assert current["generation_id"] == second["generation_id"]
    assert current["corpus_state"] == "current"
    assert current["degraded"] is False and current["degradation_reason"] is None
    assert current["omitted_candidates"] == current["excluded_documents"] == 0
    assert {(row["document_id"], row["snapshot_id"]) for row in current["results"]} == {
        (item["document_id"], item["snapshot_id"]) for item in (replacement, unchanged)
    }
    assert len(current["results"]) == 2
    assert all(row["lexical_rank"] is None for row in current["results"])
    retained = service.document(previous["document_id"])
    assert retained["snapshot_id"] == previous["snapshot_id"]
    assert retained["text"] == previous_text and retained["integrity"] == "verified"
    assert service.evidence(previous["snapshot_id"])["integrity"] == "verified"
    # Heads stay fixed during the pause. These exact citations check activation
    # consistency, not concurrent head/hydration drift or model relevance.
