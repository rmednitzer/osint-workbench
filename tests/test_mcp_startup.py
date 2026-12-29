"""Bounded startup checks are not a complete DB/store identity certificate."""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from mcp import Client, StdioServerParameters

from osint_workbench import mcp_server
from osint_workbench.contracts import DocumentInput
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService

QUERY = "SELECT raw_sha256,text_sha256 FROM ow.visible_snapshots ORDER BY snapshot_id LIMIT 1"


class SampleDatabase:
    def __init__(self, row):
        self.row, self.events, self.active = row, [], False
        self.denied = False
        self.failure = None

    @contextmanager
    def connect(self):
        self.events.append("connect")
        self.active = True
        try:
            yield self
        finally:
            self.active = False
            self.events.append("close")

    def validate_reader(self, *, connection=None):
        if connection is not None:
            assert connection is self and self.active
            self.events.append("authority")
        if self.denied:
            raise WorkbenchError("UNSAFE_READER_IDENTITY")

    def execute(self, query):
        assert self.active and self.events[-1] == "authority" and query == QUERY
        self.events.append("query")
        if self.failure:
            raise self.failure
        return SimpleNamespace(fetchone=lambda: self.row)


def test_one_pair_is_checked_while_database_admission_is_held(tmp_path, monkeypatch):
    writable = EvidenceStore(tmp_path / "objects")
    raw, text = writable.put(b"synthetic raw"), writable.put(b"synthetic text")
    database = SampleDatabase({"raw_sha256": raw, "text_sha256": text})
    store = EvidenceStore(writable.root, read_only=True)
    check = store.require_any_set

    def ordered(groups):
        assert database.active and groups == ((raw, text),)
        check(groups)

    monkeypatch.setattr(store, "require_any_set", ordered)
    ReadService(database, store).require_evidence_ready()
    assert database.events == ["connect", "authority", "query", "close"]


def test_no_visible_rows_checks_only_the_existing_directory(tmp_path, monkeypatch):
    root = tmp_path / "objects"
    root.mkdir()
    store = EvidenceStore(root, read_only=True)
    database = SampleDatabase(None)

    def forbidden(*args):
        raise AssertionError("no pair exists to verify")

    monkeypatch.setattr(store, "require_any_set", forbidden)
    ReadService(database, store).require_evidence_ready()
    assert list(root.iterdir()) == [] and not database.active
    missing = tmp_path / "missing"
    with pytest.raises(WorkbenchError, match="^EVIDENCE_UNAVAILABLE$"):
        ReadService(database, EvidenceStore(missing, read_only=True)).require_evidence_ready()
    assert not missing.exists()


def test_authority_precedes_store_access_and_backend_failures_are_fixed(tmp_path):
    database = SampleDatabase(None)
    store = EvidenceStore(tmp_path / "missing", read_only=True)
    service = ReadService(database, store)
    database.denied = True
    with pytest.raises(WorkbenchError, match="^UNSAFE_READER_IDENTITY$"):
        service.require_evidence_ready()
    assert database.events == ["connect", "authority", "close"]
    database.denied = False
    database.failure = RuntimeError("synthetic-private-dsn-canary")
    with pytest.raises(WorkbenchError) as caught:
        service.require_evidence_ready()
    assert str(caught.value) == "BACKEND_UNAVAILABLE" and not database.active
    assert "canary" not in str(caught.value)


def test_serve_checks_readiness_before_opening_protocol_transport(monkeypatch, capsys):
    calls = []

    def factory(service):
        calls.append("factory")
        return object()

    def transport():
        raise AssertionError("transport must remain unopened")

    def refuse():
        calls.append("readiness")
        raise WorkbenchError("EVIDENCE_UNAVAILABLE")

    monkeypatch.setattr(mcp_server, "make_server", factory)
    monkeypatch.setattr(mcp_server, "stdio_server", transport)
    with pytest.raises(WorkbenchError, match="^EVIDENCE_UNAVAILABLE$"):
        asyncio.run(mcp_server.serve(SimpleNamespace(require_evidence_ready=refuse)))
    assert calls == ["factory", "readiness"]
    assert capsys.readouterr() == ("", "")


