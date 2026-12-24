# Implementation backlog

The goal is a self-hostable, source-configurable workbench that acquires,
preserves, enriches and retrieves evidence, produces cited intelligence and
serves it through scoped MCP reads. Local inference must be useful and measured.
Cloud support must stay optional, policy-controlled and accountable. A new
installation must reproduce its documented profile without private prototype
files. This is integration engineering, not a claim of original model research.

This ledger holds unfinished work only:

- [STATUS](../STATUS.md) states what is implemented and tested.
- The [audit of 2026-12-24](testing/repository-audit-2026-12-24.md) holds the
  evidence for most items below.
- The [roadmap](../ROADMAP.md) groups the same work by profile.
- The [prototype comparison](prototype-lessons.md) is a source of intent. It is
  never a correctness oracle or a source of public fixtures.

## Use this ledger

| Field | Meaning |
| --- | --- |
| ID | Stays with the item and is never reused |
| P1 | Fix first, judged by effect and likelihood. At ordinary dataset sizes a core command or a shipped unit loses or blocks work, hides a record or match, or spoils the health result, and no supported command repairs it. Or a missing decision blocks several items |
| P2 | Needed before the affected profile is adopted or scaled. This includes faults that need a larger dataset or an optional route without a unit |
| P3 | Improvement, or work that waits for a trigger |
| S | One focused change without a schema change or ADR |
| M | A schema change, an ADR or several components |
| L | Several increments; split it before starting |

Priorities and sizes come from the 2026-12-24 review. They are proposals until the
owner accepts them. Code names were checked at commit `e9482111`; confirm them
before editing.

An item closes when its "Done when" condition holds and named evidence for one
exact revision shows it. Remove the item in the change that updates STATUS and the
runbook. More regression tests do not close a full scenario, and a closed item does
not make a profile ready for operational use. A new item needs the current
behaviour, its observable consequence and a condition that can be checked.

## Next increments

1. INF-1 with INF-2. Both lose queued jobs that were never sent. CLD-7 asks the same
   question for the remote route.
2. ACQ-1. One unstorable item can stop a source.
3. ACQ-4, then RET-1 with RET-3. Identifier search returns wrong empty results today.
4. EVD-1. One killed writer stops all new evidence.
5. JOB-1 with JOB-6, and OPS-10. The health result becomes usable as a signal.
6. REC-2, then the first step of REC-1.
7. ACQ-2, ACQ-3 and ACQ-5 as one acquisition hardening change.
8. OPS-1, OPS-9, SEC-2 and SEC-4. SEC-2 edits a workflow and needs its own
   approval.

BRF-1 is an owner decision and can proceed in parallel. It blocks BRF-2, BRF-3,
BRF-5, INF-4, RET-4 and RET-9.

RET-1, RET-6, RET-8, ACQ-1, ACQ-7, JOB-1, JOB-6 to JOB-8, INF-2, CLD-2, CLD-7, REC-1
and REC-7 are among the items that can need an additive migration. Combine
compatible ones: every schema version needs its own recovery evidence, and existing
checkpoints restore only into a compatible schema.

## Priority 1

### INF-1: Refused admission consumes the enrichment queue

P1, M. `intelligence.enrich_once` claims a job before `inference_state.admission`
can refuse it. While an uncertain-work receipt is unresolved, each timer tick or
`enrich work-once` fails one more queued job with the terminal code
`INFERENCE_OUTCOME_UNKNOWN`, although nothing was sent. `tests/test_local_api.py`
and `scripts/test_reference_deployment.py` currently assert that second failure. A
job left running by a killed worker is also sent again after its lease once the
receipt is resolved.

