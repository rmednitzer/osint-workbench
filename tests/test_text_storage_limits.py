"""Text beyond PostgreSQL's limits: a bounded index, refused items and progress behind them."""

import base64
import json
import os
import random
import sys
import time
from datetime import datetime
from importlib.resources import files
from types import SimpleNamespace

import psycopg
import pytest
from pydantic import ValidationError

from osint_workbench import api_acquisition, cli, recovery
from osint_workbench.api_acquisition import collect_api
from osint_workbench.collection import collect, feed_documents
from osint_workbench.contracts import DocumentInput, admit_document
from osint_workbench.database import MIGRATIONS, Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from osint_workbench.text import digest
from tests import test_api_transport, test_html_acquisition
from tests.test_api_acquisition import make_due
from tests.test_recovery import (
    _input,
    _rewrite,
    isolated,
    legacy_item,
    policy_arguments,
    published_pair,
)
from tests.test_scheduled_collection import ResponseWire, due, install, source

# Random eight-letter words. One tsvector holds about 87,000 of them. With a title of three
# letters, the first 10,000 characters end inside word 1,111, behind its sixth letter. The
# last piece has 123 words. It would still fit into the index behind the first missing piece.
_random = random.Random(15)
WORDS = ["".join(_random.choices("abcdefghijklmnopqrstuvwxyz", k=8)) for _ in range(109_000)]
WORDS[0], WORDS[1_110], WORDS[86_000], WORDS[-1] = "headword", "boundary", "lastpart", "tailword"
BIG = " ".join(WORDS)
# Payloads as hex bytes. PostgreSQL's parser needs more than 30 s for each of them.
DUMP = f"Sent by evil.invalid: {_random.randbytes(40_960).hex('-').upper()} dumpword"
_halves = [_random.randbytes(3_320).hex("-") for _ in range(100)]
DUMPS = "\n".join(f"{_halves[n]}-innerword-{_halves[n + 1]}" for n in range(0, 100, 2))
ITEMS = [
    ("first", "First evidence"),
    ("big", BIG),
    ("dump", DUMP),
    ("nul", "a\0b"),
    ("last", "Last evidence"),
]


def atom(*entries):
    """XML cannot carry NUL. Base64 content of an Atom feed can."""
    rows = "".join(
        f'<entry><id>{identity}</id><title>{identity[:9]}</title><content type="text/plain" '
        f'mode="base64">{base64.b64encode(text.encode()).decode()}</content></entry>'
        for identity, text in entries
    )
    return f'<feed version="0.3"><title>Fixture</title>{rows}</feed>'.encode()


def assert_partly_indexed(reader, *, dump=True):
    assert reader.status()["partially_indexed_documents"] == 1 + dump
    for word in ("headword", "boundary", "lastpart", *["evil.invalid", "dumpword"] * dump):
        assert len(reader.search(word)) == 1
    assert reader.search("bounda") == reader.search("tailword") == []


def runs(roles):
    with psycopg.connect(roles["admin"]) as conn:
        return conn.execute(
            "SELECT status,accepted_documents,refused_documents,raw_sha256 "
            "FROM ow.collection_runs ORDER BY started_at"
        ).fetchall()


def test_feed_child_refuses_only_the_entries_that_no_document_can_hold():
    unstorable = [("nul", "a\0b"), ("long", "x" * 1_000_001), ("i" * 4097, "Long identity")]
    documents = feed_documents(atom(ITEMS[0], *unstorable, ITEMS[-1]), "fixture")
    texts = [document and document.text for document in documents]
    assert texts == ["First evidence", None, None, None, "Last evidence"]


def test_an_unexpected_defect_is_not_counted_as_a_refusal():
    with pytest.raises(ValidationError, match="timezone required"):
        admit_document(
            source_id="fixture",
            external_id="one",
            title="x" * 2001,
            text="text",
            # Deliberately omit the timezone to exercise the validation failure.
            published_at=datetime(2026, 1, 1),  # noqa: DTZ001
        )


