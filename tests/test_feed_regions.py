"""Feed-only region recovery through the actual sanitizer and isolated child."""

import pytest

from osint_workbench import collection
from osint_workbench.collection import feed_documents
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.feed_parser import MAX_FEED
from osint_workbench.text import digest
from tests.test_feed_extraction import GOOD, atom, item, pairs, rss
from tests.test_scheduled_collection import ResponseWire, due, install, source


@pytest.mark.parametrize("tag", ["template", "iframe", "object"])
def test_balanced_regions_are_removed_without_losing_visible_identifiers(tag):
    raw = rss(item("a", "T", f"CVE<{tag}>hidden CVE-2099-9999</{tag}>-2099-0001"))
    (document,) = feed_documents(raw, "fixture")
    assert document.text == "CVE-2099-0001"


@pytest.mark.parametrize(
    "markup,expected",
    [
        ("A<template>hide<iframe>hide<object>hide</object></iframe></template>B", "AB"),
        ("A<template>one<template>two</template>three</template>B", "AB"),
        ("A<template>visible CVE-2099-0001", "Avisible CVE-2099-0001"),
        ("A<iframe>one<object>hidden</object>two", "Aonetwo"),
        ("A<object>one<template>two</object>three</template>B", "AonetwothreeB"),
        ("A<template>one<object>hidden</object>two</iframe>three", "Aonetwothree"),
        ("A</iframe>B<object/>C<template/>D<iframe/>E", "ABCDE"),
    ],
    ids=["nested", "same-tag", "unclosed", "unclosed-outer", "crossed", "wrong-end", "empty"],
)
def test_only_proper_pairs_hide_text_and_malformed_targets_preserve_the_tail(markup, expected):
    (document,) = feed_documents(rss(item("a", "T", markup)), "fixture")
    assert document.text == expected


def test_comments_attributes_and_escaped_literal_markup_do_not_create_regions():
    markup = (
        "A<span title='<template>attribute CVE-2099-9999'>visible</span>"
        "<!-- <object>comment CVE-2099-9998</object> -->B"
        "<template title='</template>'>hidden</template>C "
        "&lt;object&gt;literal CVE-2099-0001&lt;/object&gt; &#x26; tail"
    )
    (document,) = feed_documents(rss(item("a", "T", markup)), "fixture")
    assert document.text == "AvisibleBC <object>literal CVE-2099-0001</object> & tail"


def test_incomplete_tag_keeps_the_prior_normalization():
    (document,) = feed_documents(rss(item("a", "T", "A<iframe visible tail")), "fixture")
    assert document.text == "A"


@pytest.mark.parametrize("reference", ["&notin after", "&notin=1 after"])
def test_ordinary_title_references_keep_their_exact_prior_spelling_rules(reference):
    raw = rss(item("a", "Visible " + reference, "A<template>hidden</template>B"))
    (document,) = feed_documents(raw, "fixture")
    assert document.title == "Visible ¬in" + reference.removeprefix("&notin")
    assert document.text == "AB"


def test_target_offsets_preserve_unicode_lines_and_quoted_tag_delimiters():
    markup = (
        "Ä&#13;prefix&#x2028;before\n<template title='x>y'>\nhide</template>"
        "\nafter <object>\nhide</object>tail"
    )
    (document,) = feed_documents(rss(item("a", "T", markup)), "fixture")
    assert document.text == "Ä\nprefix\nbefore\nafter tail"


def test_title_first_content_and_summary_fallback_share_the_region_policy():
    raw = atom(
        '<id>first</id><title type="html">Visible&lt;template&gt;hidden&lt;/template&gt;'
        " title</title>"
        '<content type="html">&lt;object&gt;hidden&lt;/object&gt;</content>'
        '<summary type="html">Summary&lt;iframe&gt;hidden&lt;/iframe&gt; evidence</summary>',
        "<id>content</id><title>T</title>"
        '<content type="html">Content&lt;template&gt;hidden&lt;/template&gt; wins</content>'
        '<content type="html">Ignored second content</content><summary>Ignored summary</summary>',
        "<id>headline</id><title>Only headline</title>"
        '<content type="html">&lt;template&gt;hidden&lt;/template&gt;</content>',
    )
    assert pairs(feed_documents(raw, "fixture")) == [
        ("first", "Visible title", "Summary evidence"),
        ("content", "T", "Content wins"),
        ("headline", "Only headline", "Only headline"),
    ]
    assert pairs(
        feed_documents(
            rss(GOOD, item("hidden-title", "<object>hidden</object>", "Body")), "fixture"
        )
    )[-1] == ("hidden-title", "[no title]", "Body")