Done when: with an unresolved receipt a tick sends nothing and leaves every queued
job ready with unchanged attempts, both assertions require that, and the behaviour
of a reclaimed running job is decided and tested. Until then,
[stop the timer](local-inference-api.md#ambiguous-outcome-and-explicit-resolution)
when a tick reports the code.

### INF-2: An inference outage consumes the enrichment queue

P1, M. A worker claims the job before it contacts the backend. An unreachable local
API, a failed model probe, a missing credential or CA file or an unsafe lock path
then fails the job terminally. So do probe HTTP errors in the native adapter. A busy
lock or an unreachable native server uses one of five attempts. The shipped timer
starts a tick about 30 s after the last one ended, and a tick stops at its first
failed job. An outage therefore costs about 100 queued jobs an hour, and no command
requeues them (JOB-1).

Done when: backend and configuration failures before submission leave the job ready
with unchanged attempts, for both adapters, and end the tick. Refusals of the job
itself, such as a denied data class, stay terminal. The worker trigger refuses to
lower an attempt count, so this needs a check before the claim or an additive
migration. Until then, [stop the timer](local-inference-api.md#enqueue-and-work)
before you stop the inference server.

### ACQ-1: Text that PostgreSQL cannot store stalls its source

P1, M. `ow.documents.search_vector` is a generated column. PostgreSQL refuses a
`tsvector` above 1,048,575 bytes, which text inside the 1,000,000-code-point limit
can reach. `contracts.DocumentInput` and `api_parser` also accept NUL, which a
PostgreSQL text column cannot hold. The insert then fails as
`BACKEND_UNAVAILABLE`, `COLLECT_BACKEND_FAILURE` or `API_BACKEND_FAILURE`. While the
publisher keeps serving that item, nothing behind it in the feed is accepted. On the
API path, nothing on that page or on any later page is accepted.

Done when: NUL is refused before any evidence write with a content code, oversized
index text has a fixed per-item outcome or a bounded indexed prefix, the rest of
the feed or page proceeds, and native tests cover import, feed, HTML and API paths.

### ACQ-4: Text extraction hides identifiers from search

P1, M. Both text extractors join words across some block elements. The feed
extractor `text.html_text` breaks lines only at the start of `p`, `br`, `div`, `h1`,
`h2` and `li`. It stores `<p>Fixed.</p><h3>CVE-2099-0002</h3>` as
`Fixed.CVE-2099-0002`, and identifier search does not find that document. In a
three-row table without white space between the tags, where each row ends in a word,
search found only the first identifier. `html_parser._BREAKS` omits elements such as
`dl`, `dt`, `dd`, `figure`, `main` and `hr`. Quotations carry the joined word too.
The raw evidence is unchanged.

Done when: both extractors break at the start and end of every block element under
new extractor versions, native tests find an identifier inside a table, a heading
and a definition list, and a recorded plan covers the state reset and the
re-versioned items.

### RET-1: Exact identifier search misses stored identifiers

P1, M. `search_documents` parses an identifier such as a CVE number as a phrase
over the `tsvector`. PostgreSQL stores at most 256 positions for one lexeme and no
position above 16,383 ([limits](https://www.postgresql.org/docs/18/textsearch-limitations.html)).
In a synthetic document with 600 CVE identifiers, production search found the first
255. Identifiers that first appear after position 16,383 were not found. An empty
result therefore does not show that an identifier is absent.

Done when: lexical search and the lexical candidates of hybrid search find every
identifier in a synthetic 600-CVE document and an identifier that first appears
after position 16,383. Neither matches a document that lacks the queried
identifier. Regression tests cover CVE and GHSA forms, and the backfill for stored
documents is decided.

### EVD-1: One abandoned staging file stops new evidence

P1, M. A process killed inside `EvidenceStore._put_admitted` can leave a `.staging-`
file. `EvidenceStore._allocation` and `garbage_collection.plan` refuse a store that
contains one, so every new object and every garbage collection plan fails. Only a
[manual procedure](garbage-collection.md#abandoned-staging-files) exists.

Done when: a journaled command under exclusive admission removes or quarantines
only abandoned staging names, and killed-writer tests before and after the link
show that writes and garbage collection resume.

### JOB-1: Failed jobs cannot be listed, requeued or acknowledged

P1, M, additive migration and ADR. The CLI can inspect one job by ID or cancel a
ready or running one (`Jobs.cancel`). Nothing lists failed jobs, requeues one or
records that an operator has handled it. `health` counts every failed row, so an
exceeded `max_failed_jobs` stays exceeded until the owning document is retired and
purged.

Done when: a bounded listing by kind and error code, an append-only acknowledgement
and a fenced requeue exist, health treats acknowledged jobs by a documented rule,
and native tests deny the new authority to workers and readers.

### JOB-6: Chunk events stay pending

P1, M. Each processed document adds a ready `document.chunked` job that nothing
claims. It counts towards the pending threshold in `health` until an operator
cancels it, retires its document or sets a retention deadline that has already
passed. A restore turns each job that is still ready into a failed job, which then
counts towards the failed threshold.

Done when: a consumer or a terminal disposition exists, and the pending count
returns to zero after all supported work.

### REC-1: Whole-dataset ceilings block purge and checkpoint

P1, L. `record_purge` inventories the whole dataset and stops at 10,000 rows, 16 MiB
of metadata or a 4 MiB plan. That is about 1,100 processed one-chunk documents at
nine rows each. Every collection run also adds one `ow.collection_runs` row that
nothing removes, so one source at the default interval of 900 s reaches the purge
ceiling in about 104 days. `recovery` stops at 100,000 rows, 32 MiB of metadata,
64 MiB of objects or a 128 MiB bundle. Nothing warns before a ceiling is reached.
Past the purge ceiling no supported command can shrink the dataset.

1. Report usage against every ceiling in `health` or `diagnose` (S).
2. Let purge inventory only the closure of its target (M).
3. Bound or prune collection run history without losing its evidence references (M).
4. Stream or segment checkpoints, with an ADR (L).

Done when: purge plan and apply, checkpoint and restore pass installed tests at a
declared corpus and collection history above the current ceilings, and usage is
reported.

### REC-2: A retired record cannot be held

P1, M. `lifecycle.apply` refuses a hold on a tombstoned key and
`lifecycle._validate_state` rejects a history that contains one. The
`DOCUMENT_HELD` refusal in `record_purge._closure` therefore cannot occur for a
retired target. A preservation need that appears after retirement cannot veto the
SQL purge.

Done when: hold and release work on retired records that are not yet purged, policy
replay accepts them, and a native test shows retire, hold, then plan and apply
refused with `DOCUMENT_HELD`. Until then, place holds before retirement.

### BRF-1: Numeric quality targets

P1, M, owner decision. The [retrieval profile](profiles/retrieval.md) and the
verification plan require numeric relevance, citation, abstention and omission
targets before a candidate model is evaluated. The only recorded numbers gate the
[public diagnostic](local-quality.md#frozen-public-inputs). None are accepted for
model adoption, and none exist for citation coverage, extraction coverage or
omission.

Done when: an ADR fixes recall, nDCG, exact-identifier, extraction, citation,
abstention and omission thresholds per language, the regression tolerance, the
lexical baseline and the custody of the held-out cases before any candidate is run
on those cases.

## Workstreams

Each row states the current gap and the condition that closes it. The
[coverage table](#requirement-and-scenario-coverage) names the requirements and
scenarios that a workstream owns.

### Jobs and orchestration

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| JOB-2 | P2, S | A login with a worker role but no matching `ow.worker_kinds` row passes `Database.validate_worker` and fails at claim as `BACKEND_UNAVAILABLE` | A fixed code names the missing registration, with a native test |
| JOB-3 | P2, S | No test fails if the lease-ownership check on worker updates or the worker event-scope trigger is removed | Native negatives: a second login of the same kind cannot update a job claimed by the first, and a worker cannot insert `ow.job_events` for a kind outside its scope |
| JOB-4 | P3, L | Enqueue commands and bounded workers exist. Dependency scheduling, automatic backfill and a reviewed producer retry and reset contract do not | E25, E26: killed steps resume from a durable prerequisite. A bounded backfill and a reviewed producer retry and reset contract exist, with tests. Operation identity, terminal history and uncertain admission survive. Acquisition counts never imply downstream completion |
| JOB-5 | P3, M | Component roles see operational rows of other kinds. No quota limits one component's connections, WAL or temporary space. [Any login](deployment.md) can hold the lifecycle lock and stop new sessions | Each residual is either enforced and tested or recorded in the STPA with its operator control |
| JOB-7 | P3, M | `ow_writer` still holds write grants on `ow.chunks`, `ow.enrichments`, `ow.assertions` and `ow.remote_operations`, although separate worker roles exist | An additive migration revokes unused grants with direct-SQL denial tests, or an ADR records why the operator role keeps them |
| JOB-8 | P3, M | Import, observation recording, enqueue, index build and activation, and briefing creation share the one `ow_writer` role. A login issued for one of them can run them all. The [target architecture](architecture.md#structure-and-authority) splits these identities | Each producer has its own SQL role with denial tests, or an ADR records which commands share a role and why |

### Acquisition and parsing

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| ACQ-2 | P2, S | `feed_parser.parse` accepts entries that share an identity but differ in content. Each changed container then adds versions and jobs for all of them | A two-collection test shows a fixed code or deterministic deduplication without growth |
| ACQ-3 | P2, S | `api_acquisition.collect_api` caps an oversized `Retry-After` silently and records `SOURCE_HTTP_ERROR` | API runs record `SOURCE_RETRY_AFTER_CAPPED`, as feeds do |
| ACQ-5 | P2, S | `fetch.public_addresses` admits 192.88.99.0/24 and 168.63.129.16, and 3fff::/20 on Python 3.12.3. No test follows a redirect to a private address | Explicit deny ranges and tests on both LTS runtimes, including CGNAT, NAT64, 6to4, Teredo and a blocked redirect hop without a second connection |
| ACQ-6 | P2, M | The API unit allows 60 s and the adapter at most 120 s. On the audit VM 1,600 KEV entries took about 20 s and 10,000 did not finish. Admission is all or nothing | A measured first ingest of a current-size catalogue on a named profile, and a recorded choice between a higher limit and faster or resumable admission |
| ACQ-7 | P2, L | Acquisition records no machine-readable rights signals. API and static HTML sources need an operator rights declaration. RSS and Atom sources need none | Robots rules (RFC 9309) and text-and-data-mining reservations are stored with the snapshot, and a fail-closed disposition applies before indexing or enrichment. RSS and Atom sources need a declaration too, or the exception is documented. Track the IETF AI-preference drafts before fixing the format |
| ACQ-8 | P2, M | A feed that turns empty is recorded as a success. A static page that changes to a valid error or consent page replaces the current version. Truncated and unparseable input is already refused | E19, E40: synthetic tests show a distinct outcome for an empty feed after a non-empty one and for a static page that turned into an error or consent page, and that such a page does not replace the current version |
| ACQ-9 | P2, M | Compressed responses are refused | E10: decoded size, ratio and time are bounded for supported encodings, or an ADR makes refusal final |
| ACQ-10 | P2, S | Rate limits are per source and due times have no jitter. Two sources on one host do not share a limit. `Retry-After` on a redirect is ignored by documented choice | A per-host policy and redirect advice apply across sources, with tests |
| ACQ-11 | P2, M | Acceptance uses loopback fixtures. Internet DNS, public PKI, operational TLS and real provider contracts are unverified | An operator-run procedure and a sanitized receipt format exist, and one dated receipt covers internet DNS, public PKI and one real provider contract. CI still contacts no source |
| ACQ-12 | P3, S | API failures lose detail: child parser codes become `API_PARSE_FAILED`, source file errors appear as `MODEL_CONFIGURATION_*` and a token endpoint 5xx other than 503 as `OAUTH_TOKEN_REJECTED` | Allowlisted child codes pass through, API and cloud policy files have their own codes and a token endpoint 5xx other than 503 maps to `OAUTH_UNAVAILABLE` |
| ACQ-13 | P3, S | The API cursor profile hashes every source field. Changing an interval drops the cursor and a server's `Retry-After` | Interval changes keep continuation and due time, and existing profiles stay compatible or their reset is documented |
| ACQ-14 | P3, S | The secure development rules ask to reject numeric host encodings. The code resolves them and checks the address | Either the refusal or a revised rule, with tests |
| ACQ-15 | P3, L | No JSON-LD, XML, ZIP or PDF extraction | E20: one format per increment, with resource bounds and hostile fixtures |
| ACQ-16 | P3, L | HTML collection takes one static page. There is no article selection and no JavaScript rendering | Selection keeps original coordinates. Rendering runs only in an explicit isolated profile |
| ACQ-17 | P3, L | No mTLS or private-key client authentication, OAuth grant other than client credentials, POST search, paid-query accounting, query-disclosure policy, isolation of restricted content, webhooks, streaming, or provider-specific cursors and watermarks | Each listed contract has its own row, closed by synthetic fixtures and an ADR, or a recorded decision not to build it |
| ACQ-18 | P3, L | The only specialist adapter is the `cisa-kev/1` format mapping. No other schema can be mapped without new code | R52: a second schema uses the same schema-bound mechanics with external source mappings and no personal, employer or watchlist defaults |

### Evidence store and recovery

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| EVD-2 | P2, M | A garbage collection plan refuses a store with more than 10,000 directory entries or 64 MiB of candidates, while `evidence.MAX_STORE_OBJECTS` admits 100,000 | Plans stop at the bounds and resume, and a native plan and apply succeeds above 10,000 entries |
| EVD-4 | P2, M | Every new evidence object lists and stats the whole store under one lock. A synthetic probe took about 34 ms per new object at 10,000 objects and 160 ms at 50,000. [ADR-0064](adr/0064-security-scan-control-boundaries.md) records the linear scan but no measured limit | The cost of a new object no longer grows with the object count while both budgets still hold, or a measured object limit is documented for a named profile. Concurrent writer and budget tests pass |
| EVD-3 | P3, S | A write that finds an existing object returns without syncing its directory, so metadata can commit before another writer's directory entry is durable | The existing-object path syncs the shard and root directories before metadata commits |
| REC-3 | P2, S | Restoring reviews or domain observations needs the schema owner or a superuser. Another login fails late with `BACKEND_UNAVAILABLE` and leaves the new object directory behind | A fixed code refuses the login before any filesystem write, with a native test |
| REC-4 | P2, S | Ingestion and lifecycle changes are unbounded, but policy export stops at 32 MiB, 100,000 rows or revision 100,000. Past that no checkpoint is possible and nothing compacts the history | Every write that adds a policy row or revision, ingestion included, is refused at the bound with `LIFECYCLE_LIMIT_EXCEEDED`, or policy export, checkpoint and restore accept the larger history |
| REC-5 | P3, M | `purge apply` cannot replay a recorded receipt once replay admission fails. Only a full `lifecycle export-policy` or SQL still shows it. Jobs quarantined by a restore have no disposition | A bounded receipt read exists. Quarantined jobs are handled by the JOB-1 listing and requeue, or by a separate reviewed command with a recorded reason. Needs JOB-1 |
| REC-6 | P3, S | The "held" purge test never retires its target and accepts any `WorkbenchError` | It asserts `PURGE_RETIREMENT_REQUIRED`. The `DOCUMENT_HELD` case arrives with REC-2 |
| REC-7 | P3, M | Three findings open since 2026-10-18: `document_heads` does not bind the head to its source and external ID, database lock waits other than the lifecycle and settlement locks time out without a distinct code, and `migrate` hashes decoded migration text while recovery hashes bytes | Each is fixed or accepted with a reason |
| REC-8 | P3, M | Checkpoints are manual, unencrypted and not copied off the host. No recovery point or recovery time target is set. The minimum policy revision for a restore is an operator input, and no tool records or checks its independent custody | Scheduled, encrypted checkpoints are copied off the host. A restore drill that includes a failed restore and a restart meets recovery point and time targets that the operator accepted. An independent record holds the policy revision that a restore must reach |
| REC-9 | P3, L | No erasure across backups, exports or provider copies, no backup expiry, no separation of documents that share a feed container, no way to locate records about a person, no adoption of older bundle formats, and no point-in-time or full-host recovery | E13, E45, E48 for recovery and deletion, one increment each. Every other listed limit is implemented with its own test or recorded as accepted with a reason. A logical suppression or an SQL purge never proves erasure of all copies |

### Retrieval

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| RET-2 | P2, M | A query over the encoder token budget, or a busy, timed-out or unavailable encoder, fails the whole hybrid search. A busy or failed reranker, or one stored document over its budget, fails every reranked search that reaches it (`encoder_process`, `rerank_process`). The labelled lexical fallback of the [retrieval profile](profiles/retrieval.md) does not exist (R31) | An ADR defines query, per-candidate and outage handling, including no change. A permitted fallback is labelled as degraded and never uses cloud, with service tests for over-budget, busy and failed inference |
| RET-3 | P2, S | No test covers multi-term, operator, identifier, German, position-limit or token-overflow behaviour of production search | Installed-reader cases fix each documented rule in the [read contract](mcp-read-contract.md#lexical-matching) and the two token-budget refusals in [local retrieval](local-retrieval.md#admission-and-failure-contracts) |
| RET-4 | P2, L | The `simple` configuration has no stemming, compound splitting, folding or Unicode normalization | An ADR compares approaches, including no change, against a frozen English, German and identifier set. The chosen approach is implemented and meets the declared targets on that set, or no change is recorded as an accepted limit. Needs BRF-1 |
| RET-5 | P2, L | One generation holds at most 1,000 documents (`vector_index.MAX_CORPUS_DOCUMENTS`), 2,000,000 code points and 4,096 chunks per build. There is no incremental or resumable backfill, no persistent cache and no approximate index | E21 to E24 at a declared corpus above these limits: restart during backfill, atomic activation, rollback to a usable previous generation across an upgrade, isolation under source and workspace filters, frozen relevance cases, and measured recall against the exact oracle. A persistent cache binds its keys to scope and generation and is invalidated on change, or is recorded as not needed. The untyped vector column needs one partial expression index per embedding space. Pin pgvector and its iterative-scan settings in the oracle |
| RET-8 | P2, M | No command removes superseded, failed or abandoned retrieval generations. Their members and vectors count against the purge and checkpoint ceilings (REC-1) | A bounded command removes inactive generations outside a declared rollback set, under lifecycle admission, with native tests for the active pointer, a running build, holds and purge |
| RET-9 | P2, M | Hybrid search returns the nearest indexed documents even when none is relevant. The public diagnostic failed its unsupported-query abstention target. Needs BRF-1 and BRF-2 | An ADR chooses an answerability rule, including no change, fitted on development cases only and measured on held-out cases against the BRF-1 abstention target |
| RET-6 | P3, M | A generation does not record the ONNX Runtime, Tokenizers library or application version that produced it | The versions are stored and a rebuild rule is documented |
| RET-7 | P3, M | Vectors and chunk sets written before the custody and output checks were added are not requalified, and matching metadata is not evidence of who produced them. `index build` rebuilds current vectors and a new `chunk enqueue` operation verifies one document. No command checks all retained chunk sets, and a conflicting embedding registry row has no reconstruction path | One bounded command verifies the chunk sets of all visible retained documents and reports matches and conflicts. The runbook states how to rebuild vectors, including after a registry conflict |
| RET-11 | P3, S | Setup states of the retrieval profile are hard to tell apart. A hybrid search before the first `migrate-retrieval`, and `migrate-retrieval` under a login that may not create the extension, both report `BACKEND_UNAVAILABLE`. A profile without version 5 still reports `ready`, although `ow_writer` then keeps broader update rights | Each state has a fixed code and the profile check compares the installed version, with native tests |
| RET-10 | P3, L | Chunks ignore document sections, and a search uses one encoder | Section-aware chunking and a second encoder are each adopted or rejected against a frozen set |

### Local inference and models

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| INF-3 | P2, M | The native test fixture is pinned to llama.cpp `620d2225` (b11669), which published CVEs affect | Revision, archive digest, CI build, test constant and document links move together to a newer build, with passing native tests and a dated advisory review that lists each CVE still in range. Candidate: v1.2.0 (b13368). It stays in range of two CVEs in the RPC backend, which CI does not build, and no fixed build is established for CVE-2026-116467 |
| INF-7 | P2, S | Encoder and reranker children hash and load the model inside a fixed 45 s deadline. The native generator hashes the model file on every call inside `timeout_seconds` (at most 120). A hash that outlasts it fails the job terminally with `FETCH_DEADLINE`. Larger artifacts have not been measured | Model verification has a measured and configurable budget for adopted sizes, and an expired budget reports an inference code |
| INF-4 | P2, L | No encoder, reranker or generator is adopted. One pinned Apache-2.0 encoder ran on the public diagnostic, where it tied with a token-overlap baseline and failed the abstention target. No reranker or generator has been measured. Tests use synthetic weights. Needs BRF-1 and BRF-2 | E23, E24, E34, E35, E41: pinned artifacts with licence and provenance, held-out CPU results against the declared targets, upgrade probes, a scoring rule if the chosen reranker returns several logits, no implicit download and no model-supplied code |
| INF-5 | P3, S | `LocalGenerator.reconcile` lets socket errors escape as configuration or backend codes | Missing and dead sockets report `INFERENCE_UNAVAILABLE` |
| INF-6 | P3, M | The native identity check reads `/proc/PID/exe`. The server must therefore share the worker's user and group, or the worker needs `CAP_SYS_PTRACE`, although the manifest offers a separate `peer_uid` | A separate server account works with a least-privilege check, or `peer_uid` must equal the worker's own |
| INF-8 | P3, L | Admission is one cooperative lock, by default a per-user file in `/tmp`, shared by search encoding, reranking and generation. A busy lock refuses hybrid search. There is no queue, fairness rule, memory budget, out-of-memory policy, drain or declared GPU profile | E36, R41: queue and resource limits are measured and enforced, a stated rule orders interactive and batch work, out-of-memory and drain have tested outcomes, and no resource is reused before a killed or stuck worker is confirmed gone. A GPU profile names its hardware, or is recorded as not offered |
| INF-9 | P3, L | The local chat API is tested against fixtures only. Embedding and reranking APIs, streaming, DNS endpoints, service discovery and cross-host resource control are absent | E35: real server deployments are qualified, including probed capabilities, disabled forwarding, chat template and context limits, and explicit incomplete, refusal and cancel outcomes. Each absent feature is built with fixture tests, or an ADR defers it. An operator's qualification is not proof of local execution |
| INF-10 | P3, M | There is no model discovery, no detection of alias drift or deprecation and no promotion gate. Provider evidence and pricebook dates have no age limit | R45, E41: discovery never changes an active route, and promotion needs recorded capability, licence, sovereignty, quality and cost dispositions |

### Enrichment, graph and context

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| ENR-1 | P2, L | Extraction refuses documents above 16,000 code points, and briefing validation has the same limit | Bounded multi-part extraction keeps original coordinates, removes duplicates and has a budget per document. Briefing creation and reading accept citations from longer documents |
| ENR-2 | P3, L | Assertions carry one quote and proposed labels. There are no label-specific spans, entity aliases, merges or contradictions | E27, E28: each label has its own support, merges can be reversed and conflicting evidence stays visible |
| ENR-3 | P3, L | No workspace notes, decisions or deadlines | R48, E30, E39: actor, sensitivity, provenance and retirement are explicit, and retired context is absent from retrieval and model packets |
| ENR-4 | P3, S | A review does not lock the document head, so a review can commit after a newer version | The lock is taken, or the stale receipt is recorded as accepted behaviour |
| ENR-5 | P3, M | The database separates the [reviewer credential](reviewer-authority.md). It cannot show that a person reviewed independently, actor names are not authenticated and review has no authorization per workspace | For one adopted deployment, a documented review and custody procedure names an operator-authenticated audit identity, and legacy reviews are requalified. Review authorization per workspace is enforced with a negative test or recorded as not needed |
| ENR-6 | P3, S | No stated policy for quotes and context in other languages | A policy with multilingual E27 cases |
| ENR-7 | P3, L | There is no analyst workflow that reads evidence and proposes typed results. Needs JOB-4 | R33, E44: it has read tools only, its proposals pass the same validation as other output, and hostile source text gains no authority |

### Briefings and quality

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| BRF-2 | P2, L | The frozen diagnostic is public and self-authored. Needs BRF-1 | E24, E29: independently labelled English and German cases under separate custody cover citation support and refutation, relevance, abstention, omission and source diversity |
| BRF-3 | P3, L | Briefings are cited digests without topic selection, source-family independence, diversity or explicit omissions. Needs BRF-1 and BRF-2 | E29 against the BRF-1 targets. Constant-model output or a model grading itself cannot pass |
| BRF-4 | P3, M | Output has no label for generated text | A label bound to the exact output hash records generation, human review and the responsible person. A later model edit voids the review. This matters if generated text is published to inform the public on matters of public interest (AI Act Article 50(4), second subparagraph; Commission guidelines C/2026/6005) |
| BRF-5 | P3, L | Briefings quote accepted assertions. No model writes an analysis from them. Needs BRF-1 and BRF-2 | E29 with real local inference: each consequential statement cites supporting evidence, unsupported output abstains and a deterministic digest used as fallback is labelled |

### Vulnerability intelligence

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| VUL-1 | P2, M | The `advisory` envelope requires a CVE ID and refuses a multi-line description. EPSS observations have no model version | A second envelope version keeps CVE-less and GCVE identifiers under namespaced IDs, has a defined mapping for multi-line descriptions, refuses rather than rewrites what it cannot hold, records the EPSS model version and never compares scores across models |
| VUL-2 | P3, L | Only KEV has an adapter and a read-only projection. Needs VUL-1 | E31, E40: CVE, vendor, OSV, EPSS and KEV observations persist with source, time, revision and retraction. Do not rely on NVD enrichment for every CVE |
| VUL-3 | P3, L | No mapping to installed software | E32: known affected, unaffected and unknown cases per ecosystem, using PURL, VERS, OSV ranges, CPE and VEX. Presence in a catalogue never means exposure |
| VUL-4 | P3, M | No prioritization policy | R37: urgency comes from explicit configuration with a rationale, never from catalogue presence or a score alone |
| VUL-5 | P3, M | A reviewer gets digests and a removal count for a [domain observation](domain-observations.md), not its content | A reviewer-only command prints verified differences and removals |
| VUL-6 | P3, M | Advisory evidence spans are checked against stored bytes only in the KEV projection. There is no JSON or STIX export of advisories | A record is accepted for storage only when each span exists and decodes in its snapshot, and each added export format passes real schema and semantic tests |

### Regulatory intelligence

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| REG-1 | P3, L | Observation history is offline. There is no model of instruments, articles, annexes, consolidations, corrigenda, legal status or date types | R38, E33: CELEX and ELI identities, separate adoption, publication, entry-into-force, application and transposition dates, and relations for amendments. A proposal never changes an in-force value |
| REG-2 | P3, L | No official source adapter, access windows, completeness checks, procedures, publication families, national differences or evidence dossiers. Needs REG-1 | R39, E33, E40: at least one official source adapter records its access window and completeness result. Synthetic multilingual instruments cover changed dates and text, corrigenda, procedures, publication families and national differences. Dossiers cite their evidence. Partial sources stay marked partial, uncertain mappings stay unknown and no output states compliance |

### Governed cloud and accounting

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| CLD-7 | P2, M | A worker claims the job before the route decision and the send. A missing or unsafe credential, an exhausted cap or a refused connection then fails the job terminally although nothing was sent. `tests/test_cloud.py` asserts this for denials, and no command requeues the job (JOB-1) | A recorded decision names which remote codes with nothing sent keep the job ready with unchanged attempts, and what happens to the job after a route edit. Refusals of the job itself, such as a denied data class, stay terminal. Native tests cover both, and the denial test matches the decision |
| CLD-1 | P3, S | `GovernedGenerator.generate` always sends temperature 0 and `max_tokens`. OpenAI documents `max_tokens` as deprecated and incompatible with its o-series models | The route declares which request parameters it supports, as part of its identity, and the adapter sends only those. An output limit is always sent. A route without the declaration keeps its identity and request |
| CLD-2 | P3, S | The model that the provider reports is neither checked nor stored | It is stored with the attempt, or a mismatch is refused when the route asks for strict identity |
| CLD-3 | P3, L | The dispatcher has its own database role but no service template, egress boundary, workspace authorization, release packets, fallback graph or route audit | A dispatcher unit with an egress boundary passes service acceptance. Workspace authorization, release packets, fallback edges and route audit each have tests, or an ADR defers them. The denial and authority cases of E37 and E44 pass, and no escalation is silent |
| CLD-4 | P3, L | One compatible chat-completions route. No native vendor adapters or streaming | E37, E38 against fixture servers. A smoke test with a real provider is a separate activity that must be enabled explicitly |
| CLD-5 | P3, L | Settlement is manual. There is no invoice import, reconciliation, correction, or cached or reasoning token category. The ledger keeps the policy digest, but not the price or price date it used | R46, E38, E42: imported provider evidence reconciles to attempts, cached and reasoning tokens are kept, each attempt records its dated price, unknown usage stays unknown, and corrections append to the record |
| CLD-6 | P3, L | No batch submit, poll, cancel, retrieve or import | E43: duplicate, missing and late results reconcile by durable ID without replaying a charge |

### MCP and authorization

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| MCP-1 | P2, S | Only `search_documents` says that its results are untrusted | Every tool that returns source text, or the server instructions, says so, with a stdio test |
| MCP-2 | P2, S | The server has no rate limit, and only the thread pool bounds concurrency. MCP 2026-07-28 requires servers to rate limit tool calls | A tested limit, or an ADR that records why local stdio has none |
| MCP-4 | P2, M | Tests use one SDK client. Assistant clients and their token limits are unverified | E51: a dated matrix of client, protocol revision and version, including pagination and refusal cases |
| MCP-3 | P3, S | `make_server` reports no version, an unknown tool is a tool error instead of JSON-RPC -32602, only search emits RFC 3339 timestamps, and a wrong evidence root is not detected at startup | All four are corrected with protocol tests, or recorded as accepted |
| MCP-5 | P3, L | No remote transport. The [target design](adr/0017-remote-mcp.md) follows MCP 2026-07-28, which has no protocol sessions | E49 to E51: TLS, RFC 9728 metadata, issuer, audience, expiry, scope and origin checks on every request, no token passthrough, handles bound to principal and workspace, refusal tests across principals and workspaces, the same application semantics over stdio and HTTP with independent clients, a limit per principal and an off switch that leaves stdio working. Never an unauthenticated default listener |
| MCP-6 | P3, M | Each page is filtered for visibility when it is read. There is no snapshot across calls and no revocation at response time | A cursor contract with expiry and revocation tests. A retirement during a call is refused at response time or recorded as accepted |
| MCP-7 | P3, L | The seven reads do not cover vulnerability, regulatory or workspace records | Each of the three record families has a read with a bounded schema, a grant and a scope test, or a recorded decision not to expose it |
| MCP-8 | P3, M | Cancelling a call only drops its response. Database and model work continues. Only each SQL statement and model process has a deadline, not the whole call, so an abandoned search can keep inference busy for later calls | A tested deadline for a whole call exists, and cancelled work stops or is recorded as accepted for local stdio |

### Export and publication

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| EXP-1 | P3, L | No consumer export. Private checkpoints are not one | R22, E03, E17: a versioned selection of fields round-trips, and URLs or content need explicit disclosure |
| EXP-2 | P3, L | No publisher. Needs EXP-1 | R51, E47: publishing is off unless configured, the exact staged bundle passes a disclosure policy with canary tests, network publishing and database reconciliation use separate authority, an immutable receipt is bound to the accepted product generation, and an unknown outcome is reconciled rather than repeated |

### Deployment and operations

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| OPS-1 | P2, S | Removing a sandbox line from a systemd unit passes every required check. Only the manual service workflow exercises confinement | A required test asserts user, sandbox, writable paths, timeouts and timers for each unit |
| OPS-2 | P2, S | Service acceptance last ran on core schema 13. Core schema 14 has none | A manual two-LTS service run on the current revision, with its facts in a dated receipt |
| OPS-9 | P2, S | `scripts/test_service_credentials.py` copies its runtime to `/run`. Where `/run` is mounted `noexec`, native extensions cannot load and the probe reports `DELIVERY_PROBE_IMPORT_UNEXPECTED` | The runtime lives on a verified executable path, or a fixed code names the mount option |
| OPS-10 | P2, S | A source first created by `import-text` or `observation record` is enabled but has no collector. `health` counts it as unobserved until an operator lists it as disabled, and an installation that only imports then reports `HEALTH_UNCONFIGURED` | A source without a collector no longer counts as unobserved, and an import-only installation has a documented health state, with native tests |
| OPS-3 | P3, S | No command checks the PostgreSQL 18.7 and pgvector 0.8.2 floors | `migrate` or `diagnose --check-reader` refuses or reports an older PostgreSQL server, and `migrate-retrieval` or `diagnose --check-reader` does the same for pgvector, with tests |
| OPS-4 | P3, M | Units set no `SystemCallFilter`, `SystemCallArchitectures`, `ProtectProc`, `ProcSubset` or `RemoveIPC`. Worker and health units do not hide the enrichment configuration, and the collector units hide no other identity's configuration | Each directive and each missing path mask is adopted or rejected with a reason after both service legs |
| OPS-5 | P3, S | The template check cannot compare the API service's sharing drop-in (`check_deployment_templates.DROP_INS`). The drop-in's comment names the wrong environment file | A profile covers it and the comment is correct |
| OPS-6 | P3, L | No metrics exposition, dashboard, alert rules, monitoring route, capacity baseline, mixed workload or target-host recovery | R50, E14, E15, E46: metrics with bounded labels, an example dashboard and alert rules for failures of enabled profiles, operator thresholds, verified alert delivery, sustained load and recovery with representative queries |
| OPS-7 | P3, M | Privileged acceptance runs only on hosted runners | R17: a portable disposable-host harness gives the same result |
| OPS-8 | P3, L | Collection, chunking, health and local enrichment have templates. Dispatch and downstream consumers do not | Dispatch (CLD-3) and any downstream consumer (JOB-6) each have a template with service acceptance, or a recorded decision that the profile runs without one. E01: a clean host reaches a working supported profile from the documentation alone |
| OPS-11 | P3, S | 32 of the 34 CLI subcommands have no help text. `--help` lists them by name only | Every subcommand has a one-line help text, and a test fails for one without it |

### Secure development and release

| ID | Priority, size | Current gap | Done when |
| --- | --- | --- | --- |
| SEC-2 | P2, S | The job that builds the signed distributions restores the shared uv cache | The build job runs without a cache, a main run log shows it, and `build-evidence.md` is updated |
| SEC-3 | P2, S | The hashed build closure lags current releases, and the scheduled audit does not read it. The header of `build-constraints.txt` names uv 0.13.1, while the workflows pin 0.14.0 | A refresh by the [maintenance procedure](repository-maintenance.md) or a dated exception, an audit that includes `build-constraints.txt`, and a header that refers to the version pinned in the workflows |
| SEC-4 | P2, S | `check_publication.SECRETS` misses fine-grained GitHub tokens, the current `ghs_` installation token format and encrypted, DSA or PGP private-key headers | Patterns with synthetic negatives |
| SEC-5 | P2, M | Publisher SBOMs inside wheels are ignored. They can be partial. The projected SBOM also lacks elements from CISA's 2026 minimum list ([comparison](sbom.md#minimum-element-coverage)) | Their hashes are recorded as unverified evidence, a changed file fails a test, and each missing element is added or declined |
| SEC-6 | P2, S | Immutable releases are disabled. No tag exists yet | The setting is on and read back before the first tag |
| SEC-7 | P2, M | Nine ASVS 5.0.0 controls are assessed. OSPS Baseline v2026.08.28 is not | Before a first release: a level 1 self-assessment, dispositions for the level 2 controls BR-06.01, SA-03.01, VM-01.01 and VM-04.01, and stated applicability for the remaining ASVS controls |
| SEC-8 | P2, S | No time frame for fixing vulnerable dependencies or native components (ASVS V15.1.1) | The owner accepts time frames and the maintenance policy states them |
| SEC-20 | P2, M | E02, E04 to E09, E11 and E12 have no item of their own. The verification plan names tested subsets of some of them, but no record lists the covered and the uncovered parts of each pass condition | A dated record lists both parts for each of the nine scenarios, with the tests, and each uncovered part has a backlog row |
| SEC-1 | P3, S | Nothing checks that a cited workflow run has its facts in a committed record. GitHub deletes runs after 90 days at most | A repository check compares cited run numbers with the committed records, starting from the [2026-12-24 export](testing/workflow-runs-2026-12-24.json) |
| SEC-9 | P3, S | The PR text scan ignores URLs, so an agent session link passes | A narrow denial for session links, while upstream release links still pass |
| SEC-10 | P3, S | `guard_commits.py install` writes its hooks before it checks the identity, and reports the same message for every refusal | The check comes first and each refusal has a fixed name |
| SEC-11 | P3, M | tokenizers is capped below 1 while 1.0.0 is released | Token and offset parity for the pinned encoder, token parity for the reranker test fixtures and updated evidence, or a renewed hold with a date |
| SEC-12 | P3, S | A partial rerun of a failed attestation or download check is refused, because receipts bind the run attempt. A full rerun has never been exercised | One recorded full rerun shows whether it recovers, and [build evidence](build-evidence.md) states the result and the recovery step |
| SEC-13 | P3, S | An older uv can rewrite `uv.lock` in an older format. Renovate's release-age hold does not cover every source | `required-version` is set for uv, and the hold also covers GitHub Actions and lock refresh updates, or the maintenance policy records why not. Sources without release timestamps stay unheld |
| SEC-14 | P3, M | The type gate covers four modules and is not mypy strict mode. The security lint does not cover `scripts/`. Four of the nine lint exemptions under `src/` state no reason: one in `api_acquisition` and three in `cloud` | The type gate lists every module under `src/` or records why one is left out, `check_static.py` runs the S rules on `scripts/`, and every exemption names its code and reason |
| SEC-15 | P3, L | Native library versions, licence notices and corresponding source are incomplete | Every recorded native library has a version, a licence notice and a source reference, or a recorded disposition, before anyone redistributes a bundle. See [native components](security/native-components.md) |
| SEC-16 | P3, M | No release or distribution procedure and no exercised vulnerability response | A release and response procedure is documented, one rehearsed release passes E16 and E18 on the candidate bytes, and one private report is rehearsed |
| SEC-17 | P3, M | No SSDF 1.1 assessment exists practice by practice, and no control has independent verification | A dated assessment records each practice as met, partial, open or not applicable with a reason, and independent verification is done or declined |
| SEC-18 | P3, M | The scheduled audit reads only the runtime and retrieval Python packages. No scheduled check covers the pinned container images, the development dependencies or bundled native libraries | Each set is checked on a schedule, or a dated exception records who reviews it and how often |
| SEC-19 | P3, M | No property test or fuzzer covers the feed, HTML and API parsers or the source coordinate mapping, although the [secure development rules](security/secure-development.md) require one | Bounded property tests with fixed seeds cover these boundaries in CI, or an ADR records why example tests are enough |
| SEC-21 | P3, S | `test_partial_ipc_frame_obeys_deadline_and_reaps_child_and_receiver` gives a spawned process 0.5 s to start. Under CPU load it failed 5 of 5 times on the 4-core audit VM, without load it passed 8 of 8 | The test separates the start of the process from the deadline that it checks, and passes 20 runs in a row under the same load |

## Owner decisions

| Decision | Recommendation and reason |
| --- | --- |
| Content of the first release | Import, collection, lexical search, stdio MCP, health and recovery. These have native tests and container or service runs, but no service run covers core schema 14 yet (OPS-2). Mark inference, cloud and domain profiles experimental, and apply R13 per profile |
| Quality targets (BRF-1) | One encoder diagnostic on public cases has already run. Decide before the next candidate runs, and measure on held-out cases that no candidate has seen, because targets chosen after a result prove nothing |
| Dependency time frames (SEC-8) | Proposal: 7 days for a known-exploited or critical reachable flaw, 30 days for high, otherwise the next maintenance cycle |
| Vulnerability report response time | SECURITY.md states that no response time is committed. State a time frame, or keep that text and record OSPS control VM-01.01 as not met. Reporters otherwise cannot plan disclosure |
| Copilot cloud agent | Retire `copilot-setup-steps.yml` unless you use the agent. Its commit identity fails the publication check, so its commits cannot merge |
| ADR status lines | Mark 0001 to 0004 accepted, because the code relies on them. Then give every record one dated status in one vocabulary |
| Writer grants (JOB-7) | Revoke what no operator command uses, because the worker roles made the grants redundant |
| Older clients on a remote MCP profile | Refuse HTTP clients before 2026-07-28. Supporting protocol sessions as well doubles the authorization surface |
| Audit log of MCP calls | None for local stdio. For a remote profile, count calls per principal without content |
| Actions retention period | Confirm that it is 90 days, the maximum for a public repository. It could not be read during the audit |

## Deferred until a trigger

| Topic | Trigger and conditions |
| --- | --- |
| SPIFFE workload identity | A distributed deployment, starting with the enrichment worker and a private inference service. Evaluate self-hosted SPIRE, operator custody of keys and updates, jurisdiction and removal. Exercise mutual TLS with exact peer IDs, trust-domain isolation, certificate and bundle rotation, and refusal after expiry without fallback. Keep destination limits, release policy, SQL roles, user authorization and local reads during an issuer outage. The local default never depends on an issuer |
| PostgreSQL 19 | A deployment needs it. Requires a matching pgvector build, a restore path across major versions, new checkpoints and the full native matrix |
| CPython 3.15 | ONNX Runtime publishes Linux wheels for it. Then run the optional probe and decide in an ADR ([runtime support](runtime-support.md)) |
| Next MCP revision | Publication, targeted for 2027-03-30. Review it before starting MCP-5 |
| EUVD and GCVE sources | VUL-1 is done and the source terms are reviewed |
| SLSA Build Level 3 | A release with external consumers. Build and signing would have to move into one isolated reusable workflow |
| Workflow lockfiles | A pinned action starts to call other actions. None of the current ones does |
| `uv audit` | It is no longer marked experimental |
| CycloneDX 2.0, SPDX 3.1, CSAF 2.1, SSDF 1.2 | A final version exists and a consumer needs it |
| Cyber Resilience Act role | One of the [reassessment triggers](repository-maintenance.md) occurs |

## Order constraints

- Establish deletion, recovery and permission boundaries before adding an effect
  that depends on them. A new store of context, cache or export data joins
  lifecycle suppression, holds, purge and recovery in the same change.
- Any further remote dispatch path keeps the existing release policy and durable
  accounting prerequisites.
- Public publishing waits for disclosure controls on selected fields.
- Acquisition hardening, deterministic domain contracts and quality design can
  proceed independently.
- Domain observations keep content separate from occurrence and current authority.
- Do not drop the local, cloud, domain or other optional profiles to simplify a
  completion claim.

Keep these boundaries while changing nearby code:

- the exact retrieval writer column grants of retrieval profile 5
- byte-budget MCP pagination, literal source tokens and exact reader-grant
  validation ([ADR-0045](adr/0045-bounded-operational-profile.md))
- the selection-to-hydration expiry cases of
  [ADR-0060](adr/0060-expiry-safe-hybrid-pagination.md)
- service acceptance bound to its exact revision, repeated when a feed identity,
  unit or harness changes

## Requirement and scenario coverage

Every requirement and full scenario has one owning workstream. All of them keep
open full acceptance. A workstream stays open until each scenario in its line meets
its pass condition in the [verification plan](testing/verification-plan.md), on
installed artifacts, for one named revision. Removing its last row does not close it.

No item closes E02, E04 to E09, E11 or E12 yet. SEC-20 first records which parts of
their pass conditions the current tests cover. The
[dated alignment review](testing/roadmap-alignment-2026-10-19.md) names code and
test anchors as of 2026-10-19.

| Workstream | Requirements | Full scenarios |
| --- | --- | --- |
| Acquisition, evidence store | R03, R04, R09, R12, R15, R25, R26, R52 | E02, E05, E06, E09, E10, E12, E19, E20, E40 |
| Retrieval | R10, R28, R29, R31 | E04, E11, E21, E22, E23 |
| Local inference and models | R30, R40, R41, R42, R45 | E34, E35, E36, E41 |
| Enrichment, graph, context, jobs | R27, R32, R33, R34, R48 | E25, E26, E27, E28, E30, E39 |
| Briefings and quality | R11, R35, R53 | E24, E29 |
| Vulnerability intelligence | R36, R37 | E31, E32 |
| Regulatory intelligence | R38, R39 | E33 |
| Governed cloud | R43, R44, R55 | E37, E44 |
| Accounting and batches | R46, R47 | E38, E42, E43 |
| MCP and authorization | R05, R06, R07, R08, R56, R57, R58 | E07, E08, E49, E50, E51 |
| Recovery and lifecycle | R14, R49, R54 | E13, E45, E48 |
| Export and publication | R22, R51 | E03, E17, E47 |
| Deployment and operations | R01, R17, R21, R50 | E01, E14, E15, E46 |
| Secure development and release | R02, R13, R16, R18, R19, R20, R23, R24 | E16, E18 |

## Privacy and acceptance limits

Every commit, package, fixture, model manifest, receipt and log needs publication
review against private identifiers kept outside Git. Source URLs, hostnames,
prompts, configuration and inventories stay external. Pattern scans cannot prove
that content is anonymous. An external MCP client is a separate disclosure
boundary.

History still contains older author metadata. The merge messages `e594e949` (an
agent session link) and `02685c13` (upstream release links) also fail a full-range
publication scan. New commits do not change that. Rewriting public history would
invalidate the commit identities that receipts and attestations rely on, so it
needs a separate owner decision.

Native tests use synthetic model weights. Useful model quality, GPU behaviour, a
real provider, remote MCP, full-host recovery and the complete scenario programme
remain unverified.

## Review record

| Date | Review |
| --- | --- |
| 2026-12-24 | [Repository audit](testing/repository-audit-2026-12-24.md): every earlier row checked against code, delivered work removed, verified gaps added, IDs and closing conditions introduced |
| 2026-10-19 | [Roadmap alignment](testing/roadmap-alignment-2026-10-19.md): one owner for each requirement and scenario |
| 2026-10-18 | [Audit dispositions](testing/audit-remediation-2026-10-18.md). Findings still open from it are ENR-2, ENR-5 and REC-7. The previous ledger listed further follow-ups with them, now JOB-4, MCP-4, MCP-6 and RET-7 |