def environment(reader_dsn, root):
    return {
        **{key: value for key, value in os.environ.items() if not key.startswith("OW_")},
        "OW_READER_DSN": reader_dsn,
        "OW_EVIDENCE_ROOT": str(root),
    }


def ingest(writer, store, external="one"):
    return writer.ingest(
        DocumentInput(
            source_id="fixture",
            external_id=external,
            title="Synthetic startup record",
            text="Synthetic evidence " + external,
            published_at=datetime(2099, 1, 2, tzinfo=UTC),
        ),
        ("Synthetic raw " + external).encode(),
        store,
    )


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
def test_actual_cli_startup_and_typed_postgres_timestamps(databases, tmp_path, mode):
    writer, reader, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    document = ingest(writer, store)
    snapshot = reader.document(document)["snapshot_id"]

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "osint_workbench.cli", "mcp"],
            env=environment(roles["reader"], store.root),
        )
        async with Client(params, mode=mode, read_timeout_seconds=10) as client:
            assert len((await client.list_tools()).tools) == 7
            for name, args, field in [
                ("get_document", {"document_id": document}, "published_at"),
                ("get_evidence", {"snapshot_id": snapshot}, "acquired_at"),
            ]:
                result = await client.call_tool(name, args)
                assert not result.is_error
                instant = json.loads(result.content[0].text)[field]
                assert "T" in instant and instant.endswith("Z")
                assert datetime.fromisoformat(instant).tzinfo is not None

    asyncio.run(run())


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["missing", "file", "symlink", "fifo", "unrelated", "corrupt"])
def test_cli_refuses_wrong_root_before_any_protocol_output(databases, tmp_path, kind):
    writer, reader, roles = databases
    store = EvidenceStore(tmp_path / "correct")
    document = ingest(writer, store)
    wrong = tmp_path / "synthetic-private-root-canary"
    if kind == "file":
        wrong.write_text("synthetic-private-evidence-canary")
    elif kind == "symlink":
        wrong.symlink_to(store.root, target_is_directory=True)
    elif kind == "fifo":
        os.mkfifo(wrong)
    elif kind == "unrelated":
        wrong.mkdir()
    elif kind == "corrupt":
        raw = reader.snapshot(reader.document(document)["snapshot_id"])["raw_sha256"]
        (store.root / raw[:2] / raw).write_bytes(b"synthetic-private-evidence-canary")
        wrong = store.root
    result = subprocess.run(
        [sys.executable, "-I", "-m", "osint_workbench.cli", "mcp"],
        env=environment(roles["reader"], wrong),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 1 and result.stdout == ""
    assert json.loads(result.stderr) == {
        "error": "EVIDENCE_INTEGRITY_MISMATCH" if kind == "corrupt" else "EVIDENCE_UNAVAILABLE"
    }
    assert "canary" not in result.stderr and str(tmp_path) not in result.stderr


@pytest.mark.integration
def test_ordered_sample_is_not_a_complete_store_certificate(databases, tmp_path):
    writer, reader, _ = databases
    complete = EvidenceStore(tmp_path / "complete")
    documents = [ingest(writer, complete, name) for name in ("one", "two")]
    with reader.connect() as conn:
        rows = conn.execute(
            "SELECT snapshot_id,raw_sha256,text_sha256 FROM ow.visible_snapshots "
            "ORDER BY snapshot_id"
        ).fetchall()
    partial = EvidenceStore(tmp_path / "partial")
    for key in ("raw_sha256", "text_sha256"):
        assert partial.put(complete.get(rows[0][key])) == rows[0][key]
    service = ReadService(reader, EvidenceStore(partial.root, read_only=True))
    service.require_evidence_ready()
    with pytest.raises(WorkbenchError, match="^EVIDENCE_UNAVAILABLE$"):
        service.evidence(rows[1]["snapshot_id"])
    assert len(documents) == 2


@pytest.mark.integration
def test_empty_visible_corpus_has_only_directory_readiness(databases, tmp_path):
    _, reader, _ = databases
    root = tmp_path / "empty"
    root.mkdir()
    ReadService(reader, EvidenceStore(root, read_only=True)).require_evidence_ready()
    assert list(root.iterdir()) == []
