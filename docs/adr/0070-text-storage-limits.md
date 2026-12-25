# ADR-0070: Bound the full-text index and refuse unstorable items one by one

Status: ACCEPTED for document acceptance and acquisition. Date: 2026-12-25.

## Context and alternatives

PostgreSQL generates `ow.documents.search_vector` from the title and the text. Three
kinds of text within the contract of 1,000,000 characters made the insert fail as a
backend fault:

- **Too large.** PostgreSQL refuses a `tsvector` above 1,048,575 bytes
  ([limits](https://www.postgresql.org/docs/18/textsearch-limitations.html)). The table
  below shows how soon a text reaches that limit.
- **Too slow.** The parser of PostgreSQL tries to read a host name, an address or a path
  from each part of a run without spaces, and it reads to the end of the run each time.
  The sort of the words also needs quadratic time for some word orders. The hex bytes of
  a payload of 20 KiB, written as `4D-5A-90`, took 8.3 s. Those of 40 KiB took more than
  30 s. The statement timeout is 10 s.
- **NUL.** The contract allowed it, but a PostgreSQL text column cannot hold it.

While the publisher kept serving such an item, nothing behind it in its feed was
accepted, and nothing on its API page or on a later page. A feed entry over a length
limit even refused its whole feed.

The index also had a silent gap. The parser reads markup, but the stored text is
extracted plain text. In a report that names the tag `<script>`, no word behind that tag
was indexed.

Shortest text that PostgreSQL 18.7 refused as too large, measured with synthetic text:

| Text | Characters |
| --- | --- |
| SHA-256 values | 998,046 |
| Random words of eight letters | 786,620 |
| URLs | 552,245 |
| Cyrillic words | 458,984 |
| Chinese clauses | 299,804 |
| Compounds of four-byte letters | 131,347 |

The decision must keep valid evidence, let every other item proceed, make each gap
visible and give no role more authority over the index.

| Alternative | Outcome |
| --- | --- |
| No change. The runbooks told operators to check the source content before the database | Rejected. The source stays blocked until the publisher withdraws the item |
| Refuse an item whose index is too large or too slow | Rejected. A long indicator list or a report with a hex dump is valid evidence, and search would find no part of it. A time limit also depends on the load of the host |
| Lower the text limit until every index fits | Rejected. About 130,000 characters would remain, which refuses long reports that fit today. A hex dump of that length is still too slow |
| Index the whole text and try shorter prefixes after a failure | Rejected. Each attempt repeats the slow work, and a prefix can be as slow as the text |
| Another text search parser | Rejected. It needs C code and [superuser rights](https://www.postgresql.org/docs/18/textsearch-intro.html) in the database, and queries would have to use it as well |
| Store words without positions | Rejected. Phrases and hyphenated identifiers need positions, and long text in some scripts would still exceed the limit |
| Several index rows for one document | Left to RET-1, which has to choose how long texts are indexed. It changes search, purge and recovery |
| An ordinary column filled by a trigger | Rejected. It would be stored data: part of every checkpoint, and tied to the text only by the trigger |
| Let only the roles that insert documents execute the index function | Rejected. The function reads no table, so this would protect nothing. It stopped a restore with a login that has only table rights, as in the [container profile](../compose-core.md) |
| Index as much text as fits, in bounded time, and refuse an item alone only if no document can hold it | Selected |

## Decision

1. `ow.document_search_vector` parses the title and the text once, in pieces of at most
   10,000 characters. A piece ends at an ASCII space, tab or line break, because some
   database locales treat other spaces as letters. The function adds pieces until one no
   longer fits into the index, and leaves out that piece and the rest. At least the first
   120,000 characters are indexed, because a character needs less than 8 bytes. It is
   stored at most twice, in its word and in a hyphenated compound, with at most 4 bytes
   each, and the separators between the words make up for the entry headers.
2. The function puts a space behind each `<`. The parser then sees no tag and no
   comment, and it indexes their words like all others.
3. Before it parses, the function estimates the work for runs of 50 or more characters
   that a host name or a path can contain. The estimate is the length of a run times the
   number of its marks `_ . @ - ~ /`. If the sum for a document exceeds 10,000,000, the
   function divides these runs behind a mark, into parts of at least 50 characters. A
   long value without marks, such as a hash, stays whole.
4. An index that can miss a word carries the lexeme `partial index`. That is the case
   behind a piece that did not fit, after a divided run, and if 10,000 characters have no
   such white space, because the end of the piece can then divide a word. The parser
   splits text and queries at a space, so neither can produce this lexeme.
   `ow.pipeline_status` counts the documents that carry it as
   `partially_indexed_documents`. The stored text, its digest and its evidence
   coordinates stay complete. As before, PostgreSQL ignores a word of more than 2,047
   bytes, in a query as well. Such a word sets no mark.
5. The document contract refuses NUL in a title or a text. `import-text` reports
   `DOCUMENT_CONTAINS_NUL` before it writes any evidence. Feeds and API pages follow
   rules 6 and 7, a KEV catalogue and an HTML page follow rule 8.
6. A feed or API item is refused alone if no document can hold its content: NUL, an
   unpaired surrogate or a value over its length limit. The other items are accepted.
   `refused_documents` in the run row and in the command result counts the refusals. A
   feed run that fails at a later entry keeps its count, and an API page that fails is
   not accepted at all. The run keeps the raw response, and an earlier version of the
   item stays current.
7. The other rules stay. An API page is refused as a whole for ill-formed JSON, a
   missing or empty field, an unknown key, a wrong type, an invalid date or a duplicate
   ID. A feed is refused as a whole if it is ill-formed or an entry has no title, text or
   identity. Skipping these items could lose a whole source while its runs succeed. RSS
   2.0 allows an entry with only a title or only a description, so this rule also refuses
   some valid feeds. What to store for such an entry is a separate decision (ACQ-19).
8. A KEV catalogue is admitted whole or not at all, as before. A static HTML page is one
   item and keeps its own error codes.
9. A refusal does not fail its run. `health` fails on any source error and has no
   threshold for it, so one permanently refused item would keep the installation
   unready.

This refines the page rule of [ADR-0046](0046-authenticated-api-acquisition.md). The core
schema becomes 15. Every role may execute the function, like the built-in one that it
replaces. It has only the rights of its caller, so the table grants alone decide who can
insert a document. `ow_collector` may read and update the new count, which the table
grants of `ow_writer` cover already. Readers see one more aggregate count.

## Consequences and rollback

- Lexical search does not see the text behind the indexed part, and it finds a divided
  run only by the words of its parts. Semantic search does not close this gap, because
  the encoder excludes every text over 200,000 characters. RET-1 in the
  [backlog](../implementation-backlog.md) stays open.
- The upgrade indexes the stored documents again. A search can then return more documents
  than before, because the words of literal tags are found. Without a `<` or a divided
  run, the index of up to 10,000 characters does not change. A longer text keeps its
  words, but their positions can shift, because PostgreSQL stores no more than 255
  positions for one word of a piece.
- A refusal is only a count, without a reason per item. `health` and the read tools do
  not report it. That is now part of ACQ-8.
- The slowest of 15 hostile or dense texts of 1,000,000 characters took 3.6 s to insert
  on the idle audit VM, and a hex dump of that length 1.8 s. The statement timeout is
  10 s. A text of about 6,700 characters took 2.2 ms instead of 1.9 ms, and one of 37,000
  characters 9.6 ms instead of 7.5 ms.
- The migration rewrites `ow.documents` under an exclusive lock. It needs stopped
  services and free space for a second copy of the table with its indexes, and for about
  as much WAL.
- A source that was blocked recovers at its next due tick. The backoff can delay that by
  up to one day.

The change affects every insert of a document, feed and API acquisition, the status
aggregate, purge and recovery. Jobs, chunks, retrieval and authority over reviews do not
change. To roll back, restore the backup from before the upgrade with the previous
version. That version refuses core 15 and cannot restore its checkpoints.

## Verification

`tests/test_text_storage_limits.py` uses PostgreSQL 18 and the actual logins for import,
feed, HTML and API acquisition. Search must find the word that a cut at 10,000
characters would divide, but not the beginning of that word, and it must find a word near
the end of the indexed part, but none behind it. Long lists of host names and paths must
have the same words as under the previous expression. Items behind a refused one and
behind a hex dump must be accepted. The statement timeout of the application applies to
hex dumps, path marks and unclosed comments of 1,000,000 characters and to the densest
text with the longest title. The file also covers the refusal count of a failed run, the
upgrade from core 14 and the restore of core 14 and core 15 checkpoints, one of them with
a login that has only table rights. `tests/test_api_parser.py` separates a defect of one
item from a defect of the page.

One comparison before the commit is not part of the repository. In seven locale
configurations, 42,321 random texts had the same words as under the previous expression
with a space behind each `<`, or their index carried the mark.

This addresses part of E04, E05, E10 and E13. Real sources and the upgrade time of a
large table stay unproved.

## Successor context (2026-12-25)

[ADR-0071](0071-feed-entries-and-block-breaks.md) replaces the part of rule 7 that
refuses a whole feed for one entry without a title, a text or an identity.

[ADR-0072](0072-identifier-search.md) indexes CVE and GHSA identifiers of the whole
title and text, also behind the indexed part. Core schema 16 rebuilds the index. The
other limits above stay.
