import time
from datetime import datetime

import pytest
from pydantic import ValidationError

from osint_workbench.collection import feed_documents
from osint_workbench.contracts import DocumentInput, SourceConfig
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.fetch import public_addresses, resolve, validate_url
from osint_workbench.retrieval import EmbeddingSpace, reciprocal_rank_fusion
from osint_workbench.text import chunks, evidence_span, html_text, numbers_quoted


def test_config_empty_and_strict():
    assert SourceConfig.model_validate_json('{"sources":[]}').sources == []
    with pytest.raises(ValidationError):
        SourceConfig.model_validate_json('{"sources":[],"run_shell":true}')
    with pytest.raises(ValidationError):
        SourceConfig.model_validate_json(
            '{"sources":[{"source_id":"x","url":"a"},{"source_id":"x","url":"b"}]}'
        )


def test_reject_naive_timestamp():
    with pytest.raises(ValidationError):
        DocumentInput(
            source_id="fixture",
            external_id="one",
            title="One",
            text="Text",
            published_at=datetime(2026, 1, 1),
        )


@pytest.mark.parametrize(
    ("text", "quote", "literal"),
    [
        ("Straße ABC", "abc", "ABC"),
        ("Die Straße endet.", "STRASSE", "Straße"),
        ("Alpha\n beta", "alpha beta", "Alpha\n beta"),
        ("İstanbul", "i\u0307stanbul", "İstanbul"),
    ],
)
def test_coordinate_preserving_evidence(text, quote, literal):
    start, end, actual = evidence_span(text, quote)
    assert text[start:end] == actual == literal


def test_evidence_rejects_partial_expansion_and_fabrication():
    for quote in ["s", "invented"]:
        with pytest.raises(WorkbenchError):
            evidence_span("ß", quote)


def test_html_is_text_not_an_injection_guarantee():
    value = html_text(
        "<p>Visible instructions remain data.</p><script>execute()</script><p>End</p>"
    )
    assert "Visible instructions" in value and "execute()" not in value and "End" in value


def test_chunks_cover_original_and_are_not_token_claims():
    text = "x" * 103
    parts = chunks(text, size=40, overlap=5)
    assert parts[-1]["end"] == len(text)
    assert all(text[p["start"] : p["end"]] == p["text"] for p in parts)
    assert parts[0]["chunker"] == "characters/1"


def test_immutable_evidence_and_tampering(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    sha = store.put(b"fixture evidence")
    assert store.put(b"fixture evidence") == sha
    assert store.get(sha) == b"fixture evidence"
    (tmp_path / "objects" / sha[:2] / sha).write_bytes(b"altered")
    with pytest.raises(WorkbenchError, match="INTEGRITY"):
        store.get(sha)
    with pytest.raises(WorkbenchError, match="INTEGRITY"):
        store.put(b"fixture evidence")


def test_readonly_and_symlink_boundary(tmp_path):
    root = tmp_path / "objects"
    store = EvidenceStore(root)
    sha = store.put(b"a")
    reader = EvidenceStore(root, read_only=True)
    with pytest.raises(WorkbenchError, match="READ_ONLY"):
        reader.put(b"b")
    target = root / sha[:2] / sha
    target.unlink()
    secret = tmp_path / "outside"
    secret.write_bytes(b"a")
    target.symlink_to(secret)
    with pytest.raises(WorkbenchError, match="UNAVAILABLE"):
        reader.get(sha)
    with pytest.raises(WorkbenchError, match="INVALID_DIGEST"):
        reader.get("../outside")


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "0.0.0.0",
        "::1",
        "fc00::1",
        "::ffff:127.0.0.1",
        "224.0.0.1",
        "192.0.2.1",
    ],
)
def test_prohibited_addresses(address):
    with pytest.raises(WorkbenchError, match="BLOCKED"):
        public_addresses([address])


def test_entire_dns_answer_validated():
    with pytest.raises(WorkbenchError, match="BLOCKED"):
        public_addresses(["8.8.8.8", "127.0.0.1"])


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.invalid",
        "https://example.invalid:22/",
        "https://example.invalid/#fragment",
        "https://example.invalid/\nheader",
    ],
)
def test_bad_urls(url):
    with pytest.raises(WorkbenchError):
        validate_url(url)


