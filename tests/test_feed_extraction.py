"""Entries without a title or a text, and line breaks at block elements."""

from html import escape

import psycopg
import pytest

from osint_workbench import collection
from osint_workbench import intelligence as intel
from osint_workbench.collection import collect, feed_documents, html_documents
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.html_parser import parse
from osint_workbench.text import html_text
from tests import test_html_acquisition
from tests.test_intelligence import FixtureGenerator, claim
from tests.test_scheduled_collection import ResponseWire, due, install, source


def rss(*items):
    rows = "".join(f"<item>{item}</item>" for item in items)
    return f'<rss version="2.0"><channel><title>S</title>{rows}</channel></rss>'.encode()


def atom(*entries):
    rows = "".join(f"<entry>{entry}</entry>" for entry in entries)
    return f'<feed version="0.3"><title>S</title>{rows}</feed>'.encode()


def item(identity=None, title=None, text=None):
    """One RSS item. None leaves the element out, and the text may hold markup."""
    parts = (("guid", identity), ("title", title), ("description", text))
    return "".join(f"<{tag}>{escape(value)}</{tag}>" for tag, value in parts if value is not None)


GOOD = item("good", "Good", "Fine evidence.")
IMAGE = '<img src="http://example.invalid/a.png" alt="Picture">'


def pairs(documents):
    return [d and (d.external_id, d.title, d.text) for d in documents]


def test_repeated_feed_identity_uses_admitted_fields_and_link_fallback():
    link = '<link href="https://feed.invalid/story"/>'
    entry = f"<title>Title</title><content>Text</content>{link}"
    # A bare link has the same identity but neither a title nor text.
    assert pairs(feed_documents(atom(entry, link, entry, link), "fixture")) == [
        ("https://feed.invalid/story", "Title", "Text"),
        None,
        None,
    ]
    dated = entry + "<published>2026-01-02T03:04:05Z</published>"
    with pytest.raises(WorkbenchError, match="^FEED_CONFLICTING_IDENTITY$"):
        feed_documents(atom(entry, dated), "fixture")


def test_each_missing_field_is_stored_or_refused_by_its_rule():
    documents = feed_documents(
        rss(
            GOOD,
            item("no-title", text="Only a description."),
            item("no-text", "Only a headline"),
            item("image", "Image headline", IMAGE),
            item(title="Nothing identifies this", text="Text"),
            item("empty"),
            item("image-only", text=IMAGE),
        ),
        "fixture",
    )
    assert pairs(documents) == [
        ("good", "Good", "Fine evidence."),
        ("no-title", "[no title]", "Only a description."),
        ("no-text", "Only a headline", "Only a headline"),
        ("image", "Image headline", "Image headline"),
        None,
        None,
        None,
    ]
    link = '<link href="http://example.invalid/a"/>'
    long = "w" * 2500
    documents = feed_documents(
        atom(
            "<id>full</id><title>Full</title><content>Body</content>",
            f"<title>{long}</title>{link}",
            f'<id>picture</id><title>P</title><content type="html">{escape(IMAGE)}</content>'
            "<summary>The summary says it.</summary>",
        ),
        "fixture",
    )
    assert pairs(documents) == [
        ("full", "Full", "Body"),
        # The title limit cuts the title only. The text keeps the whole headline.
        ("http://example.invalid/a", long[:2000], long),
        ("picture", "P", "The summary says it."),
    ]


@pytest.mark.parametrize(
    "raw",
    [
        rss(item("a", text="One"), item("b", text="Two")),
        atom("<id>a</id><title>One</title>", "<id>b</id><title>Two</title>"),
        rss(item(title="One", text="One"), item(title="Two", text="Two")),
        rss(item("a", "One", IMAGE), item("b", "Two", IMAGE)),
        # No field is missing everywhere, but nothing can be stored.
        rss(item(title="T", text="Body"), item("b")),
        rss(item("a", "Only a headline")),
    ],
    ids=["no-title", "no-text", "no-identity", "images", "nothing-offered", "one-headline"],
)
def test_feed_that_lacks_a_field_everywhere_still_fails(raw):
    with pytest.raises(WorkbenchError, match="^FEED_INVALID_ENTRY$"):
        feed_documents(raw, "fixture")


