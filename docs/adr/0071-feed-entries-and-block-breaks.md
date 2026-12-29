# ADR-0071: Accept incomplete feed entries and break lines at block elements

Status: ACCEPTED for feed and static HTML extraction. Date: 2026-12-25.

## Context and alternatives

Two faults of the extractors were reproduced with synthetic input on PostgreSQL 18:

- A feed failed with `FEED_INVALID_ENTRY` if one entry had no title, no text or no
  identity. An RSS item with only a description, an item with only a title, a
  description that holds only an image and an Atom entry with only a title and a link
  each kept every other entry out. RSS 2.0 requires only a title or a description. Atom
  ([RFC 4287](https://www.rfc-editor.org/rfc/rfc4287)) requires a title and allows an
  entry without content or summary if it has an alternate link.
- Both extractors joined words across block elements. Feed text stored
  `<p>Fixed.</p><h3>CVE-2099-0004</h3>` as `Fixed.CVE-2099-0004`. Search found no
  identifier in a three-row table, after such a heading or in a definition list.
  The sanitizer of `feedparser` added to it: it removes tags that it does not know,
  such as `main`, `summary` and `search`, before the text extractor sees them.

[ADR-0070](0070-text-storage-limits.md) kept the refusal of the whole feed, because
skipping entries silently could lose a whole source while its runs succeed.

| Alternative for incomplete entries | Outcome |
| --- | --- |
| No change | Rejected. One valid entry blocks its source until the publisher withdraws it |
| Refuse every incomplete entry alone | Rejected. A headline or a description is evidence, and the source holds nothing else about it |
| Make a title from the first words of the text | Rejected. Readers, ranking and prompts would take it for the publisher's title |
| Store a fixed sentence as the missing text | Rejected. A quotation could cite words that no source wrote |
| Make an identity from the content of an entry without `id` and link | Rejected. Every edit would add a new item that never replaces the old one |
| Fail only if no entry can be stored | Rejected. A provider that renames its description field would turn a source into headlines while its runs succeed |
| Store what the publisher wrote, mark a missing title and keep the feed-wide check | Selected |

| Alternative for line breaks | Outcome |
| --- | --- |
| No change | Rejected. Identifier search returns wrong empty results |
| Break at every tag | Rejected. `<b>CVE</b>-2099-0001` would become two words |
| Turn the sanitizer of `feedparser` off | Rejected. It also removes content, so text without any new block element would change |
| Break at the block elements of the HTML standard and let the sanitizer keep them | Selected |

| Alternative for the new extractor label | Outcome |
| --- | --- |
| Keep the label | Rejected. Two extractions of one source would share one label |
| Re-version every item | Rejected. Each item would get a new document and a job, and its reviewed assertions would leave the current set, although its text did not change |
| Keep a head of the previous label only | Rejected. A kept head keeps its label, so the label after next would re-version every item that never changed |
| Keep a head of any compatible earlier label if its text, title and date are the same | Selected |

## Decision

1. A feed entry is stored or refused by the fields that have text after extraction:

   | Missing | Result |
   | --- | --- |
   | Title | Stored. The title is `[no title]` |
   | Text | Stored. The text is the title, up to the 1,000,000 character limit. The title field keeps its first 2,000 characters |
   | Title and text | Refused alone |
   | Identity (`id` and link) | Refused alone |

   If the content of an entry has no text, its summary is used.
2. The whole feed still fails with `FEED_INVALID_ENTRY` if it has entries and all of
   them lack a title, or all lack a text, or all lack an identity, or none can be stored
   for a mix of these reasons. "All of them" includes refused entries: a headline-only
   entry next to an entry that has text but no identity is stored, because the feed
   does carry texts.
3. A refused entry counts in `refused_documents`, as under ADR-0070.
4. Both extractors end a line at the start and at the end of `br` and of every element
   that the rendering rules of the HTML standard display as a block, a list item or a
   table caption, row or cell. `text.BLOCK_ELEMENTS` is the list. `option` and
   `summary` are blocks there. `select`, `button` and every unknown element are inline.
   `pre` needs no rule of its own, because line breaks inside text stay. Cells are
   lines of their own, as static HTML stored them before. The sanitizer keeps the same
   elements, except the obsolete `plaintext` and `xmp`. It removes their tags as
   before, so words around them stay joined in feeds. If it kept them, the Python
   parser would read what follows as text, with comments and attribute values that
   were never stored. The page extractor breaks at both.
5. The labels become `feedparser-html/3` and `static-html/2`. The configured adapter
   name `static-html/1` does not change.
6. A head of a compatible earlier label stays current while the new extraction gives
   the same text, title and date. No snapshot, document or job is added for it, and
   its evidence keeps the old label. `collection.PREVIOUS_EXTRACTORS` lists all such
   labels, and the list accumulates. Leave a label out if its extraction of an
   unchanged text had another meaning.

Rules 1 to 3 replace the part of rule 7 of ADR-0070 that refuses a feed for one entry
without a title, a text or an identity. There is no schema change.

## Consequences and rollback

- A feed whose entries all have no title, as some short-message feeds do, still fails.
  So does a feed of headlines only and a feed with a single incomplete entry.
- A document with the title `[no title]` or with its headline as text has no mark
  beyond that. Its raw feed shows what the publisher sent. Search finds the words
  `no title` in such documents.
- A publisher that adds the missing title or text later creates a new version and a
  job. A publisher that removes the text of an entry makes the headline the current
  version. The earlier version stays stored.
- A summary or assertion that quotes a headline cites the headline, not an article.
- Entries that share an identity are still not detected (ACQ-2).
- The new label changes the resource identity. The next tick of each source is due at
  once, sends no validators and clears its last success until a run succeeds. Items
  whose text changes get a new version and a job. See the
  [upgrade steps](../scheduled-acquisition.md#upgrade-to-new-extractor-labels).
- Items that a feed or page no longer holds keep their joined words.
- `feedparser` offers no setting for the elements that its sanitizer keeps. The parser
  child extends a private class attribute. A test fails if a new release ignores it.
- On a static page, `plaintext` and `xmp` make the Python parser read what follows as
  text, as the standard does. Such a document can hold literal markup, as before.

Rollback restores the previous code. It reads the same schema. Its labels differ, so
each source is fetched again. The previous code does not accept a head of a new label,
so it moves each such item to a version of the old extraction, also if its text is the
same. Feeds with incomplete entries fail again.

The change affects feed and static HTML extraction, version reuse in
`Database.ingest_stored` and the refusal count. API and KEV acquisition, the database
roles, search and the read tools do not change.

## Verification

`tests/test_feed_extraction.py` uses the parser children and PostgreSQL 18 with the
actual collector login. It covers each rule for incomplete entries, the ways a whole
feed fails, every block element of the page extractor and of the feed extractor except
the two obsolete ones, identifiers in a table, headings and definition lists through
search, and collections across the new labels with their versions, jobs, heads and
assertions, up to a head from two labels ago. A feed description with 40,000
block tags and a page with 200,000 stay within the three CPU seconds of the child. A
page with 1,800,000 tags exceeds them, as it did before the change.

A description with tags in the text of a `text/plain` element loses those tags, as
before. A block tag among them now also ends a line. Real feeds and the time for a
large configuration stay unproved. [STATUS](../../STATUS.md) names the hosted runs
and the commit that they cover.

## Repeated identities, 2026-12-27

ACQ-2 closes the repeated-identity gap above. A feed with two different items
under one key could create versions and jobs for both on every channel edit.
Picking the first or last item would let feed order decide which evidence is
current. The parser now keeps one copy when all admitted fields agree and
rejects the whole response with `FEED_CONFLICTING_IDENTITY` when they disagree.
Before publishing the raw feed or accepting any item, the collector checks that
the parser returned at most one document per key. A refused entry still counts
separately.

This can delay unrelated entries until the publisher corrects the feed.
Extraction of accepted text, the extractor label, existing heads and the schema
stay unchanged. Reverting the code would allow the growth to recur. Neither
direction removes existing versions or jobs. The two-collection regression in
`tests/test_feed_extraction.py` changes the channel title and checks both failed
runs and the absence of new snapshots, documents and jobs. A corrected response
then succeeds on the next due tick.

## Matched-region successor (2026-12-29)

[ADR-0089](0089-feed-hidden-regions.md) advances the feed label to
`feedparser-html/4` and excludes matched template/iframe/object regions with
explicit unclosed/crossed recovery. The block, identity and unchanged-head rules
above remain; static extraction stays `static-html/2`. Earlier evidence retains
its original labels and source identity.