def test_real_resolver_rejects_loopback():
    with pytest.raises(WorkbenchError, match="BLOCKED"):
        resolve("127.0.0.1", 80, time.monotonic() + 5)


def test_embedding_identity_and_numeric_validation():
    space = EmbeddingSpace(
        model_revision="fixture-model-rev",
        tokenizer_revision="fixture-tokenizer-rev",
        query_template="query: {}",
        document_template="passage: {}",
        pooling="mean",
        dimensions=2,
        normalized=True,
        metric="cosine",
        precision="float32",
    )
    space.validate_vector([1.0, 0.0])
    assert space.fingerprint() != space.model_copy(update={"query_template": "{}"}).fingerprint()
    for vector in [[1.0], [float("nan"), 0.0], [0.0, 0.0], [True, 0.0]]:
        with pytest.raises(WorkbenchError):
            space.validate_vector(vector)


def test_fusion_has_explicit_ranks_and_stable_ties():
    result = reciprocal_rank_fusion([["a", "b"], ["b", "a"]])
    assert [r["id"] for r in result] == ["a", "b"]
    assert result[0]["rrf_score"] == pytest.approx(1 / 61 + 1 / 62)
    with pytest.raises(WorkbenchError):
        reciprocal_rank_fusion([["a", "a"]])


