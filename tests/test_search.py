"""Synthetic scope, ordering and disclosure oracles for the installed reader."""

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace

import pytest

from osint_workbench.contracts import DocumentInput
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from osint_workbench.text import digest

SINCE = "2024-02-29T01:00:00+01:00"
UNTIL = "2024-03-01T00:00:00Z"


@pytest.mark.parametrize(
    "selectors",
    [
        {"source_id": "private-canary' OR true"},
        {"source_id": "wrong\n"},
        {"source_id": "x" * 97},
        {"published_since": "2024-02-29T01:00:00"},
        {"published_until": "2024-02-30T00:00:00Z"},
        {"published_until": "2024-02-29T01:00:00+00:60"},
        {"published_since": "2024-02-29T00:00:00.0000001Z"},
        {"published_since": "0001-01-01T00:00:00+01:00"},
        {"published_since": True},
        {"published_since": SINCE, "published_until": "2024-02-29T00:00:00Z"},
        {"published_since": UNTIL, "published_until": SINCE},
        {"view": "private-canary"},
        {"query": "disk\0"},
        {"query": "\ud800"},
        {"query": " " * 2000 + "x"},
    ],
)
def test_invalid_scope_is_refused_before_storage_or_inference(selectors):
    reader = ReadService(
        SimpleNamespace(validate_reader=lambda: None), SimpleNamespace(read_only=True)
    )
    with pytest.raises(WorkbenchError, match="^INVALID_(SEARCH_FILTER|SEARCH_VIEW|QUERY)$"):
        reader.search(**{"query": "disk", **selectors})


def test_reference_view_does_not_inherit_extra_backend_fields():
    reader = ReadService(
        SimpleNamespace(validate_reader=lambda: None, connect=nullcontext),
        SimpleNamespace(read_only=True),
    )
    ids = {"document_id": "a" * 64, "snapshot_id": "b" * 64}
    routing = {"strategy": "hybrid-exact", "degraded": True, "degradation_reason": "CORPUS_CHANGED"}
    reader.index = SimpleNamespace(
        search=lambda *args, **kwargs: {
            **routing,
            "trace": "private-canary",
            "results": [{**ids, "text": "private-canary", "unrecognized": "private-canary"}],
        }
    )
    assert reader.search("disk", view="references") == {
        **routing,
        "view": "references",
        "results": [ids],
    }


@pytest.mark.integration
def test_cli_import_preserves_explicit_instants_and_rejects_bad_dates_before_storage(
    databases, tmp_path
):
    _, reader, roles = databases
    root = tmp_path / "objects"
    path = tmp_path / "bulletin.txt"
    path.write_text("Synthetic storage bulletin")

    def ingest(instant):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "osint_workbench.cli",
                "import-text",
                "--file",
                str(path),
                "--source-id",
                "bulletin",
                "--title",
                "Synthetic",
                "--published-at",
                instant,
            ],
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("OW_")},
                "OW_WRITER_DSN": roles["writer"],
                "OW_EVIDENCE_ROOT": str(root),
            },
            capture_output=True,
            timeout=15,
            check=False,
        )

    rejected = ingest("2024-02-29")
    assert rejected.returncode == 1 and not rejected.stdout and not root.exists()
    assert json.loads(rejected.stderr) == {"error": "INVALID_CONFIGURATION_OR_INPUT"}
    first = ingest(SINCE)
    assert first.returncode == 0 and not first.stderr
    doc = json.loads(first.stdout)["document_id"]
    replay = ingest("2024-02-29T00:00:00Z")
    assert replay.returncode == 0 and json.loads(replay.stdout)["document_id"] == doc
    service = ReadService(reader, EvidenceStore(root, read_only=True))
    result = service.search("storage", source_id="bulletin", published_since=SINCE)
    assert [row["document_id"] for row in result["results"]] == [doc]
    assert result["results"][0]["published_at"] == "2024-02-29T00:00:00+00:00"


@pytest.mark.integration
def test_publication_window_source_order_and_references(databases, tmp_path):
    writer, reader, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))

    def add(key, published, source="News", body="disk"):
        return writer.ingest(
            DocumentInput(
                source_id=source,
                external_id=key,
                title="Synthetic " + key,
                text=body,
                published_at=datetime.fromisoformat(published) if published else None,
            ),
            key.encode(),
            store,
        )

    body = "disk " + "Ö" * 994 + "🧭" + "e\u0301"
    first = add("first", "2024-02-29T00:00:00Z", body=body)
    second = add("last", "2024-02-29T23:59:59.999999Z")
    upper = add("end", UNTIL)
    undated = add("unknown", None)
    other = add("wrong-case", SINCE, "news", "disk " * 20)
    before = add("earlier", "2024-02-28T23:59:59.999999Z")
    with writer.connect() as conn:
        conn.execute("INSERT INTO ow.document_heads VALUES ('News','another-head',%s)", (first,))

    all_rows = service.search("disk")["results"]
    assert len(all_rows) == 6 and all_rows[0]["document_id"] == other
    assert next(r for r in all_rows if r["document_id"] == undated)["published_at"] is None
    for filters, expected in [
        ({"published_since": SINCE}, {first, second, upper, other}),
        ({"published_until": UNTIL}, {before, first, second, other}),
        ({"source_id": "News"}, {first, second, upper, undated, before}),
        ({"source_id": "absent"}, set()),
    ]:
        assert {r["document_id"] for r in service.search("disk", **filters)["results"]} == expected

    selectors = {"source_id": "News", "published_since": SINCE, "published_until": UNTIL}
    rows = service.search("disk", **selectors)["results"]
    assert len(rows) == 2 and {r["document_id"] for r in rows} == {first, second}
    assert [r["lexical_rank"] for r in rows] == [1, 2]
    assert service.search("disk", limit=1, offset=1, **selectors)["results"] == rows[1:]
    hit = next(r for r in rows if r["document_id"] == first)
    assert hit["published_at"] == "2024-02-29T00:00:00+00:00"
    assert hit["excerpt_truncated"] and hit["excerpt"] == body[:1000]
    assert (hit["excerpt_start"], hit["excerpt_end"]) == (0, 1000)
    tail = service.document(first, offset=hit["excerpt_end"])
    assert tail["text"] == body[tail["text_start"] : tail["text_end"]] == "e\u0301"
    assert tail["text_sha256"] == digest(body.encode())
    refs = service.search("disk", view="references", **selectors)
    assert refs["view"] == "references"
    assert refs["results"] == [{k: r[k] for k in ("document_id", "snapshot_id")} for r in rows]

    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "osint_workbench.cli",
            "search",
            "disk",
            "--source-id",
            "News",
            "--published-since",
            SINCE,
            "--published-until",
            UNTIL,
            "--limit",
            "1",
            "--offset",
            "1",
            "--view",
            "references",
        ],
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("OW_")},
            "OW_READER_DSN": roles["reader"],
            "OW_EVIDENCE_ROOT": str(store.root),
        },
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0 and not result.stderr
    assert json.loads(result.stdout)["results"] == refs["results"][1:]
    assert all(value not in result.stdout for value in (b"News", b"Synthetic", b"disk"))