def test_a_refused_entry_counts_for_the_fields_that_the_feed_has():
    documents = feed_documents(rss(item("a", "Headline"), item(text="Body")), "fixture")
    assert pairs(documents) == [("a", "Headline", "Headline"), None]


VOID = {"br", "hr"}
# Display block, list item, table caption, row and cell, and br in the HTML standard.
BLOCKS = """address article aside blockquote body br caption center dd details dialog dir div
dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr html legend
li listing main menu nav ol optgroup option p plaintext pre search section summary table
tbody td tfoot th thead tr ul xmp""".split()


def test_every_block_element_separates_words_in_both_extractors():
    # The feed path includes the sanitizer of feedparser, which removes unknown tags. It
    # also removes the obsolete xmp and plaintext, see the next test.
    tags = [tag for tag in BLOCKS if tag not in {"plaintext", "xmp"}]
    markup = {tag: f"x<{tag}>CVE-2099-0001" + ("" if tag in VOID else f"</{tag}>y") for tag in tags}
    documents = feed_documents(rss(*(item(tag, tag, markup[tag]) for tag in tags)), "fixture")
    for document in documents:
        expected = "x\nCVE-2099-0001" + ("" if document.external_id in VOID else "\ny")
        assert document.text == expected, document.external_id
    for tag in BLOCKS:
        if tag in {"body", "plaintext"}:
            continue
        body = f"x<{tag}>CVE-2099-0001" + ("" if tag in VOID else f"</{tag}>y")
        page = f"<head><title>T</title></head><body>{body}</body>".encode()
        text = parse(page)["text"]
        assert text == "x\nCVE-2099-0001" + ("" if tag in VOID else "\ny"), tag


@pytest.mark.parametrize(
    "markup",
    [
        "a<xmp><!-- SECRET --></xmp>b",
        "a<plaintext><p title='SECRET' alt='SECRET'>b",
    ],
)
def test_obsolete_raw_text_elements_expose_no_comment_or_attribute(markup):
    (document,) = feed_documents(rss(item("a", "T", markup)), "fixture")
    assert "SECRET" not in document.text and "<" not in document.text


def test_inline_markup_keeps_words_and_unaffected_text_is_unchanged():
    inline = "<b>CVE</b>-2099-<em>00</em><span>0</span><x-y>1</x-y><a href='#'></a><wbr>2"
    assert html_text(inline) == "CVE-2099-00012"
    (document,) = feed_documents(rss(item("a", "T", inline)), "fixture")
    assert document.text == "CVE-2099-00012"
    # What the previous label stored for markup that already separated its blocks.
    spaced = "<p>One two</p>\n<ul>\n  <li>three</li>\n  <li>four</li>\n</ul>\n<p>five<br>six</p>"
    assert html_text(spaced) == "One two\nthree\nfour\nfive\nsix"


def test_many_block_elements_stay_within_the_limits_of_the_child():
    hostile = "<div><td>x" * 10_000 + "</table></ul>" * 10_000
    (document,) = feed_documents(rss(item("a", "Hostile", hostile)), "fixture")
    assert document.text == "x\n" * 9_999 + "x"
    page = f"<head><title>T</title></head><body>{'<div></div>' * 100_000}x</body>".encode()
    assert html_documents(page, test_html_acquisition.source())[0].text == "x"


def rows(roles, query):
    with psycopg.connect(roles["admin"]) as conn:
        return conn.execute(query).fetchall()


DOCUMENTS = "SELECT count(*) FROM ow.documents"
JOBS = "SELECT count(*) FROM ow.jobs"


