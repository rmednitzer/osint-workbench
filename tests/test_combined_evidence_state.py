"""One authored state/attribution oracle, not semantic model-quality evidence."""

import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from osint_workbench import intelligence
from osint_workbench.contracts import DocumentInput
from osint_workbench.database import Database
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from tests.test_intelligence import FixtureGenerator

pytestmark = pytest.mark.integration

# These are authored positions, not a generator's understanding of a disagreement.
CORPUS = (
    ("stale", "ret14-stale", "Stale report", "Storage is unavailable.", "negated"),
    ("opposing", "ret14-opposing", "Opposing report", "Storage is available.", "asserted"),
    ("copy", "ret14-copy", "Copied report", "Storage is unavailable.", "negated"),
    ("pending", "ret14-opposing", "Pending report", "Storage may recover.", "uncertain"),
)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def identities(document, raw):
    """Independent published JSON/hash encoding; never call the production ID helper."""
    text = sha(document.text.encode())
    snapshot = sha(json.dumps([document.source_id, sha(raw), text, "text/1"]).encode())
    identifier = sha(
        json.dumps(
            [
                document.source_id,
                sha(document.external_id.encode()),
                snapshot,
                document.title,
                document.published_at.isoformat() if document.published_at else None,
            ]
        ).encode()
    )
    return identifier, snapshot, text


def assertion_oracle(document_id, job_id, proposal, reviewed):
    row = {**proposal, "start_offset": 0, "end_offset": len(proposal["quote"])}
    identifier = sha((sha(str(job_id).encode()) + json.dumps(row, sort_keys=True)).encode())
    return {
        "assertion_id": identifier,
        "document_id": document_id,
        **row,
        "review_state": "accept" if reviewed else "pending",
        **{
            role + "_label_binding_id": sha(
                json.dumps([document_id, 0, len(proposal["quote"]), role, proposal[role]]).encode()
            )
            for role in ("subject", "object")
        },
    }