def test_parent_accepts_a_refused_item_but_no_partial_catalogue(monkeypatch):
    def child(*args, stdout, **kwargs):
        stdout.write(b'{"documents":[null],"next_cursor":null}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(api_acquisition.subprocess, "run", child)
    deadline = time.monotonic() + 10
    assert api_acquisition._documents(b"", "fixture", deadline) == ([None], None)
    with pytest.raises(WorkbenchError, match="^API_PARSE_FAILED$"):
        api_acquisition._documents(b"", "fixture", deadline, "cisa-kev/1")


@pytest.mark.integration
def test_import_refuses_nul_before_evidence_and_indexes_oversized_text_in_part(
    databases, tmp_path, monkeypatch, capsys
):
    _, reader, roles = databases
    root, path = tmp_path / "objects", tmp_path / "input.txt"
    monkeypatch.setenv("OW_WRITER_DSN", roles["writer"])
    monkeypatch.setenv("OW_EVIDENCE_ROOT", str(root))
    command = f"osint-workbench import-text --source-id fixture --title big --file {path}"
    monkeypatch.setattr(sys, "argv", command.split(" ", 7))
    path.write_bytes(b"before\0after")
    with pytest.raises(SystemExit):
        cli.main()
    assert json.loads(capsys.readouterr().err) == {"error": "DOCUMENT_CONTAINS_NUL"}
    assert not root.exists() and reader.status()["documents"] == 0

    path.write_text(BIG)
    cli.main()
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["document_effect"] == "inserted"
    assert_partly_indexed(reader, dump=False)
    # Only the index is partial. The stored text is complete.
    service = ReadService(reader, EvidenceStore(root, read_only=True))
    stored = service.document(receipt["document_id"], offset=len(BIG) - 8)
    assert stored["text"] == "tailword" and stored["integrity"] == "verified"


@pytest.mark.integration
def test_feed_proceeds_behind_oversized_and_refused_entries(databases, tmp_path, monkeypatch):
    writer, reader, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    raw = atom(*ITEMS)
    install(monkeypatch, *(ResponseWire(body=raw) for _ in range(3)))
    fault = "ALTER TABLE ow.documents {} CONSTRAINT fault"
    with psycopg.connect(roles["admin"], autocommit=True) as conn:
        conn.execute(fault.format("ADD") + " CHECK (title <> 'first')")
        try:
            with pytest.raises(WorkbenchError, match="^COLLECT_BACKEND_FAILURE$"):
                collect(source(), collector, store, due_only=True)
        finally:
            conn.execute(fault.format("DROP"))
    for _ in range(2):
        due(writer)
        result = collect(source(), collector, store, due_only=True)
        assert result["status"] == "success"
        assert result["documents"] == 4 and result["refused_documents"] == 1
    failed, *succeeded = runs(roles)
    assert failed == ("failed", 0, 1, digest(raw))
    assert succeeded == [("succeeded", 4, 1, digest(raw))] * 2
    assert len(reader.search("Last")) == 1 and reader.status()["documents"] == 4
    assert_partly_indexed(reader)


@pytest.mark.integration
def test_html_page_with_oversized_index_text_is_accepted(databases, tmp_path, monkeypatch):
    _, reader, roles = databases
    page = f"<head><title>big</title></head><body>{BIG}</body>".encode()
    install(monkeypatch, ResponseWire(body=page))
    configured = test_html_acquisition.source(url="http://example.invalid/page")
    store = EvidenceStore(tmp_path / "objects")
    result = collect(configured, Database(roles["collector"]), store)
    assert result["documents"] == 1 and result["refused_documents"] == 0
    assert_partly_indexed(reader, dump=False)


@pytest.mark.integration
def test_api_reaches_the_page_behind_oversized_and_refused_items(databases, tmp_path, monkeypatch):
    _, reader, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    pages = [
        json.dumps(
            {"items": [{"id": i, "title": i, "text": t} for i, t in items], "next_cursor": cursor}
        ).encode()
        for items, cursor in ((ITEMS, "next"), ([("behind", "Next page")], None))
    ]
    wires = iter(pages)
    monkeypatch.setattr(api_acquisition, "_page", lambda *args: next(wires))
    for expected in (("partial", 4, 1), ("success", 1, 0)):
        result = collect_api(test_api_transport.source(), collector, store)
        assert (result["status"], result["documents"], result["refused_documents"]) == expected
        make_due(roles)
    assert [row[1:] for row in runs(roles)] == [(4, 1, digest(pages[0])), (1, 0, digest(pages[1]))]
    assert_partly_indexed(reader)


@pytest.mark.integration
def test_densest_text_is_indexed_within_the_statement_timeout(databases, tmp_path):
    writer, reader, _ = databases
    # Short compounds of four-byte letters need almost 8 index bytes per character.
    letters = random.Random(8).choices(range(0x20000, 0x2A000), k=4 * 166_667)
    words = ["{}{}-{}{}".format(*map(chr, letters[i : i + 4])) for i in range(0, len(letters), 4)]
    words[20_000] = "covered"  # Behind 120,000 characters.
    text = " ".join(words)[:1_000_000]
    longest = DocumentInput(
        source_id="fixture", external_id="dense", title=text[500_000:502_000], text=text
    )
    writer.ingest(longest, b"raw", EvidenceStore(tmp_path / "objects"))
    assert len(reader.search("covered")) == 1
    assert reader.status()["partially_indexed_documents"] == 1


@pytest.mark.integration
def test_index_misses_no_word_without_the_mark_and_needs_bounded_time(databases):
    writer, _, _ = databases
    # As many long host names as a real list could have, then paths. The parser reads ./ and
    # ~/ differently at the start of a piece.
    slug = "a-long-name-with-many-parts-of-a-synthetic-report-about"
    lines = "".join(f"https://{slug}-{n}.invalid/{n}?id={n}\n" for n in range(4_000))
    lines += "".join(f"./etc{n}/app.conf\n~/{n}.txt\n" for n in range(2_000))
    markup = 'Uses <script> and <iframe src="http://evil.invalid/x.js"> or <!-- before tailword'
    with writer.connect() as conn:  # The statement timeout of the application.
        # An installation can have this setting. It changes a backslash in a plain literal.
        conn.execute("SET standard_conforming_strings=off")
        for text, words in (
            (lines, lines),
            (markup, "Uses script and iframe src http://evil.invalid/x.js or before tailword"),
            ("<!--" * 250_000, ""),
            # An index of the others can miss a word.
            (DUMPS, None),
            ("~/" * 500_000, None),
            ("no;space;" * 2_000, None),
            # White space for the parser only in some locales.
            ("wide\u3000space;" * 2_000, None),
        ):
            row = conn.execute(
                "SELECT v @@ '''partial index'''::tsquery AS marked,"
                "v @@ 'innerword'::tsquery AS dumped,"
                "strip(v)=strip(to_tsvector('simple',%(words)s)) AS complete "
                "FROM ow.document_search_vector('',%(text)s) v",
                {"text": text, "words": words},
            ).fetchone()
            assert row == {
                "marked": words is None,
                "dumped": text is DUMPS,
                "complete": None if words is None else True,
            }


@pytest.mark.integration
def test_core14_upgrade_keeps_vectors_and_restores_statistics(roles, tmp_path):
    with isolated(roles, retrieval=False) as target:
        with psycopg.connect(target["admin"]) as conn:
            conn.execute("DROP SCHEMA ow_capacity, ow CASCADE")
            for version, name in enumerate(MIGRATIONS[:14], 1):
                script = files("osint_workbench").joinpath(name).read_text()
                conn.execute(script)
                conn.execute(
                    "INSERT INTO ow.migrations VALUES (%s,%s)", (version, digest(script.encode()))
                )
        writer, store = Database(target["writer"]), EvidenceStore(tmp_path / "objects")
        legacy_item(target)
        document = _input("Straße storage, 10.0.0.1 and first-class words.")
        document = document.model_copy(update={"title": "~/notes"})
        identifier = writer.ingest(document, b"raw", store)
        with psycopg.connect(target["admin"]) as conn:
            conn.execute(
                "INSERT INTO ow.collection_runs(run_id,source_id,status) "
                "VALUES (gen_random_uuid(),'fixture','succeeded')"
            )
            before = conn.execute("SELECT search_vector::text FROM ow.documents").fetchall()
        migrate(target["admin"])
        migrate(target["admin"])
        with psycopg.connect(target["admin"]) as conn:
            assert conn.execute("SELECT search_vector::text FROM ow.documents").fetchall() == before
            assert conn.execute(
                "SELECT 1 FROM pg_stats WHERE schemaname='ow' AND tablename='documents' "
                "AND attname='search_vector'"
            ).fetchone()
        assert runs(target) == [("succeeded", 0, 0, None)]
        assert writer.ingest(document, b"raw", store) == identifier
        reader = Database(target["reader"])
        reader.validate_reader()
        Database(target["collector"]).validate_collector()
        assert reader.status()["partially_indexed_documents"] == 0


@pytest.mark.integration
@pytest.mark.parametrize("origin", ["current", "core-15", "core-14", "forged"])
def test_restore_rebuilds_the_partial_index_and_keeps_the_refusal_count(
    databases, tmp_path, monkeypatch, origin
):
    _, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    install(monkeypatch, ResponseWire(body=atom(*ITEMS)))
    collect(source(), Database(roles["collector"]), store)
    path = tmp_path / "checkpoint.owcp"
    sha = recovery.checkpoint(Database(roles["admin"]), store, path)["sha256"]
    if origin.startswith("core-"):
        core = int(origin.removeprefix("core-"))
        sha = _rewrite(path, lambda payload: published_pair(payload, core))
    elif origin == "forged":
        # A core 14 history cannot carry the count that core 15 introduced.
        def forge(payload):
            refused = [row["refused_documents"] for row in payload["tables"]["collection_runs"]]
            published_pair(payload, 14, 5)
            for row, count in zip(payload["tables"]["collection_runs"], refused, strict=True):
                row["refused_documents"] = count

        sha = _rewrite(path, forge)
    policy = policy_arguments(roles, path)
    with isolated(roles, retrieval=os.environ.get("OW_TEST_RETRIEVAL") == "1") as target:
        admin, root = Database(target["admin"]), tmp_path / "restored"
        if origin == "forged":
            with pytest.raises(WorkbenchError, match="^RECOVERY_COLUMNS_MISMATCH$"):
                recovery.restore(admin, path, sha, root, **policy)
            return
        if origin == "current":
            # Table rights suffice, as for the restore login of the container profile.
            with psycopg.connect(target["admin"]) as conn:
                for right in ("USAGE ON", "ALL ON ALL TABLES IN", "ALL ON ALL SEQUENCES IN"):
                    conn.execute(f"GRANT {right} SCHEMA ow TO ow_test_lifecycle")
            admin = Database(target["lifecycle"])
        result = recovery.restore(admin, path, sha, root, **policy)
        assert result["adopted_core_v14"] is (origin == "core-14")
        assert result["adopted_core_v15"] is (origin == "core-15")
        assert [row[2] for row in runs(target)] == [0 if origin == "core-14" else 1]
        assert_partly_indexed(Database(target["reader"]))


@pytest.mark.integration
def test_format2_core14_profile6_checkpoint_is_refused_before_acceptance(databases, tmp_path):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("native optional retrieval profile unavailable")
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(_input(), b"synthetic core14/profile6", store)
    path = tmp_path / "unpublished-pair.owcp"
    recovery.checkpoint(Database(roles["admin"]), store, path)

    def unpublished(payload):
        profile6 = payload["migrations"]["retrieval/6"]
        published_pair(payload, 14, 5)
        payload["migrations"]["retrieval/6"] = profile6

    sha = _rewrite(path, unpublished)
    policy = policy_arguments(roles, path)
    with isolated(roles, retrieval=True) as target:
        admin, root = Database(target["admin"]), tmp_path / "refused"
        with pytest.raises(WorkbenchError, match="^RECOVERY_SCHEMA_MISMATCH$"):
            recovery.restore(admin, path, sha, root, **policy)
        assert not root.exists()
        with admin.connect() as conn:
            assert conn.execute(
                "SELECT (SELECT count(*) FROM ow.documents) AS documents,"
                "(SELECT count(*) FROM ow.snapshots) AS snapshots,"
                "(SELECT count(*) FROM ow.jobs) AS jobs,"
                "(SELECT revision FROM ow.lifecycle_control) AS revision"
            ).fetchone() == {"documents": 0, "snapshots": 0, "jobs": 0, "revision": 0}