def test_feed_parser_preserves_evidence_and_rejects_unknown_format():
    raw = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Synthetic</title>
    <link>https://example.invalid/</link><description>Fixture</description><item>
    <guid>fixture-1</guid><title>Storage update</title>
    <description>Persistent evidence.</description>
    <pubDate>Sat, 17 Oct 2026 08:00:00 GMT</pubDate></item></channel></rss>"""
    docs = feed_documents(raw, "fixture")
    assert len(docs) == 1 and docs[0].text == "Persistent evidence."
    assert docs[0].published_at.utcoffset().total_seconds() == 0
    with pytest.raises(WorkbenchError, match="PARSE"):
        feed_documents(b"<html>Not a feed</html>", "fixture")


def test_disposable_parser_rejects_bad_items_and_entities():
    missing_body = b"""<rss version="2.0"><channel><item><guid>one</guid>
    <title>No evidence</title></item></channel></rss>"""
    with pytest.raises(WorkbenchError, match="FEED_INVALID_ENTRY"):
        feed_documents(missing_body, "fixture")
    hostile = b"""<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY leak SYSTEM
    "file:///nonexistent-synthetic-evidence">]><rss version="2.0"><channel>
    <item><guid>one</guid><title>Untrusted</title><description>&leak;</description>
    </item></channel></rss>"""
    with pytest.raises(WorkbenchError):
        feed_documents(hostile, "fixture")


def test_feed_source_identity_matches_configuration_contract():
    raw = b'<rss version="2.0"><channel/></rss>'
    assert feed_documents(raw, "Synthetic_Source-01") == []


@pytest.mark.parametrize(
    ("quote", "value", "expected"),
    [
        ("fixed in 1.2.3.", "Version 1.2.3, now", True),
        ("no number here", "A claim without one", True),
        ("affects cve-2026-12345", "CVE-2026-12345's effect", True),
        ("affects CVE\u20112026\u201112345", "CVE-2026-12345", True),
        ("version \uff11.\uff12 only", "1.2", True),
        ("STRASSE-7", "Straße-7", True),
        ("nginx/1.25 (stable)", "nginx 1.25", True),
        ("10.0.0.1:443 and 2001:db8::1", "2001:DB8::1", True),
        ("CVE\u20132026\u201312345", "CVE-2026-12345", True),
        ("versions 1.2\u20131.4", "1.4", True),
        ("CVE-2026-1234\u00b9 affects", "CVE-2026-1234", True),
        ("an area of 10 m\u00b2", "10 m\u00b2", True),
        ("build 1.2+45", "1.2+45", True),
        # A longer or shorter identifier is another one.
        ("build 1.2+45", "1.2", False),
        ("at 10:45", "45", False),
        ("fixed in 1.2.3", "1.2", False),
        ("fixed in 1.2", "1.2.3", False),
        ("fixed in 1.2.3-rc1", "1.2.3", False),
        ("fixed in 1.2.3~rc1", "1.2.3", False),
        ("affects CVE-2026-12345", "CVE-2026-1234", False),
        ("affects CVE-2026-12345", "2026-12345", False),
        ("2001:db8::1", "2001:db8::2", False),
        ("2001:db8::1", "1", False),
        ("costs 1,000 units", "1", False),
        ("costs 1'000 units", "1", False),
        ("on 1 host", "::1", False),
        ("In 2025 we saw 1234 attacks by CVE", "CVE\u20132025\u20131234", False),
        # A footnote mark, power or fraction is not part of the number beside it.
        ("CVE-2026-1234\u00b9 affects", "CVE-2026-12341", False),
        ("10\u00b2 hosts", "102", False),
        ("see \u00b92026", "12026", False),
        ("4\u00bd days", "41", False),
        # The parts of a date in another order are another date.
        ("due 03/04/2027", "04/03/2027", False),
        ("due 3 January 2027", "2027-01-03", False),
        # An invisible character does not hide an invented number.
        ("99 of them", "99\u200b99", False),
        ("99 of them", "99\u034f99", False),
        ("99 of them", "99\ufe0f99", False),
        ("99 of them", "99\u030199", False),
        ("a 99", "a\u034f99", False),
        ("in 2026\n7 items", "20267", False),
        ("cafe\u0301-7", "caf\u00e9-7", True),
        # Case folding needs NFKC before it and after it.
        ("\U0001d400-7", "a-7", True),
        ("\u01f07 units", "7", False),
        ("99 of them", "99\x0199", False),
        ("\u0661\u0662 units", "\u0661\u0663", False),
    ],
)
def test_numbers_of_a_claim_must_be_whole_tokens_of_its_quotation(quote, value, expected):
    text = f"Before {quote} after"
    start = text.index(quote)
    assert numbers_quoted(text, start, start + len(quote), ["plain", value]) is expected


@pytest.mark.parametrize("cut", ["CVE-2026-1234", "2026-12345", "026-1234"])
def test_a_quotation_cut_inside_an_identifier_does_not_hold_its_part(cut):
    text = "It affects CVE-2026-12345."
    start = text.index(cut)
    assert not numbers_quoted(text, start, start + len(cut), [cut])
    # The same text as a whole token after or before the quotation does not count.
    for text in (f"CVE-2026-12345;{cut}.", f"{cut};CVE-2026-12345."):
        start = text.index(cut, 0 if text.startswith("CVE-2026-12345") else len(cut))
        assert not numbers_quoted(text, start, start + len(cut), [cut])
    # The same text as a whole token elsewhere in the quotation counts.
    both = f"{cut} and CVE-2026-12345"
    assert numbers_quoted(both, 0, len(both) - 1, [cut])


def test_numbers_elsewhere_in_the_source_are_not_quoted():
    text = "Version 4.3 is safe. It is fixed in 1.2 only. Version 4.4 is safe."
    quote = "It is fixed in 1.2 only."
    start = text.index(quote)
    for value, expected in (("1.2", True), ("4.3", False), ("4.4", False)):
        assert numbers_quoted(text, start, start + len(quote), [value]) is expected
    # Also without a space between them.
    assert not numbers_quoted("4.2;4.3", 0, 3, ["4.3"])


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("Affects CVE-2026-12345. Also affects CVE-2026-1234.", "affects CVE-2026-1234", 29),
        ("Fixed in version 1.2.3. Still open: version 1.2 only.", "version 1.2", 36),
        ("See X-2026-1 and 2026-1.", "2026-1", 17),
        ("There are 1,000 servers and 1 affected host.", "1", 28),
        ("There are 2,001 servers and 001 is one.", "001", 28),
        ("From 2001:db8::1 to 2001:db8 only.", "2001:db8", 20),
        ("Between ::1 and 1 host.", "1", 16),
        # Without a whole occurrence the first one is still located.
        ("prefix-abc and abcdef", "abc", 7),
    ],
)
def test_a_quotation_prefers_an_occurrence_with_whole_identifiers(text, quote, expected):
    start, end, literal = evidence_span(text, quote)
    assert (start, literal.casefold()) == (expected, quote.casefold())
    assert text[start:end] == literal