def wire(value):
    """Serialize independently authored timestamps as the existing MCP UTC contract."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, list):
        return [wire(item) for item in value]
    return value


def product_oracle(selected, citations, cutoff, coverage):
    content = {
        "schema_version": 1,
        "kind": "reviewed_assertion_digest",
        "corpus_cutoff": cutoff,
        "items": sorted(citations, key=lambda row: row["assertion_id"]),
        "selected_documents": sorted(selected),
        "diversity": "not_assessed",
        "degraded": not bool(citations),
        "omission_reason": None if citations else "no_reviewed_assertions",
    }
    return {
        "briefing_id": sha(json.dumps(content, sort_keys=True).encode()),
        **content,
        "selection_coverage": coverage,
    }


def test_combined_public_states_and_opposing_attribution(
    databases, tmp_path, record_testsuite_property
):
    writer, reader, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    reviewer = Database(roles["reviewer"])
    expected, documents, citations = {}, {}, []
    for key, source, title, body, polarity in CORPUS:
        published = datetime(2025, 1, 1, tzinfo=UTC) if key == "stale" else None
        document = DocumentInput(
            source_id=source, external_id=key, title=title, text=body, published_at=published
        )
        raw = ("synthetic authored container: " + key).encode()
        identifier, snapshot, text_sha = identities(document, raw)
        assert writer.ingest(document, raw, store) == identifier
        proposal = {
            "subject": "Storage",
            "predicate": "affects",
            "object": "availability",
            "statement": body,
            "polarity": polarity,
            "quote": body,
        }
        # Only supply authored proposals. No runtime/model, provider or quality claim.
        generator = FixtureGenerator([proposal])
        job = intelligence.enqueue(writer, generator, identifier)
        result = intelligence.enrich_once(writer, store, generator)
        assert result["status"] == "proposed" and len(generator.calls) == 1
        reviewed = key != "pending"
        row = assertion_oracle(identifier, job, proposal, reviewed)
        if reviewed:
            intelligence.review(
                reviewer, row["assertion_id"], "accept", "fixture-reviewer", "Authored literal"
            )
            citations.append(
                {
                    name: row[name]
                    for name in (
                        "assertion_id",
                        "document_id",
                        "statement",
                        "polarity",
                        "quote",
                        "start_offset",
                        "end_offset",
                    )
                }
                | {"source_id": source, "snapshot_id": snapshot, "review": "accepted"}
            )
        expected[identifier] = row
        documents[key] = {
            "document_id": identifier,
            "snapshot_id": snapshot,
            "source_id": source,
            "title": title,
            "text": body,
            "published_at": published,
            "text_sha256": text_sha,
            "raw_sha256": sha(raw),
        }

    # Database-clock fixture offsets have a wide margin from the one-hour threshold.
    with writer.connect() as conn:
        anchor = conn.execute("SELECT statement_timestamp() AS t").fetchone()["t"]
        conn.execute("UPDATE ow.sources SET freshness_seconds=3600")
        stale = anchor - timedelta(days=2)
        recent = anchor - timedelta(seconds=10)
        attempt = anchor - timedelta(seconds=60)
        conn.execute(
            "UPDATE ow.sources SET last_attempt=%s,last_success=%s WHERE source_id=%s",
            (attempt, stale, "ret14-stale"),
        )
        conn.execute(
            "UPDATE ow.sources SET last_attempt=%s,last_success=%s WHERE source_id=%s",
            (recent, recent, "ret14-opposing"),
        )
    source_oracle = [
        {
            "source_id": source,
            "enabled": True,
            "last_attempt": tried,
            "last_success": succeeded,
            "last_error": None,
            "freshness": freshness,
        }
        for source, tried, succeeded, freshness in (
            ("ret14-copy", None, None, "unknown"),
            ("ret14-opposing", recent, recent, "fresh"),
            ("ret14-stale", attempt, stale, "stale"),
        )
    ]
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    assertion_rows = sorted(expected.values(), key=lambda row: row["assertion_id"])
    assert service.assertions()["results"] == assertion_rows
    assert reader.sources() == source_oracle
    assert documents["stale"]["text_sha256"] == documents["copy"]["text_sha256"]
    assert documents["stale"]["snapshot_id"] != documents["copy"]["snapshot_id"]
    assert documents["stale"]["document_id"] != documents["copy"]["document_id"]
    assert all(len(document["text"]) < 30 for document in documents.values())

    # Pending material is usable and intact, but cannot become a briefing fallback.
    selected = [document["document_id"] for document in documents.values()]
    combined = intelligence.create_briefing(writer, selected)
    product = product_oracle(
        selected,
        citations,
        combined["corpus_cutoff"],
        {
            "selected_documents": 4,
            "cited_documents": 3,
            "uncited_documents": 1,
            "distinct_source_ids": 3,
            "distinct_texts": 2,
            "assertions": 3,
        },
    )
    pending = intelligence.create_briefing(writer, [documents["pending"]["document_id"]])
    empty = product_oracle(
        [documents["pending"]["document_id"]],
        [],
        pending["corpus_cutoff"],
        {
            "selected_documents": 1,
            "cited_documents": 0,
            "uncited_documents": 1,
            "distinct_source_ids": 0,
            "distinct_texts": 0,
            "assertions": 0,
        },
    )
    assert combined["briefing_id"] == product["briefing_id"]
    assert pending["briefing_id"] == empty["briefing_id"]
    assert service.briefing(product["briefing_id"]) == product
    assert service.briefing(empty["briefing_id"]) == empty

    def check_document(value, authored):
        for field in (
            "document_id",
            "snapshot_id",
            "source_id",
            "title",
            "text",
            "published_at",
            "text_sha256",
        ):
            assert value[field] == authored[field]
        assert value["integrity"] == "verified"
        assert value["total_characters"] == len(authored["text"])
        assert "freshness" not in value  # Correlate source_status; invent no document clock.

    def check_evidence(value, authored):
        for field in ("snapshot_id", "source_id", "text_sha256", "raw_sha256"):
            assert value[field] == authored[field]
        assert value["integrity"] == "verified" and value["review"] == "unreviewed"

    def check_search(value):
        found = {row["document_id"]: row for row in value["results"]}
        assert set(found) == set(selected)
        for authored in documents.values():
            row = found[authored["document_id"]]
            for field in ("snapshot_id", "source_id", "title", "published_at"):
                assert row[field] == authored[field]
            assert row["excerpt"] == authored["text"] and not row["excerpt_truncated"]
        assert value["strategy"] == "lexical" and not value["degraded"]

    for authored in documents.values():
        check_document(service.document(authored["document_id"]), authored)
        check_evidence(service.evidence(authored["snapshot_id"]), authored)
    # Search serializes non-null publisher dates itself; null stays null.
    searched = service.search("Storage")
    for row in searched["results"]:
        if row["published_at"] is not None:
            row["published_at"] = datetime.fromisoformat(row["published_at"])
    check_search(searched)

    calls = []

    async def read_stdio():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-B", "-m", "osint_workbench.cli", "mcp"],
            env={"OW_READER_DSN": roles["reader"], "OW_EVIDENCE_ROOT": str(store.root)},
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
            await client.initialize()

            async def tool(name, arguments):
                calls.append(name)
                result = await client.call_tool(name, arguments)
                assert not result.is_error
                return json.loads(result.content[0].text)

            for authored in documents.values():
                check_document(
                    await tool("get_document", {"document_id": authored["document_id"]}),
                    wire(authored),
                )
                check_evidence(
                    await tool("get_evidence", {"snapshot_id": authored["snapshot_id"]}),
                    authored,
                )
            sources = await tool("list_sources", {})
            assert sources["results"] == wire(source_oracle)
            proposals = await tool("list_assertions", {})
            assert proposals["results"] == assertion_rows
            assert proposals["ontology_version"] == "assertion-proposals/2"
            assert proposals["entity_resolution"] == "not-performed"
            found = await tool("search_documents", {"query": "Storage"})
            # Search keeps its existing ISO publisher spelling; compare authored dates.
            for row in found["results"]:
                if row["published_at"] is not None:
                    row["published_at"] = datetime.fromisoformat(row["published_at"])
            check_search(found)
            for oracle in (product, empty):
                page = await tool("get_briefing", {"briefing_id": oracle["briefing_id"]})
                assert {key: page[key] for key in oracle} == oracle
                assert page["pagination"]["state"] == "complete"

    asyncio.run(read_stdio())
    # Rank, short text, copied hashes and source counts never promote proposal state.
    assert service.assertions()["results"] == assertion_rows
    record_testsuite_property(
        "ret14_combined_state",
        json.dumps(
            {
                "scope": "Authored workflow state/attribution, not model semantic quality",
                "documents": wire(documents),
                "assertions": assertion_rows,
                "source_status": wire(source_oracle),
                "combined_briefing": product,
                "pending_only_briefing": empty,
                "actual_stdio_tool_calls": calls,
                "actual_model_or_provider_calls": 0,
            },
            sort_keys=True,
        ),
    )
