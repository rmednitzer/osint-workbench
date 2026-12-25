# ADR-0072: Index CVE and GHSA identifiers without word positions

Status: ACCEPTED for lexical search and hybrid lexical candidates. Date: 2026-12-25.

## Context and alternatives

Lexical search reads `CVE-2099-0002` as a phrase of three words. A phrase needs word
positions. PostgreSQL stores no position above 16,383 and at most 255 for one word, and
[ADR-0070](0070-text-storage-limits.md) indexes a very long text only in its first part.
In a synthetic document with 600 CVE identifiers, search found the first 255. It found
neither an identifier behind 17,000 distinct words nor one behind the indexed part.

The reader reads `ow.active_documents`, a view with `security_barrier`. PostgreSQL
evaluates a condition outside such a view only after the view, unless its operator is
leakproof. `@@` and the array operators are not. The reader's search therefore does not
use an index for its search condition, also not the existing GIN index on
`search_vector`. It evaluates the condition on each eligible row.

Measured on the audit VM with 3,000 synthetic documents of 6,800 characters:

| Read | Time |
| --- | --- |
| Identifier search before the change, `search_vector` | 26 ms |
| Identifier search after the change | 25 ms |
| Regular expression over title and text at query time | 111 ms |
| Expression GIN index on extracted identifiers, owner reads the table | 0.5 ms |
| The same index, reader reads the view. The index is not used | 924 ms |

| Alternative | Outcome |
| --- | --- |
| No change | Rejected. An empty result for an identifier that the corpus holds is wrong |
| Expression GIN index over an extraction function | Rejected. The reader cannot use it, so each search would extract from every text |
| Table of identifiers | Rejected. It is stored data with its own view, grants, checkpoint columns and purge rules |
| Generated column with an array of identifiers | Rejected. It changes the views, the reader grant inventory and the column inventories, and search would still test each row |
| Check the original text at query time | Rejected. The time grows with all stored text, up to 1,000,000 characters per document, under a statement timeout of 10 s |
| Keep the phrase and add a match on the word parts | Rejected. It would match a document that holds the parts apart |
| One lexeme per identifier in `search_vector` | Selected |

## Decision

1. `ow.identifiers` returns the distinct CVE and GHSA identifiers of a text in the form
   `cve 2099-0002`. A letter or digit directly before or behind makes a longer word.
   Typographic hyphens count as hyphens.
2. `ow.document_search_vector` adds the first 30,000 of them as lexemes without
   positions, before the words. The text parser splits at a space, so no document can
   produce such a lexeme. With more identifiers the index carries the mark
   `partial index`.
3. `ow.search_query` builds the query of a search. A term between white space that is
   exactly one identifier, apart from punctuation, asks for its lexeme. Unicode space
   separators count as white space. The characters around the identifier stay as typed,
   so a typographic hyphen never negates. Inside quotation marks this holds only for an
   identifier that is quoted alone. A query without such a term is exactly `websearch_to_tsquery`.
4. Direct search and the lexical candidates of hybrid search use it. The rank still
   comes from `websearch_to_tsquery`, because a lexeme without positions adds nothing.
5. Core schema 16 rewrites `search_vector`, so stored documents need no separate
   backfill command.

Every role may execute both functions. They read no table. An insert computes the index
with the rights of the inserting login, including a restore login that owns nothing.
The MCP surface and its inputs do not change.

## Consequences and rollback

- A phrase that holds an identifier and other words still needs positions. So do
  hyphenated words that are no identifier. RET-4 keeps the wider language questions.
- An identifier term no longer matches a text that writes the three parts as separate
  words in that order without forming the identifier.
- Identifiers take room in the index. A text near the size limit can lose the last part
  of its words, with the mark.
- The upgrade rewrites `ow.documents` under an exclusive lock. It took 7.1 s for 3,000
  documents of 6,800 characters. It needs stopped services. All pending migrations run
  in one transaction. An upgrade from before core 15 therefore rewrites the table twice
  and needs free space for two more copies of it with its indexes, and for the WAL.
- Inserting those documents took 8.2 s instead of 6.9 s, one run each. Extraction from
  1,000,000 characters took at most 0.4 s. The slowest of 13 hostile or dense texts of
  that length took 1.7 s to index. Inserting 30,000 of the longest identifiers took
  about 1 s, with the index maintenance.
- The reader's search still tests each eligible row (RET-12).
- Older checkpoints of core 15 are admitted. A restore computes the index again.

To roll back, restore the backup from before the upgrade with the previous version. That
version refuses core 16 and cannot restore its checkpoints.

## Verification

`tests/test_search_rules.py` uses PostgreSQL 18, the reader login and the lexical
candidates of hybrid search with a synthetic encoder. It covers 600 CVE identifiers, an
identifier beyond position 16,383, one behind the indexed part, documents without the
queried identifier, the query forms, an interrupted upgrade, the order across pages, the 30,000 bound under the
statement timeout and the upgrade from core 15. `tests/test_text_storage_limits.py`
restores a core 15 checkpoint. The times above come from one host and are not limits.
[STATUS](../../STATUS.md) names the hosted runs and the commit that they cover.
