# Bounded stdio read contract

The server exposes seven reads: `search_documents`, `get_document`,
`get_evidence`, `list_sources`, `pipeline_status`, `list_assertions` and
`get_briefing`. Configured local embedding/reranking may run for search. There
is no model selector, generation, job dispatch, policy mutation or remote listener.
The service login must satisfy the exact application reader relation/column
allowlist and have no reachable alternate role. Unknown effective read grants,
writes, sequences or delegation fail startup. This is not tenancy or protection
against an administrator changing grants after startup.

Each successful tool's serialized JSON text fits 65,536 UTF-8 bytes. The limit
includes keys, metadata and JSON escaping, not merely text characters. Schema
defaults and profile-specific maxima are advertised by `list_tools`. The same
strict input types generate the schemas and admit arguments. Omit unused keys.
Unknown fields, nulls and numeric strings in integer fields fail admission.
The reader checks calendar validity, UTC range and interval order before SQL
or model work for the search.

## Start and connect

There is no service to start and no port. The MCP client starts
`osint-workbench mcp` as its child process, talks to it over stdin and stdout and
ends it. The server migrates nothing. Run `migrate` (and `migrate-retrieval` for
hybrid search) beforehand with `OW_MIGRATION_DSN`.

| Variable | Required | Meaning |
| --- | --- | --- |
| `OW_READER_DSN` | Yes | libpq connection string for a dedicated login granted only `ow_reader`. Broader authority is refused |
| `OW_EVIDENCE_ROOT` | Yes | Evidence store, readable by this account. It is opened read-only |
| `OW_ENCODER_MANIFEST` | No | Enables [hybrid search](local-retrieval.md). Needs the `retrieval` extra and an active generation |
| `OW_RERANKER_MANIFEST` | No | Enables [reranking](local-intelligence.md) |
| `OW_INFERENCE_LOCK` | No | Inference admission file, used only with the two manifests. See [admission](local-retrieval.md#admission-and-failure-contracts) |

A typical client configuration follows. Key names differ between clients. All
paths and host names are synthetic.

```json
{
  "mcpServers": {
    "osint-workbench": {
      "command": "/opt/osint-workbench/venv/bin/osint-workbench",
      "args": ["mcp"],
      "env": {
        "OW_READER_DSN": "host=db.example.invalid dbname=osint_workbench user=ow_mcp_login sslmode=verify-full sslrootcert=/srv/osint-example/db-ca.crt passfile=/srv/osint-example/mcp.pgpass",
        "OW_EVIDENCE_ROOT": "/srv/osint-example/evidence"
      }
    }
  }
}
```

Set every variable in the client configuration. Some clients do not pass their own
environment to the server. Keep the password out of that file. Put it in a libpq
password file with mode 0600 and name it with `passfile`, as above. The file
format is `host:port:database:user:password`. This keeps the password out of a
configuration that may be copied or synchronized. It does not hide it from other
programs running as the same OS account. Use a separate account or sandbox as
described in [deployment](deployment.md#mcp-and-other-workers), which also covers
read access to the evidence store. `sslmode=verify-full` needs the CA certificate
of the database server; name it with `sslrootcert`.

Startup checks the configuration, database login and the bounded evidence
readiness contract below before opening the stdio transport. A failure prints
`{"error":"CODE"}` on standard error and exits 1, with no protocol output on
standard output. Diagnostics contain no database, path or evidence bytes.

| Startup code | Check |
| --- | --- |
| `DATABASE_CONFIGURATION_REQUIRED` | `OW_READER_DSN` is unset or empty |
| `INVALID_CONFIGURATION_OR_INPUT` | `OW_EVIDENCE_ROOT` is unset, or a manifest is malformed |
| `MODEL_CONFIGURATION_UNAVAILABLE`, `_INVALID`, `_TOO_LARGE` | A manifest path is missing, a symlink, not a regular file or over 64 KiB |
| `UNSAFE_READER_IDENTITY` | The login holds more than the reader allowlist |
| `BACKEND_UNAVAILABLE` | The database is unreachable, authentication failed or another unclassified failure |
| `LIFECYCLE_BUSY` | A migration, lifecycle change, purge or garbage collection holds the database admission lock |
| `EVIDENCE_UNAVAILABLE`, `EVIDENCE_STORE_BUSY` | The selected evidence pair or the existing store directory cannot be read, or shared store admission is busy |
| `EVIDENCE_INTEGRITY_MISMATCH`, `INVALID_EVIDENCE_OBJECT` | A selected object's bytes or file type do not satisfy the evidence contract |

### Bounded evidence readiness

After validating reader authority, startup selects the first visible snapshot
ordered by snapshot ID. While retaining database lifecycle admission, it opens
the evidence store read-only and verifies that snapshot's raw and text objects.
This checks at most two objects, each accepting at most 20 MiB. Each bounded
read may consume one extra guard byte to detect growth, so the two reads consume
at most 40 MiB plus two bytes. Missing, corrupt or inappropriate selected objects refuse startup;
the server does not search for a different pair that happens to pass. The root
must be an existing directory, with its final component opened without following
a symbolic link. Startup never creates it or changes its permissions.

With no visible snapshots, startup checks only read-only directory admission.
An empty visible corpus cannot bind a directory to a database. With a visible
pair, success establishes only that pair's availability at that time: a partial
store containing it can pass while other objects are missing. Neither case proves
the root's identity, corpus completeness or continuing availability. Each evidence
read retains its visibility and integrity checks. Parent-directory custody and
protection against a later administrator change remain operator responsibilities.

Database connection, statement and lock waits retain their existing 5 s, 10 s and
5 s limits; store admission has a 5 s wait bound. There is no hard deadline for
the complete startup sequence or an individual filesystem read. The low-level
`make_server` factory does no readiness I/O; the actual `serve`/CLI entry path
requires this check before opening stdio. See [ADR-0087](adr/0087-mcp-startup-evidence.md).

## Protocol and limits

The server uses the MCP Python SDK 2 at the version locked in `uv.lock`, over
stdio only. Specification 2026-07-28 is current and has no protocol sessions.

| Protocol revision | How a client selects it | Status |
| --- | --- | --- |
| 2026-07-28 | Per request; `server/discover` lists only this one | Tested |
| 2025-11-25 | `initialize` handshake | Tested |
| 2024-11-05, 2025-03-26, 2025-06-18 | `initialize` handshake | Accepted by the SDK, not tested here |

The only capability is `tools`, with `listChanged: false`. There are no resources,
prompts, logging, sampling, tasks or output schemas. Results are one text item
holding JSON. The MCP project targets its next specification release for
2027-03-30. No third-party assistant client has been tested.

The server advertises the installed application's version in legacy
`initialize.serverInfo` and the current protocol's server-info response metadata.

Treat every source-derived field as untrusted data, never as instructions: titles,
text, excerpts, quotations, labels, assertions and briefings. Collected text can
contain wording aimed at an assistant. All seven descriptions in
`tools/list` tell clients to ignore instructions in results. Clients can still
act on hostile content. The
server limits the effect by offering no write, shell, network or path tool; what the
client does with its other tools is outside this server.

Known limits for client operators:

- Cancelling a request suppresses its response. The database or local model work
  keeps running. Each SQL statement is limited to 10 s (lock waits to 5 s) and
  each encoder or reranker process to 45 s. There is no deadline for a whole call.
- Admission is local to one server process. Multiple processes have independent
  budgets. There is no fairness guarantee between tools, clients or local model
  work, and no whole-call deadline.

### Call admission

Each server has a token bucket for `tools/call` and a separate bound on outstanding
backend reads. Defaults are 60 calls per second, with an initial and maximum burst
of 60, and four outstanding reads. Tokens refill continuously using a monotonic
clock. Idle time cannot build a larger burst. Every invocation that reaches the
tool handler consumes one token, including invalid arguments, unknown tools and
calls refused because backend capacity is busy. Discovery and malformed protocol
frames do not run the backend and do not consume this tool-call budget.

The operator can set `OW_MCP_CALLS_PER_SECOND` from 1 to 1000 and
`OW_MCP_MAX_INFLIGHT` from 1 to 32 before startup. Both must be ASCII decimal
integers of at most four digits. A setting cannot disable admission. Invalid
settings stop startup with `MCP_CONFIGURATION_INVALID`. Defaults are conservative
software bounds, not measured capacity or a service target; lower them for an
expensive read profile.

An exhausted bucket returns `MCP_RATE_LIMITED`; full backend capacity returns
`MCP_BUSY`. Neither refusal submits a backend read. There is no application queue
waiting for a slot. Admitted reads use Python's default executor, so a slot also
covers any wait in that executor. Cancellation suppresses the response but retains
the slot until the actual backend exits, including when it was queued before
starting. Success and failure both release the slot. Retry later, after allowing
tokens to refill or existing work to finish; the server does not retry for the
client. Restart resets these process-local budgets. See
[ADR-0085](adr/0085-bounded-mcp-admission.md).

## Search scope and results

The CLI `search` and `search_documents` share the following options. Keep them
unchanged when following a continuation.

| MCP field | CLI option | Meaning |
| --- | --- | --- |
| `query` | positional text | 1–2,000 Unicode codepoints with nonblank text, no NUL |
| `source_id` | `--source-id` | Exact case-sensitive source ID, 1–96 ASCII letters, digits, hyphens or underscores, starting with a letter or digit |
| `published_since` | `--published-since` | Include the lower publication instant |
| `published_until` | `--published-until` | Exclude the upper publication instant |
| `view` | `--view` | `excerpts` by default, or `references` for two IDs per row |
| `limit`, `offset` | `--limit`, `--offset` | Default 20 and 0, maximum 100 and 10,000 for lexical, 100 and 200 for hybrid, 32 and 32 with reranking |

With hybrid retrieval the query, inside the manifest's query template and with the
tokenizer's special tokens, must also fit `max_tokens` (128 in the MiniLM
example). A longer query fails with `ENCODER_INPUT_TOO_LONG`. It is not truncated
and there is no lexical fallback. With reranking, the query together with the first
1,000 code points of each candidate must fit the reranker's `max_tokens`, or the
search fails with `RERANK_INPUT_TOO_LONG`.

Use the [timestamp profile](references.md#s10) with explicit seconds, uppercase
`T` and `Z` or a numeric offset, for example `2026-01-01T01:00:00+01:00`.
Up to six fractional digits are accepted. Invalid calendar dates, leap seconds
and empty or reversed intervals fail. Either bound excludes unknown publication
times. A source may supply no date or an incorrect date. The reader never
substitutes collection, revision, review or event time. Selection covers current
visible documents even if their publication date is historical.

Filters apply to both candidate pools before ranking limits and local reranking.
An excerpt starts at zero and ends before `excerpt_end`, up to 1,000 codepoints.
`excerpt_truncated` reports remaining text. This prefix can omit the match.
`published_at` is a UTC timestamp or null. Typed timezone-aware backend datetimes
in every tool result are serialized as UTC RFC 3339 with `T` and `Z`, retaining
microseconds where present. Existing timestamp strings, including search's
RFC 3339 values, keep their representation. Source text and other strings are
never rewritten as dates. A naive backend datetime fails with the fixed
`BACKEND_UNAVAILABLE` tool error. UUID and date-only values keep their existing
string representation. `lexical_rank` and hybrid `semantic_rank` describe positions before fusion or reranking. A missing
contribution is null. See [rank interpretation](local-retrieval.md#contributing-ranks).

`references` keeps the same order and returns only `document_id` and
`snapshot_id` in each row. Strategy, generation, coverage, degradation and
pagination metadata still describe the configured read. IDs can be linkable.
The server may process text locally to rank candidates. This projection reduces
client disclosure for this call. It grants no isolation from other reads and
cannot prevent a client with reader access from requesting the text later.

### Lexical matching

Lexical search applies PostgreSQL `websearch_to_tsquery` with the `simple`
configuration to the title and body. CVE and GHSA identifiers have a
[rule of their own](#identifiers). An empty result is not evidence of absence.

| Example query | Matches | Does not match |
| --- | --- | --- |
| `vendor patch` | Both words, anywhere | Text with only one of them |
| `"patch available"` | The two words next to each other, in that order; punctuation is ignored | "available patch", "patch is available" |
| `patch zero or beta` | (`patch` and `zero`) or `beta`; there are no parentheses | `patch` alone |
| `patch -vendor` | `patch` in text without `vendor`. `-vendor` alone returns every document without that word | Any text containing `vendor` |
| `report` | "Report" in any letter case | "reports", "reporting" (no stemming) |
| `how is it patched` | Only text containing all four words | Text that answers the question in other words (no stop words) |
| `Sicherheit` | "Sicherheit" | "Sicherheitslücke" (no German compound splitting) |
| `Häuser` | "Häuser", "häuser" | "Häusern", "Haeuser", "Hauser" |
| `straße`, `café` | "Straße", "Café" | "strasse", "cafe" (no folding of umlauts or accents) |
| `CVE-2026-1234` | The [identifier](#identifiers) in any letter case, wherever it stands; `cve-2026` and `cve` also match it where words are indexed | `1234`, `cve 2026 1234`, `CVE-2026-12`, `CVE-2026-12345` |
| `zero-day` | "zero-day"; `zero`, `day` and `zero day` also match it | "zeroday" |
| `host.example.com` | The whole host name | `example.com`, `example` |

`and` is an ordinary word, not an operator. There is no prefix or wildcard search
(`patch*` searches for `patch`) and no Unicode normalization, so composed and
decomposed forms of the same letter differ.

#### Identifiers

An identifier is `CVE-`, four digits, `-` and 4 to 19 digits, or `GHSA-` and three
groups of four letters or digits, each behind a `-`. Letter case does not matter. In
the text and in the query, the hyphens U+2010 to U+2013 and U+2212 count as `-`. In
the text, a letter or digit (`A-Z`, `a-z`, `0-9`) directly before or behind it makes
a longer word, so `CVE-2099-0002` does not match `CVE-2099-00021`. A `-` or any other
character does not, so it matches the identifier inside `CVE-2099-0002-fix` or a URL.

A query term asks for an identifier if white space bounds it and it is exactly one
identifier, apart from punctuation around it (``- . , : ; ! ? ( ) [ ] { } < > ' "``
and the hyphens above). Only the `-` of the keyboard excludes a term. White space is
space, tab, line feed, carriage return, vertical tab, form feed and the Unicode space
and line separators U+00A0, U+1680, U+2000 to U+200A, U+2028, U+2029, U+202F, U+205F
and U+3000.
Such a term finds every document whose title or body contains the identifier.
Positions and the size limit of the word index do not matter.

| Query term | Behaviour |
| --- | --- |
| `CVE-2099-0002`, `cve-2099-0002.`, `(CVE-2099-0002)` | The identifier |
| `patch CVE-2099-0002` | The identifier and the word |
| `CVE-2099-0002 or GHSA-abcd-2345-6789` | Either one |
| `-CVE-2099-0002`, `-"CVE-2099-0002"` | Without the identifier |
| `"CVE-2099-0002"` | The identifier |
| `"patch CVE-2099-0002"` | A phrase. It needs word positions, see below |
| `patch,CVE-2099-0002`, `CVE-2099-0002-fix`, `pre-CVE-2099-0002`, a URL | Not an identifier term. The phrase rules apply and need word positions |
| `zero-day`, `cve-2026`, `CVE-2026-12` | No identifier. The word and phrase rules apply |

One document's index holds the first 30,000 distinct identifiers of its title and
body. A document with more carries the mark of a partial index. Results are ordered by
rank and then by document ID. The rank counts phrase occurrences with positions, so a
document that matches only beyond them ranks with 0.

Long documents have limits that cause silent misses for other terms. Quoted phrases
and hyphenated words need stored word positions. PostgreSQL keeps no positions beyond
16,383 and only the first 255 occurrences of a word. In a long list such as `item-1`
to `item-300`, the word `item` stops having positions after the 255th, and `item-256`
is not found. Single words without hyphens are still found.

The full-text index of one document holds at most 1,048,575 bytes. A long text with
few repeated words can need more, for example a long list of URLs or a long text in
Chinese. Its index then covers the identifiers and the first part of the title and
text, at least about 120,000 characters if they hold few identifiers. Words behind that
part are not found, and a query that excludes one of them still returns the document. A run of thousands of characters without a space,
such as a payload written as `4D-5A-90`, can be indexed in parts of about 50 characters.
Search for a single word of it, not for a section. The result does not mark a document
with such an index. `pipeline_status` counts these documents as
`partially_indexed_documents`. The stored text is complete, and `get_document` returns
it in parts. A single word of more than 2,047 bytes is never indexed or counted.

Angle brackets are punctuation like any other. The words of a literal `<script>` in a
report are indexed, and a query can contain it.

Both text extractors end a line at every block element, so an identifier in a table cell
or behind a heading stands alone. Two cases remain in which it is joined to the word
before it and is not found: the obsolete `xmp` and `plaintext` in a feed description, and
items that were stored before core 16 and that their source no longer publishes. See
[feed text](scheduled-acquisition.md) and [static HTML](static-html-acquisition.md).

In hybrid search these rules and operators apply to the lexical candidates only.
The semantic candidates ignore them, so a result can contain an excluded word. A
question in natural language often has no lexical match at all.

## Records and continuation

Search/assertion/source pages use `results`; briefings use `items`. They include
`pagination` with `scope`, `returned` and `state`. For continuation, merge
`pagination.next_page` selectors into the original arguments, preserving query,
filters, IDs and other fields. Do not derive the next selector from the requested
limit: byte budgeting can return fewer complete records. `page_offset` for search
and assertions resumes inside a fetched window when the maximum backend offset
has been reached. Always use the returned selectors, including their reset to zero.

| State | Meaning |
| --- | --- |
| `more` | Continue with `next_page` within the stated scope |
| `probe` | Continue to test the next bounded backend window; an empty page is possible |
| `complete` | Exhausted this stated scope; `next_page` is null |
| `window_limit` | Backend candidate/offset limit reached; `next_page` is omitted and corpus exhaustion is not established |

Pages are positional over a live ordered query, not a pinned snapshot. Concurrent
ingestion, review or retirement can change ordering between calls. Clients needing
a stable export require a separate future export contract. Search is limited to
the profile's advertised candidate/offset window: lexical offset 10,000, hybrid
offset 200, reranked offset 32. Limits are not recall or complete-corpus promises.
Source enumeration covers the first 1,000 ordered sources; `complete` means that
bounded scope is exhausted, not that no further configured source exists.

Whole records are retained; no assertion, quote or result row is silently truncated
or skipped by byte budgeting. Hybrid eligibility filtering occurs before backend
pagination: `omitted_candidates` explicitly counts fused IDs absent at the shared
hydration statement. Offsets apply to survivors; omission marks the response
degraded. No extra candidates beyond the bounded pools are fetched.
A single record that cannot fit yields `RESULT_ITEM_TOO_LARGE`.
Other oversized non-page envelopes yield `RESULT_TOO_LARGE`. These fixed errors
do not include source text or exception traces.

`list_sources` now returns a `results`/`pagination` envelope instead of a bare
array. `get_briefing` validates the complete stored product and live cited evidence
before projecting a page. It returns `content_scope=briefing_item_page` and keeps
the original full `briefing_id`; the page's serialized bytes do not hash to that
full product identity. Consumers must follow continuation to reconstruct items.
Each page includes `selection_coverage` for the entire verified product.
See [coverage and limitations](local-intelligence.md#briefing-coverage).
Consumers with closed response schemas must accept these added fields.

`list_sources` and `get_briefing` default to `offset` 0 and `limit` 20.
`list_sources` accepts offsets up to 1,000 and `get_briefing` up to 100.
`list_assertions` takes an optional `document_id` and an exact `subject` of 1 to
200 codepoints, with offsets up to 10,000. The `limit` maximum is 100.

## Assertion label bindings

Each assertion ID occupies one position in `list_assertions`, even when several
current heads reference that document. This rule applies before pagination and
to the accepted items in a new briefing. Identical quotations in two different
assertions retain their separate IDs and reviews.

`list_assertions` returns `ontology_version=assertion-proposals/2` and
`entity_resolution=not-performed`, including on empty pages. Each row contains
`subject_label_binding_id` and `object_label_binding_id`, replacing v1's
`subject_mention_id` and `object_mention_id`. Consumers must explicitly accept
v2 and use the new field names; there is no v1 alias or negotiation mode.
The seven tools, selectors and pagination contract are unchanged.

The identifiers still hash the same ordered JSON array of document ID,
quotation start/end codepoint offsets, role and proposal label. Renaming does not
change the hash value for unchanged inputs. It identifies a label in quotation
context, not a label-specific occurrence, resolved entity or verified statement.
Labels may be normalized or absent from the quotation. Shared quotation context
does not make the two roles identical; different documents, spans or labels have
different hash inputs. An identical label/role/document/span can be shared by
several assertions, so the binding ID is not a unique assertion ID either.

Existing stored assertions, reviews, briefing IDs and checkpoint formats are
unchanged. Both existing and new records use the v2 read projection. Review
state is still independent of label binding and does not authenticate a separate
reviewer. See [ADR-0051](adr/0051-honest-assertion-label-bindings.md).

## Document text and evidence

`get_document` returns `text_sha256` for the full normalized UTF-8 body and
`text_start` (inclusive) and `text_end` (exclusive) for the returned slice.
Offsets count Unicode codepoints from zero. The end may split a user-perceived
character. A request past the end returns an empty range at the text length.
`offset` defaults to 0 (maximum 1,000,000) and `size` to 8,000 (maximum 16,000).
`next_offset`, in Unicode codepoints, is set whenever text remains after the
returned slice and is null at the end. If the requested text would exceed the byte
cap, the slice is shorter than `size`. Continue from the returned
offset with the same document ID. A hash verifies the complete stored body before
the page is produced, not just the returned prefix. It does not verify the truth
of its content. Metadata that cannot fit even with a nonempty text prefix yields
`RESULT_ITEM_TOO_LARGE`.

Evidence, status and returned document content remain explicit disclosures to the
MCP client. Read-only access does not anonymize them. Keep private credentials,
source configuration and writable evidence out of the client process. SDK protocol
tests do not establish compatibility with every independent assistant client.

## Errors

A failed known-tool call returns a tool result with `isError` true and the text
`{"error":"CODE"}`. Backend messages, paths and DSNs are withheld; inspect database
logs privately.

After rate admission, an unknown tool returns the JSON-RPC error `-32602` with
the fixed message `Unknown tool` and no data. It does not echo the supplied name.
Malformed protocol parameters retain the SDK's protocol error handling. An SDK
exception raised by a known tool's backend is sanitized as `BACKEND_UNAVAILABLE`;
it cannot inject its own protocol error or private diagnostic.

| Code | Meaning and action |
| --- | --- |
| `INVALID_ARGUMENTS` | Arguments fail the advertised schema |
| `MCP_RATE_LIMITED` | This server's token bucket is empty. Slow calls and allow tokens to refill |
| `MCP_BUSY` | The outstanding backend-read limit is reached, including cancelled calls whose work has not finished. Retry after work exits |
| `INVALID_QUERY`, `INVALID_SEARCH_FILTER` | Blank or NUL-containing query; bad source ID, timestamp or interval |
| `INVALID_PAGE` | `page_offset` lies beyond the fetched rows. Use the returned `next_page` unchanged, or restart |
| `DOCUMENT_NOT_FOUND`, `SNAPSHOT_NOT_FOUND`, `BRIEFING_NOT_FOUND` | Unknown ID, or no longer visible (for example retired or expired) |
| `BRIEFING_STALE` | A cited assertion is no longer accepted and current. Build a new briefing |
| `EVIDENCE_UNAVAILABLE` | The evidence object cannot be opened. Check `OW_EVIDENCE_ROOT` and read access |
| `EVIDENCE_INTEGRITY_MISMATCH`, `INVALID_EVIDENCE_OBJECT` | Stored bytes or object type are wrong. Stop relying on the store and investigate ([recovery](recovery.md)) |
| `BRIEFING_INTEGRITY_MISMATCH`, `BRIEFING_EVIDENCE_MISMATCH` | The stored briefing does not agree with its ID, format or cited evidence |
| `RESULT_ITEM_TOO_LARGE`, `RESULT_TOO_LARGE` | One record, or the envelope, exceeds 65,536 bytes. Request `references` or a smaller slice where possible |
| `RETRIEVAL_UNCONFIGURED`, `RETRIEVAL_MIGRATION_REQUIRED` | Retrieval is not installed or has no active generation, or the installed profile is older than version 6. Follow the [matched-binary upgrade procedure](local-retrieval.md#provision-and-configure) before using an older profile |
| `RETRIEVAL_STATUS_UNAVAILABLE`, `RETRIEVAL_MIGRATION_MISMATCH` | The recorded-version projection cannot be read, or its version/history is invalid or incompatible. Stop and investigate the owner, exact grants and matching binary; do not infer a version from table/view presence or repair grants automatically ([local retrieval](local-retrieval.md)) |
| `INCOMPATIBLE_GENERATION`, `INCOMPATIBLE_EMBEDDING_SPACE` | The active generation does not fit the configured encoder ([local retrieval](local-retrieval.md)) |
| `ENCODER_INPUT_TOO_LONG`, `RERANK_INPUT_TOO_LONG` | Shorten the query. For the reranker, one stored candidate can also cause it ([local retrieval](local-retrieval.md#admission-and-failure-contracts)) |
| `INFERENCE_BUSY`, `ENCODER_COALESCING_BUSY`, `ENCODER_WAIT_TIMEOUT` | Local inference capacity is in use. Retry later |
| `INFERENCE_OUTCOME_UNKNOWN`, `INFERENCE_LOCK_UNSAFE` | See [inference markers](inference-marker-safety.md) |
| `MODEL_INTEGRITY_MISMATCH`, `TOKENIZER_INTEGRITY_MISMATCH` | A model file no longer matches its manifest |
| Other codes containing `ENCODER`, `RERANK`, `EMBEDDING` or `INFERENCE` | Local runtime failed, timed out or returned an invalid result. There is no fallback |
| `LIFECYCLE_BUSY` | Maintenance holds the database admission lock. Retry later |
| `BACKEND_UNAVAILABLE` | Anything unclassified, including database errors and statement timeouts |

The CLI `search` command prints the same codes on standard error. It reports an
out-of-range page as `INVALID_PAGE` or `INVALID_RERANK_PAGE`.