@pytest.mark.integration
def test_conflicting_feed_identity_cannot_grow_versions_across_collections(
    databases, tmp_path, monkeypatch
):
    writer, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    feed = rss(item("other", "Other", "Earlier item"), GOOD, item("good", "Good", "Changed"))
    for channel in (b"First", b"Second"):
        body = feed.replace(b"<title>S</title>", b"<title>" + channel + b"</title>")
        install(monkeypatch, ResponseWire(body=body))
        with pytest.raises(WorkbenchError, match="^FEED_CONFLICTING_IDENTITY$"):
            collect(source(), collector, store)
    runs = rows(
        roles, "SELECT status,error_code,accepted_documents,raw_sha256 FROM ow.collection_runs"
    )
    assert runs == [("failed", "FEED_CONFLICTING_IDENTITY", 0, None)] * 2
    assert rows(roles, "SELECT last_error FROM ow.sources") == [("FEED_CONFLICTING_IDENTITY",)]
    assert rows(roles, DOCUMENTS) == rows(roles, JOBS) == [(0,)]
    assert rows(roles, "SELECT count(*) FROM ow.snapshots") == [(0,)]
    assert not any(path.is_file() for path in store.root.rglob("*"))

    # A corrected feed can be collected on the next due tick without a state reset.
    due(writer)
    install(monkeypatch, ResponseWire(body=rss(GOOD, GOOD)))
    result = collect(source(), collector, store, due_only=True)
    assert (result["status"], result["documents"], result["refused_documents"]) == ("success", 1, 0)
    assert rows(roles, DOCUMENTS) == rows(roles, JOBS) == [(1,)]
    assert rows(roles, "SELECT last_error FROM ow.sources") == [(None,)]


@pytest.mark.integration
def test_other_entries_proceed_and_a_later_field_makes_a_new_version(
    databases, tmp_path, monkeypatch
):
    _, reader, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")

    def run(body):
        install(monkeypatch, ResponseWire(body=body))
        return collect(source(), collector, store)

    incomplete = (item("headline", "CVE-2099-0009 fixed"), item("quiet", text="No heading here."))
    first = run(rss(GOOD, *incomplete, item(title="No identity", text="Text")))
    assert (first["status"], first["documents"], first["refused_documents"]) == ("success", 3, 1)
    assert len(reader.search("CVE-2099-0009")) == 1
    assert rows(roles, JOBS) == [(3,)]
    second = run(rss(GOOD, incomplete[0], item("quiet", "Heading", "No heading here.")))
    assert second["document_ids"][:2] == first["document_ids"][:2]
    assert second["document_ids"][2] != first["document_ids"][2]
    assert rows(roles, JOBS) == [(4,)]
    with pytest.raises(WorkbenchError, match="^FEED_INVALID_ENTRY$"):
        run(atom("<id>a</id><title>One</title>", "<id>b</id><title>Two</title>"))
    assert rows(roles, "SELECT last_error FROM ow.sources") == [("FEED_INVALID_ENTRY",)]
    assert rows(roles, DOCUMENTS) == [(4,)]


@pytest.mark.integration
def test_search_finds_identifiers_in_tables_headings_and_lists(databases, tmp_path, monkeypatch):
    _, reader, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")

    def markup(first):
        ids = [f"CVE-2099-{first + n:04}" for n in range(5)]
        return ids, (
            f"<table><tr><th>Id</th></tr><tr><td>{ids[0]}</td><td>high</td></tr>"
            f"<tr><td>{ids[1]}</td><td>low</td></tr></table><p>Fixed.</p><h3>{ids[2]}</h3>"
            f"<dl><dt>Identifier</dt><dd>{ids[3]}</dd></dl>Affected<main>{ids[4]}</main>"
        )

    feed_ids, feed_markup = markup(100)
    page_ids, page_markup = markup(200)
    install(monkeypatch, ResponseWire(body=rss(item("a", "Feed", feed_markup))))
    collect(source(), collector, store)
    page = f"<head><title>Page</title></head><body>{page_markup}</body>".encode()
    install(monkeypatch, ResponseWire(body=page))
    configured = test_html_acquisition.source(url="http://example.invalid/page")
    collect(configured, collector, store)
    for identifier in feed_ids + page_ids:
        assert len(reader.search(identifier)) == 1, identifier


