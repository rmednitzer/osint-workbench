"""The documented rules of production search, through the installed reader login."""

import os

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from osint_workbench import database
from osint_workbench.contracts import DocumentInput
from osint_workbench.database import MIGRATIONS, Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from osint_workbench.vector_index import VectorIndex, migrate_retrieval
from tests.test_recovery import isolated, legacy_item

pytestmark = pytest.mark.integration

CVES = [f"CVE-2099-{n:04}" for n in range(1, 601)]
GHSA = "GHSA-2222-3333-4444"
LATE = "CVE-2099-7777"
BEHIND = "CVE-2099-8888"
# More words than one full-text index holds. Each is different, so none is capped.
FILLER = " ".join(f"w{n:07}x" for n in range(90_000))
ABSENT = (
    "CVE-2099-0601",
    "CVE-2099-060",
    "CVE-2099-00010",
    "CVE-2098-0001",
    "GHSA-2222-3333-4445",
)


def ingest(writer, store, key, text, title=None):
    document = DocumentInput(source_id="fixture", external_id=key, title=title or key, text=text)
    return writer.ingest(document, text.encode(), store)


def found(reader, query, **page):
    return [row["document_id"] for row in reader.search(query, **page)]


def test_identifiers_are_found_wherever_they_stand(databases, tmp_path):
    writer, reader, _ = databases
    reader.validate_reader()
    store = EvidenceStore(tmp_path / "objects")
    many = ingest(writer, store, "many", f"{' '.join(CVES)} {GHSA}")
    late = ingest(writer, store, "late", f"{FILLER[:200_000]} {LATE} {GHSA}")
    partial = ingest(writer, store, "partial", f"{FILLER} {BEHIND} tailword")
    titled = ingest(writer, store, "titled", "Nothing else.", "Note on CVE-2099-9999")
    assert reader.status()["partially_indexed_documents"] == 1

    for identifier in CVES:
        assert found(reader, identifier) == [many], identifier
    assert sorted(found(reader, GHSA)) == sorted([many, late])
    assert found(reader, LATE) == [late]
    assert found(reader, BEHIND) == [partial]
    assert found(reader, "CVE-2099-9999") == [titled]
    assert found(reader, "tailword") == []
    for identifier in ABSENT:
        assert found(reader, identifier) == [], identifier
    # An exclusion is exact too, also where words are not.
    assert partial not in found(reader, f"w0000001x -{BEHIND}")
    assert partial in found(reader, "w0000001x -tailword")


@pytest.mark.parametrize(
    "query,expected",
    [
        ("CVE-2099-0002", "plain lower title dashes url suffix"),
        ("cve-2099-0002", "plain lower title dashes url suffix"),
        ("CVE\u20112099\u20130002", "plain lower title dashes url suffix"),
        ('"CVE-2099-0002".', "plain lower title dashes url suffix"),
        ("(CVE-2099-0002),", "plain lower title dashes url suffix"),
        ("CVE-2099-00021", "longer"),
        ("GHSA-ABCD-2345-6789", "ghsa"),
        ("ghsa-abcd-2345-6789?", "ghsa"),
        ("GHSA-abcd-2345", "ghsa"),
        ("patch CVE-2099-0002", "plain"),
        ("patch, CVE-2099-0002;", "plain"),
        # Joined to a word without white space: the earlier phrase rules apply.
        ("patch,CVE-2099-0002", "plain"),
        ("CVE-2099-0002 -patch", "lower title dashes url suffix"),
        ("patch -CVE-2099-0002", "longer ghsa"),
        ('patch -"CVE-2099-0002"', "longer ghsa"),
        ("CVE-2099-00021 or ghsa-abcd-2345-6789", "longer ghsa"),
        ('"patch CVE-2099-0002"', "plain"),
        # Not one identifier: the earlier phrase rules apply.
        ("CVE-2099-0002-follow", "suffix"),
        ("cve-2099", "plain lower longer title suffix"),
        ("zero-day", "longer"),
    ],
)
def test_identifier_query_forms(databases, tmp_path, query, expected):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    texts = {
        "plain": "A patch CVE-2099-0002.",
        "lower": "see cve-2099-0002;",
        "longer": (
            "A patch CVE-2099-00021 is not a zero-day. aCVE-2099-0002 1CVE-2099-0002 CVE-2099-0002b"
        ),
        "title": "No identifier in the text. CVE-2099-000",
        "dashes": "Written as CVE\u20112099\u20110002 by an editor",
        "url": "https://advisories.invalid/CVE-2099-0002.html",
        "suffix": "see CVE-2099-0002-follow",
        "ghsa": "A patch for GHSA-abcd-2345-6789 (GHSA-abcd-2345-67890).",
    }
    names = {
        ingest(writer, store, key, text, "CVE-2099-0002" if key == "title" else None): key
        for key, text in texts.items()
    }
    assert sorted(names[i] for i in found(reader, query)) == sorted(expected.split())