def test_many_nested_regions_and_unclosed_targets_fit_the_existing_child_limits():
    depth = 5_000
    raw = rss(
        item("closed", "T", "A" + "<template>" * depth + "hidden" + "</template>" * depth + "B"),
        item("open", "T", "A" + "<iframe>" * depth + "visible CVE-2099-0001"),
    )
    assert [document.text for document in feed_documents(raw, "fixture")] == [
        "AB",
        "Avisible CVE-2099-0001",
    ]
    with pytest.raises(WorkbenchError, match="^SOURCE_TOO_LARGE$"):
        feed_documents(b"x" * (MAX_FEED + 1), "fixture")


@pytest.mark.integration
def test_feed_label_upgrade_resets_state_and_versions_only_changed_items(
    databases, tmp_path, monkeypatch
):
    writer, reader, roles = databases
    collector = Database(roles["collector"])
    store = EvidenceStore(tmp_path / "objects")
    configured = source()
    raw = rss(
        item("same", "Same", "Plain."),
        item("changed", "Changed", "A<template>hidden CVE-2099-9999</template>B"),
    )
    headers = [(b"etag", b'"synthetic-v1"')]
    install(monkeypatch, ResponseWire(body=raw, headers=headers))
    # Seed the known label-3 representation. Only this historical fixture is
    # authored; the new collector below uses its real isolated parser child.
    with monkeypatch.context() as old:
        old.setattr(collection, "extractor", lambda _: "feedparser-html/3")
        old.setitem(collection.PREVIOUS_EXTRACTORS, "feedparser-html/3", ("feedparser-html/2",))
        current_parse = collection.feed_documents

        def historical(*args):
            same, changed = current_parse(*args)
            return [same, changed.model_copy(update={"text": "Ahidden CVE-2099-9999B"})]

        old.setattr(collection, "feed_documents", historical)
        before = collection.collect(configured, collector, store, due_only=True)["document_ids"]
    with writer.connect() as conn:
        conn.execute(
            "UPDATE ow.collection_state SET api_cursor='legacy',api_profile_sha256=%s,"
            "api_page=2,api_seen_cursors='[\"legacy\"]' WHERE source_id=%s",
            ("0" * 64, configured.source_id),
        )
    unsolicited = ResponseWire(304, b"")
    install(monkeypatch, unsolicited)
    failed = collection.collect_due([configured], collector, store)["results"][0]
    assert failed["status"] == "failed" and failed["error"] == "UNSOLICITED_NOT_MODIFIED"
    assert b"if-none-match" not in dict(unsolicited.request.headers)
    with writer.connect() as conn:
        state = conn.execute(
            "SELECT resource_sha256,etag,raw_sha256,api_cursor,api_profile_sha256,"
            "api_page,api_seen_cursors FROM ow.collection_state WHERE source_id=%s",
            (configured.source_id,),
        ).fetchone()
    assert state == {
        "resource_sha256": collection.resource_identity(configured),
        "etag": None,
        "raw_sha256": None,
        "api_cursor": None,
        "api_profile_sha256": None,
        "api_page": 0,
        "api_seen_cursors": [],
    }
    # Simulate the next due tick after the recorded failure delay, not a bypass
    # of a real publisher's Retry-After or an operational scheduling change.
    due(writer)
    full = ResponseWire(body=raw, headers=headers)
    install(monkeypatch, full)
    after = collection.collect_due([configured], collector, store)["results"][0]
    assert b"if-none-match" not in dict(full.request.headers)
    assert after["document_ids"][0] == before[0] and after["document_ids"][1] != before[1]
    assert reader.document(before[1])["full_body"] == "Ahidden CVE-2099-9999B"
    assert reader.document(after["document_ids"][1])["full_body"] == "AB"
    assert reader.search("CVE-2099-9999") == []
    with writer.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM ow.documents").fetchone()["n"] == 3
        assert conn.execute("SELECT count(*) AS n FROM ow.jobs").fetchone()["n"] == 3
    assert store.get(digest(raw)) == raw
    due(writer)
    unchanged = ResponseWire(304, b"", headers)
    install(monkeypatch, unchanged)

    def forbidden(*args):
        raise AssertionError("A valid 304 must not reparse or reversion cached raw bytes")

    monkeypatch.setattr(collection, "feed_documents", forbidden)
    result = collection.collect_due([configured], collector, store)["results"][0]
    assert result["status"] == "not_modified" and result["documents"] == 0
    assert dict(unchanged.request.headers)[b"if-none-match"] == b'"synthetic-v1"'