@pytest.mark.integration
def test_new_label_reversions_only_the_changed_items(databases, tmp_path, monkeypatch):
    writer, reader, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    joined = "<h3>Advisory</h3>Straße storage is unavailable."
    raw = rss(item("same", "Same", "<p>Plain.</p>"), item("joined", "Joined", joined))
    etag = [(b"etag", b'"v1"')]
    install(monkeypatch, ResponseWire(body=raw, headers=etag))
    # The state that the previous version left behind: its label and its joined text.
    with monkeypatch.context() as old:
        old.setattr(collection, "extractor", lambda _: "feedparser-html/2")
        old.setitem(collection.PREVIOUS_EXTRACTORS, "feedparser-html/2", ())
        parsed = collection.feed_documents

        def previous(*args):
            same, changed = parsed(*args)
            text = "AdvisoryStraße storage is unavailable."
            return [same, changed.model_copy(update={"text": text})]

        old.setattr(collection, "feed_documents", previous)
        before = collect(source(), collector, store, due_only=True)["document_ids"]
    generator = FixtureGenerator([claim()])
    intel.enqueue(writer, generator, before[1])
    assert intel.enrich_once(writer, store, generator)["status"] == "proposed"
    jobs = rows(roles, JOBS)[0][0]
    wire = ResponseWire(body=raw, headers=etag)
    install(monkeypatch, wire)
    # The changed resource identity makes the source due and drops its validators.
    after = collect(source(), collector, store, due_only=True)
    assert b"if-none-match" not in dict(wire.request.headers)
    assert after["document_ids"][0] == before[0] and after["document_ids"][1] != before[1]
    assert rows(roles, DOCUMENTS) == [(3,)] and rows(roles, JOBS)[0][0] == jobs + 1
    heads = {row[0] for row in rows(roles, "SELECT document_id FROM ow.document_heads")}
    assert heads == set(after["document_ids"])
    # The old version and its assertion stay, but the assertion is no longer current.
    assert reader.document(before[1])["full_body"].startswith("AdvisoryStraße")
    assert rows(roles, "SELECT count(*) FROM ow.assertions") == [(1,)]
    assert intel.assertions(reader)["results"] == []
    due(writer)
    install(monkeypatch, ResponseWire(body=raw))
    assert (
        collect(source(), collector, store, due_only=True)["document_ids"] == after["document_ids"]
    )
    assert rows(roles, DOCUMENTS) == [(3,)]
    # The next label. The unchanged item still has a head from two labels ago.
    monkeypatch.setattr(collection, "extractor", lambda _: "feedparser-html/5")
    earlier = ("feedparser-html/4", *collection.PREVIOUS_EXTRACTORS["feedparser-html/4"])
    monkeypatch.setitem(collection.PREVIOUS_EXTRACTORS, "feedparser-html/5", earlier)
    install(monkeypatch, ResponseWire(body=raw))
    assert collect(source(), collector, store)["document_ids"] == after["document_ids"]
    assert rows(roles, DOCUMENTS) == [(3,)]


@pytest.mark.integration
def test_new_label_keeps_an_unchanged_page(databases, tmp_path, monkeypatch):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configured = test_html_acquisition.source(url="http://example.invalid/page")
    page = test_html_acquisition.HTML
    with monkeypatch.context() as old:
        old.setattr(collection, "extractor", lambda _: "static-html/1")
        old.setitem(collection.PREVIOUS_EXTRACTORS, "static-html/1", ())
        install(monkeypatch, ResponseWire(body=page))
        before = collect(configured, collector, store)["document_ids"]
    for body in (page, page.replace(b"<meta", b"<!-- changed --><meta")):
        install(monkeypatch, ResponseWire(body=body))
        assert collect(configured, collector, store)["document_ids"] == before
    assert rows(roles, DOCUMENTS) == [(1,)] and rows(roles, JOBS) == [(1,)]