def test_queries_without_an_identifier_are_parsed_as_before(databases):
    _, reader, _ = databases
    with reader.connect() as conn:
        for query in (
            "vendor patch",
            '"patch available" -vendor or beta',
            "zero-day host.example.invalid cve-2026 CVE-2026-12",
            "pre-CVE-2099-0002 x/CVE-2099-0002 CVE-2099-0002-x",
            "\u2011\u2013 owidentifier1",
            '"unclosed',
        ):
            row = conn.execute(
                "SELECT ow.search_query(%(q)s)::text AS new,"
                "websearch_to_tsquery('simple',%(q)s)::text AS old",
                {"q": query},
            ).fetchone()
            assert row["new"] == row["old"], query


HYPHENS = "\u2010\u2011\u2012\u2013\u2212"


def test_characters_around_an_identifier_keep_it_positive(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    # Behind every word position, so that only an identifier term finds it.
    with_it = ingest(writer, store, "with", f"{FILLER[:200_000]} patch CVE-2099-0002.")
    ingest(writer, store, "without", "A patch 1CVE-2099-0002 only.")
    # A hyphen as typed by an editor in front or behind is punctuation, never a negation.
    queries = [f"patch {mark}CVE-2099-0002" for mark in HYPHENS]
    queries += [f"patch CVE-2099-0002{mark}" for mark in HYPHENS]
    queries += [f"CVE{mark}2099{mark}0002" for mark in HYPHENS]
    queries += [f"patch {mark}CVE-2099-0002" for mark in ".,:;!?(){}<>[]'"]
    queries += [f"patch CVE-2099-0002{mark}" for mark in ".,:;!?(){}<>[]'-"]
    for query in queries:
        assert found(reader, query) == [with_it], ascii(query)


def test_other_white_space_bounds_an_identifier_term(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    # The identifier stands behind every word position.
    late = ingest(writer, store, "late", f"{FILLER[:200_000]} patch {LATE}")
    spaces = "\f\v\xa0\u1680\u2028\u2029\u202f\u205f\u3000"
    spaces += "".join(map(chr, range(0x2000, 0x200B)))
    for space in spaces:
        for query in (f"{space}{LATE}", f"{LATE}{space}", f"patch{space}{LATE}"):
            assert found(reader, query) == [late], ascii(query)


def test_a_word_of_the_query_is_never_replaced(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    plain = ingest(writer, store, "plain", "CVE-2099-0002")
    word = ingest(writer, store, "word", "CVE-2099-0002 owidentifier1 owidentifierx1")
    assert found(reader, "CVE-2099-0002 owidentifier1") == [word]
    assert found(reader, "CVE-2099-0002 OWIDENTIFIER1 owidentifierx1") == [word]
    assert found(reader, "CVE-2099-0002 -owidentifier1") == [plain]


def test_identifier_results_have_a_stable_order_across_pages(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    # A phrase ranks a document with positions above one without.
    ranked = ingest(writer, store, "ranked", f"{LATE} {LATE}")
    unranked = sorted(
        ingest(writer, store, f"late-{n}", f"{FILLER[:200_000]} {LATE}") for n in range(3)
    )
    expected = [ranked, *unranked]
    assert found(reader, LATE) == expected
    pages = [found(reader, LATE, limit=1, offset=n) for n in range(5)]
    assert pages == [[i] for i in expected] + [[]]


@pytest.mark.parametrize(
    "query,matches,misses",
    [
        ("vendor patch", "patch by a vendor", "vendor only"),
        ('"patch available"', "A patch, available", "available patch is available"),
        ("patch zero or beta", "beta", "patch alone"),
        ("patch zero or beta", "zero patch", "zero alone"),
        ("patch -vendor", "patch", "vendor patch"),
        ("-vendor", "anything", "vendor"),
        ("report", "Report", "reports reporting"),
        ("how is it patched", "it is patched, how", "how is it fixed"),
        ("patch and beta", "beta and patch", "beta patch"),
        ("patch*", "patch", "patches"),
        ("Sicherheit", "Sicherheit", "Sicherheitslücke"),
        ("Häuser", "häuser", "Häusern Haeuser Hauser"),
        ("straße", "Straße", "strasse"),
        ("café", "Café", "cafe"),
        ("café", "caf\u00e9", "cafe\u0301"),
        ("cve", "CVE-2099-1234", "cvss"),
        ("1234", "number 1234", "CVE-2099-1234"),
        ("cve 2099 1234", "cve 2099 1234", "CVE-2099-1234"),
        ("zero-day", "zero-day", "zeroday"),
        ("day", "zero-day", "zeroday"),
        ("zero day", "zero-day", "zeroday"),
        ("host.example.invalid", "see host.example.invalid", "example.invalid example"),
    ],
)
def test_documented_lexical_rule(databases, tmp_path, query, matches, misses):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    expected = ingest(writer, store, "a", matches, "a")
    ingest(writer, store, "b", misses, "b")
    assert found(reader, query) == [expected]


def test_identifiers_of_the_longest_form_are_bounded_and_marked(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    longest = [f"CVE-2099-{n:019}" for n in range(30_000)]
    # A repeated identifier counts once. The writer inserts under the statement timeout of
    # the application, with the maintenance of the index.
    full = ingest(writer, store, "full", " ".join([longest[0]] * 100 + longest))
    assert reader.status()["partially_indexed_documents"] == 1  # The words do not fit.
    assert found(reader, longest[-1]) == [full]
    over = " ".join([*longest, f"CVE-2099-{30_000:019}"])
    ingest(writer, store, "over", over)
    assert len(found(reader, longest[-1])) == 2
    assert found(reader, f"CVE-2099-{30_000:019}") == []
    # Only the bound marks a text whose words all fit.
    short = " ".join(f"CVE-2099-{n:04}" for n in range(1, 30_002))
    ingest(writer, store, "short", short)
    assert reader.status()["partially_indexed_documents"] == 3


def test_documented_position_limits(databases, tmp_path):
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    late = ingest(writer, store, "late", f"{FILLER[:200_000]} zero-day {LATE} singleword")
    often = ingest(writer, store, "often", " ".join(f"item-{n}" for n in range(300)))
    assert found(reader, "singleword") == found(reader, "zero day singleword") == [late]
    # Phrases and hyphenated words that are no identifier need positions.
    assert found(reader, "zero-day") == found(reader, '"zero day"') == []
    assert found(reader, f'"singleword {LATE}"') == []
    assert found(reader, f'"{LATE} singleword"') == []
    assert found(reader, "item-254") == [often]
    assert found(reader, "item-255") == []
    assert found(reader, "item") == [often]


def test_hybrid_lexical_candidates_find_identifiers(databases, encoder_bundle, tmp_path):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("pgvector profile unavailable; not verified")
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    ingest(writer, store, "seed", "storage disk")
    index = VectorIndex(writer, encoder_bundle)
    index.activate(index.build(store)["generation_id"])
    many = ingest(writer, store, "many", " ".join(CVES))
    late = ingest(writer, store, "late", f"{FILLER[:200_000]} {LATE}")
    partial = ingest(writer, store, "partial", f"{FILLER} {BEHIND}")
    service = ReadService(reader, EvidenceStore(store.root, read_only=True), encoder=encoder_bundle)

    def lexical(query):
        # The fixture encoder knows "patch" and no identifier. No document has the word.
        rows = service.search(f"{query} or patch")["results"]
        return [row["document_id"] for row in rows if row["lexical_rank"] is not None]

    # The candidates are the statement of the direct search, which the test above asks
    # for each identifier.
    for identifier in (CVES[0], CVES[255], CVES[-1]):
        assert lexical(identifier) == [many], identifier
    assert lexical(LATE) == [late]
    assert lexical(BEHIND) == [partial]
    for identifier in ABSENT:
        assert lexical(identifier) == [], identifier


def test_token_budget_refusals(databases, encoder_bundle, reranker_bundle, tmp_path):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("pgvector profile unavailable; not verified")
    writer, reader, _ = databases
    store = EvidenceStore(tmp_path / "objects")
    ingest(writer, store, "short", "storage disk")
    index = VectorIndex(writer, encoder_bundle)
    index.activate(index.build(store)["generation_id"])
    evidence = EvidenceStore(store.root, read_only=True)
    plain = ReadService(reader, evidence, encoder=encoder_bundle)
    reranked = ReadService(reader, evidence, encoder=encoder_bundle, reranker=reranker_bundle)
    # The fixture encoder takes 16 tokens and the reranker 32, special tokens included.
    with pytest.raises(WorkbenchError, match="^ENCODER_INPUT_TOO_LONG$"):
        plain.search("disk " * 15)
    assert reranked.search("disk")["results"]
    ingest(writer, store, "long", "disk " * 40)
    with pytest.raises(WorkbenchError, match="^RERANK_INPUT_TOO_LONG$"):
        reranked.search("disk")
    assert len(plain.search("disk")["results"]) == 2


@pytest.mark.parametrize("retrieval", [False, True])
def test_an_upgrade_adds_the_identifiers_of_stored_documents(
    roles, tmp_path, monkeypatch, retrieval
):
    if retrieval and os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("pgvector profile unavailable; not verified")
    with isolated(roles, retrieval=False) as target:
        with psycopg.connect(target["admin"]) as conn:
            conn.execute("DROP SCHEMA ow_capacity, ow CASCADE")
        with monkeypatch.context() as old:
            old.setattr(database, "MIGRATIONS", MIGRATIONS[:15])
            migrate(target["admin"])
            if retrieval:
                migrate_retrieval(target["admin"])
        writer, reader = Database(target["writer"]), Database(target["reader"])
        store = EvidenceStore(tmp_path / "objects")
        legacy_item(target, "late")
        document = ingest(writer, store, "late", f"{FILLER} {BEHIND}")
        state = (
            "SELECT max(version),to_regprocedure('ow.search_query(text)') IS NULL "
            "FROM ow.migrations"
        )
        # An upgrade that stops at the rewrite leaves nothing behind.
        with psycopg.connect(target["admin"]) as holder:
            holder.execute("LOCK TABLE ow.documents IN ACCESS SHARE MODE")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                migrate(make_conninfo(target["admin"], options="-c lock_timeout=500"))
        with psycopg.connect(target["admin"]) as conn:
            assert conn.execute(state).fetchone() == (15, True)
        migrate(target["admin"])
        with psycopg.connect(target["admin"]) as conn:
            assert conn.execute(state).fetchone() == (database.SCHEMA_VERSION, False)
        reader.validate_reader()
        assert found(reader, BEHIND) == [document]
