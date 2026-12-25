# Repository audit: 2026-12-24

Baseline: commit `e9482111e0b4a7ecee80116f0f787a984bdd59bc` on `main`, core schema
14, retrieval profile 5. The audit covered code, tests, SQL, workflows, containers,
systemd units, dependencies, hosted settings, the documentation, the backlog and the
agent instructions. Not every decision record or dated record was read in full.

The change that adds this record edits documentation only. The one exception is the
reviewed wheel evidence of the application itself, which must follow the README text:
a [receipt](audit-documentation-wheel-2026-12-24.json) and the application entries of
the licence and native policies. No source code, test, workflow, SQL, container, unit,
dependency or repository setting changed. Code defects are therefore still open, and
the [backlog](../implementation-backlog.md) carries each of them.

## Result

- The baseline passes its required hosted verification on both supported platforms,
  and its signed artifacts can be reproduced byte for byte.
- One code defect is rated high: a refused inference admission consumes the
  enrichment queue ([INF-1](../adr/0069-readiness-before-claim.md)).
- Two runbook errors were rated high and are corrected. Operators following them
  would have given an unattended worker the wrong database role, or run enrichment
  commands that always fail.
- None of the findings shows a source, a model or an MCP client gaining a write
  path. This describes the findings. It does not prove that no such path exists.
- The backlog gives priority 1 to ten defects and to one missing owner decision,
  the numeric quality targets.

## Method

AI agents carried out the audit. No person has independently confirmed the results.

1. Eleven reviewers each read one area and reported findings with file, line and
   evidence. The areas were acquisition, evidence store and jobs, retrieval,
   inference and cloud, recovery and lifecycle, MCP and domains, deployment, CI and
   supply chain, agent instructions, programme documents and the old backlog.
2. A second reviewer per area tried to refute each finding by reading or executing
   the code. Of 167 findings, 80 were confirmed, 83 were confirmed with a corrected
   statement and 4 were refuted.
3. Six further reviews compared the repository with current external standards,
   versions and law. A second pass re-checked their 212 statements at the source:
   159 held, 51 needed a correction, one was wrong and one could not be verified.
4. The documents were corrected, then reviewed against the code again.
5. Eight reviewers checked every row of the new backlog against the code and against
   the scope of the old one. A second reviewer per group re-checked their 95
   objections: 78 held, 13 held in part and 4 were refuted.
6. Six reviewers checked the entry pages, the instructions, the evidence index and
   this record. They also carried out the documented operator and inference procedures
   on disposable databases with synthetic models. A second reviewer per group
   re-checked their 40 objections: 33 held, 6 held in part and one was refuted.
7. Six reviewers read the complete change for lost facts, new errors and gaps against
   the request. A second reviewer per group re-checked their 17 objections: 15 held
   and 2 held in part. This step raised INF-2 and ACQ-4 to priority 1.
8. Six agents traced each of the 163 confirmed findings to a corrected document, a
   backlog item or a stated limit. Five had gaps, which a second reviewer confirmed
   and which are closed: JOB-8, OPS-11, more detail in SEC-3 and SEC-14, and a
   maintenance paragraph. A check of the newest edits led to six more corrections of
   wording, and a last one before publication to two.

Areas overlap, so one fault can have several findings. The tables below list
distinct faults. RET-1, JOB-6, JOB-7 and OPS-9 were recorded later and are not
findings of their own among the 167. They are not in the severity counts and did
not pass step 2. Step 6 reproduced all four.

| Severity | Meaning | Confirmed findings |
| --- | --- | ---: |
| High | Shipped behaviour consumes or loses queued work, or a main procedure fails or grants too much as written | 5 |
| Medium | A wrong result, a stalled source or store, a missing control, or a current document that misleads | 50 |
| Low | Limited effect, unclear diagnosis or missing detail | 103 |
| Info | Context for a decision | 5 |

The five high findings are three faults: INF-1 and the two runbook errors named under
Result. Two reviewers reported each runbook error. Severity rates one finding.
Priority in the backlog also weighs likelihood and whether a supported command
repairs the effect. INF-2 also consumes queued work, although its finding was rated
Medium.

## Checks run at the baseline

| Check | Result |
| --- | --- |
| Ruff lint and format, repository checks, static checks, publication scan of 428 files | Passed |
| Full suite with the installed wheel on Python 3.12.3, PostgreSQL 18.7, pgvector 1.0.0 and native llama.cpp | 1,994 tests: 1,992 passed, 2 failed for environmental reasons (see below) |
| Hosted foundation run 51549889920 on `e9482111` | Passed at the first attempt. 1,994 tests passed on each required platform, none skipped |
| Hosted CodeQL run 51549887283 on `e9482111` | Passed for Python and Actions |
| Hosted service run 51531270915 on `ab73c240`, one commit earlier, core schema 13 | Passed. The Ubuntu 24.04 leg needed a second attempt |
| OSV query for all 105 locked packages, advisory audit of the build closure | No known vulnerability on 2026-12-24 |
| 220 comparisons of committed receipts with their hosted runs: commit, result, test count, wheel digest | All agree |

The two local failures:

- `test_native_primary_ipv6_refusal_falls_back_without_changing_http_origin` needs
  an IPv6 loopback address. The audit machine had none.
- `test_native_vectors_and_rerank_cannot_resurrect_retired_records` returned
  `INFERENCE_BUSY`, because another process held the shared default inference lock.
  It passes with its own `OW_INFERENCE_LOCK`.

The failed service attempt reported `DELIVERY_PROBE_IMPORT_UNEXPECTED` in the
credential probe. The probe gives the same result when its runtime is copied to a
`noexec` mount, and passes that stage from an executable one. Inferred: the hosted
runner had mounted `/run` with `noexec`. The run log does not record mount options.

## Provenance of the baseline

- A wheel and a source distribution built locally from the baseline with the locked
  build closure were byte-identical to the attested artifacts of run 51549889920.
  The wheel digest is `dae155efc6555b18194ffafe02bc3c89724690d2f33389c76c28c007f65d69bf`.
- `gh attestation verify` accepted both files with the signer workflow, source
  commit, source ref and hosted runner fixed. It refused a changed file and a wrong
  commit.

## Open findings in code, tests and tooling

"Executed" means that a probe reproduced the behaviour. "Read" means that it follows
from the code. All probes used synthetic data and disposable databases.

### High and medium

| Backlog | Severity | Evidence | Check |
| --- | --- | --- | --- |
| INF-1 | High | Four queued jobs, connection dropped during the first request. After four ticks all four jobs were `failed` with `INFERENCE_OUTCOME_UNKNOWN`. The server had received one request | Executed |
| ACQ-1 | Medium | 990,000 characters of distinct tokens raised a `tsvector` error at 1,231,938 bytes. A feed with a small, a large and a small item stored only the first in two collections. Text with a NUL failed the insert | Executed |
| RET-1 | Medium | In a synthetic text with 600 CVE identifiers, search found the first 255. It found no identifier that first appeared after token position 16,383 | Executed |
| EVD-1 | Medium | With one staging file in the store, a new object failed with `EVIDENCE_BUDGET_UNAVAILABLE` and a garbage collection plan with `GC_UNEXPECTED_ENTRY` | Executed |
| JOB-1 | Medium | The CLI offers inspection by ID and cancellation of ready or running jobs only. Health counts every failed row | Read |
| REC-1 | Medium | 100 processed documents gave 902 rows, 1,100 gave 9,902 and 1,200 gave 10,802. Purge planning then failed with `PURGE_LIMIT_EXCEEDED` | Executed |
| REC-2 | Medium | After retirement a hold failed with `DOCUMENT_RETIRED`, and a purge plan made afterwards still applied | Executed |
| ACQ-2 | Medium | Four collections of a feed whose two items share an ID, with a changed channel title each time, gave 2, 4, 6 and 8 documents and jobs, and one current head | Executed |
| ACQ-3 | Medium | A `Retry-After` of 604,801 s was capped at seven days, but the run recorded `SOURCE_HTTP_ERROR` | Executed |
| ACQ-4 | Medium | Feed text joined definition lists, captions, table cells and headings that had no white space between them. Search then missed a CVE identifier in a heading after a paragraph, and identifiers in a definition list and a table where a word stood directly before them. Static HTML joined definition lists and captions | Executed |
| INF-2 | Medium | Without a listening local API server three ticks left three failed jobs. A 503 from the model list also failed the job, before any submission | Executed |
| ENR-1 | Medium | `intelligence.py` refuses documents above 16,000 code points on every route | Read |
| RET-2 | Medium | One token-dense document made every search that selected it fail with `RERANK_INPUT_TOO_LONG` | Executed |
| RET-4 | Medium | Production search returned nothing for German inflections and compounds, folded umlauts, a different Unicode normal form and natural questions | Executed |
| EVD-2 | Medium | Five 14 MiB orphans aged two days made a garbage collection plan fail with `GC_LIMIT_EXCEEDED` at minimum ages of one hour and one day. A store with 9,800 objects failed the same way | Executed |
| REC-3 | Medium | A login with all table privileges but no ownership could not restore reviews, reported `BACKEND_UNAVAILABLE` and left the object directory behind | Executed |
| JOB-3 | Medium | With the lease-ownership check and the event-scope trigger disabled, the nine related test files still passed (158 tests) | Executed |
| INF-6 | Medium | The identity check fails if the server runs under another user or group ID than the worker and the worker lacks `CAP_SYS_PTRACE` | Executed |
| VUL-5 | Medium | The reviewer role cannot read documents, and the history command prints digests and a removal count only | Read |
| OPS-1 | Medium | No required test or check asserts a sandbox directive of the systemd units | Read |
| SEC-2 | Medium | The main build restored a shared 131 MB cache. A probe showed that uv runs a modified cached build backend despite `--require-hashes`. The normally pruned cache does not contain that file | Executed |

### Low and informational

| Backlog | Evidence | Check |
| --- | --- | --- |
| ACQ-5 | 192.88.99.1 and 168.63.129.16 are admitted on every supported Python, 3fff::1 on 3.12.3 only. No test follows a redirect to a private address | Executed |
| ACQ-6 | On the 4-core audit VM a first ingest of 1,600 KEV entries took 20 s. 10,000 entries exceeded the 120 s maximum twice | Executed |
| ACQ-12 | Every parser failure appears as `API_PARSE_FAILED`, a missing source file as `MODEL_CONFIGURATION_UNAVAILABLE`, a token endpoint 5xx other than 503 as `OAUTH_TOKEN_REJECTED` | Executed, except the last |
| ACQ-13 | Changing only `freshness_seconds` dispatched a source that a `Retry-After` had deferred for seven days | Executed |
| ACQ-14 | Hexadecimal, octal and integer host forms pass URL validation. The resolved address is still checked | Executed |
| JOB-2 | A worker login without a `worker_kinds` row passed validation and failed at claim as `BACKEND_UNAVAILABLE` | Executed |
| JOB-5 | A read-only login held the lifecycle lock, and new application connections failed with `LIFECYCLE_BUSY` | Executed |
| JOB-6 | Chunking leaves one ready `document.chunked` job per document that no worker claims. Cancelling the job or retiring the document ends it. A restore turned it into a failed job | Executed |
| JOB-7 | On a fresh schema 14 database `ow_writer` can still insert chunks, enrichments, assertions and remote operations | Executed |
| EVD-3 | The existing-object path returns without syncing the directory. Power loss was not simulated | Read |
| REC-4 | Ingestion and lifecycle writes check no size, but policy export and checkpoint do | Read |
| REC-5 | Once its replay is refused, a purge receipt is visible only in a full policy export or through SQL. No command resumes quarantined jobs | Read |
| REC-6 | The "held" purge case is refused because its target was never retired | Read |
| REC-7 | A writer could store a document head whose source differs from its document. Most database lock waits still have no code of their own, and `migrate` still hashes decoded text | Executed |
| RET-3 | No test covers multi-term, German, identifier or operator matching, or the index size limit | Read |
| RET-6 | Generation rows have no column for library or application versions | Read |
| INF-5 | A missing or dead native socket surfaced as a configuration or backend code during `reconcile` | Executed |
| CLD-1 | The route always sends `max_tokens` and temperature 0 | Read |
| CLD-2 | The response parser ignores the reported model | Read |
| MCP-2 | No limiter exists. Only the default thread pool bounds concurrent calls | Read |
| MCP-3 | The server reports an empty version, returns a tool error for an unknown tool, and formats timestamps in two ways | Executed |
| VUL-1 | The envelope refuses an empty CVE list, a line break in a description and an EPSS model version | Executed |
| OPS-4 | `systemd-analyze security` rates the five services between 3.1 and 3.2. The listed controls are unset | Executed |
| OPS-5 | A changed copy of the sharing drop-in for the API service passed the comparison | Executed |
| OPS-9 | See the failed service attempt above | Executed |
| SEC-3 | hatchling, packaging and tomlkit in the build closure are behind their current releases | Executed |
| SEC-4 | A synthetic fine-grained GitHub token, a token in the current `ghs_` format and encrypted, DSA and PGP private-key headers passed the scan | Executed |
| SEC-9 | A session link in a pull request body passed the event scan. The same link fails in a commit message | Executed |
| SEC-10 | A refused hook installation left active hooks behind. Every refusal has the same message | Executed |
| SEC-11 | tokenizers 1.0.0 appeared on 2026-12-15 and is excluded by the declared bound | Executed |
| SEC-12 | Receipts bind the run attempt, so a partial rerun is refused. No such recovery has been exercised | Read |

### Added by the later checks

These items came out of steps 5 to 8. They have no severity rating.

| Backlog | Evidence | Check |
| --- | --- | --- |
| REC-1 | Every collection run adds one `ow.collection_runs` row that no command removes. One source at the default interval adds 96 a day | Read |
| EVD-4 | A new object took 6 ms with 1,000 stored objects, 34 ms with 10,000 and 160 ms with 50,000 on the 4-core audit VM | Executed |
| INF-7 | With a slowed model hash and a `timeout_seconds` of 1, native generation failed with `FETCH_DEADLINE` before any submission. This code is not retried | Executed |
| RET-8 | Nothing removes a superseded or failed generation, and no application role may delete one | Read |
| RET-9 | Hybrid search has no threshold or abstention rule. The stored public diagnostic abstained on no unsupported query | Read |
| RET-11 | Without the retrieval profile a hybrid search returned `BACKEND_UNAVAILABLE`. So did `migrate-retrieval` under a login that may not create the extension | Executed |
| CLD-7 | Every remote code ends the job, also when nothing was sent. `tests/test_cloud.py` asserts this for denials | Read |
| MCP-8 | A cancelled call keeps its thread running, which a test asserts. No deadline covers a whole call | Read |
| OPS-10 | After one `import-text` into an empty database `health` reported `HEALTH_SOURCE_UNOBSERVED` | Executed |
| JOB-8 | The import, observation, enqueue, index and briefing commands all read `OW_WRITER_DSN`. The old backlog listed this separation as open | Read |
| OPS-11 | A script found 32 of 34 subcommands without help text | Executed |
| SEC-20 | A script found nine of the 51 full scenarios in no backlog item | Executed |
| SEC-21 | One test with a 0.5 s deadline passed 8 of 8 runs on the idle audit VM and failed 5 of 5 under CPU load | Executed |

Steps 5 and 6 also added planned scope that the first version of the new backlog had
missed: RET-10, INF-10, ENR-7, BRF-5, VUL-6 and SEC-17 to SEC-19.

The remaining backlog rows describe planned scope, limits that the runbooks already
stated, or results of the standards review below, for example MCP-1, OPS-3, ACQ-9,
ACQ-10, SEC-5 to SEC-8, SEC-13 and SEC-14.

## Findings in documents, corrected with this record

| Theme | Examples |
| --- | --- |
| Wrong instruction | The local API runbook asked for `ow_writer`, which the worker refuses. Enrichment examples lacked the worker credential. The deployment runbook gave the MCP process too little configuration. Restore asked for an unspecified operator identity. The retrieval runbook named error codes for a missing setup that the program does not return |
| Stale contract | Four runbooks named core schema 12 or an older recovery range as current. The object limit was documented with the wrong error code |
| Delivered work shown as open | The separate dispatcher role, durable API cursors, the expiry race in hybrid search, database-enforced review authority |
| Stale versions and counts | SBOM generator, workflow validator, native library counts, a statement about the NumPy licence that the locked wheel no longer supports |
| Missing operator facts | How lexical search matches text, `import-text` identity, `StateDirectory=` ownership changes, native server account, holds before retirement, error codes and health reasons, setup of a shallow checkout |
| Missing documents | Command and credential reference, ADR index, evidence index, exported run facts, a procedure for reviewing a changed application wheel |
| Superseded decisions without a note | Twelve ADRs gained a dated successor note. Their original text is unchanged |
| Backlog | Rewritten with IDs, priority, size, current gap and closing condition. Delivered items were removed |
| Agent instructions | Runnable commands, corrected paths, publication identity and the ban on tool attribution |

## Refuted findings

- ADR-0004 is not misleading as "proposed". It already points to STATUS for the
  current implementation.
- The Copilot entry file does not omit the identity rules. It sends the reader to
  AGENTS.md first.
- The assistant entry-point table is not outdated because a client gained a new
  way to load instructions.
- The prototype comparison does not present delivered work as future work. It is a
  dated comparison and says so.

## Standards and versions on 2026-12-24

Sources without a link here are named by title and identifier, because the
publication check allows only selected hosts.

| Subject | State | Consequence |
| --- | --- | --- |
| MCP | 2026-07-28 is current. It has no protocol sessions and requires rate limits on tool calls. The next revision is targeted for 2027-03-30. SDK 2.4.1 is out, 2.4.0 is locked, no open advisory | MCP-2, MCP-3, MCP-5 |
| PostgreSQL | 18.7 of 2026-11-12 fixes CVE-2026-120150 and CVE-2026-120151. 19 was released on 2026-11-19 | OPS-3, deferred topic |
| pgvector | 1.0.0 of 2026-12-08. CVE-2026-3172 affects 0.6.0 to 0.8.1, which includes the unpatched Ubuntu 24.04 and 26.04 packages | Floor 0.8.2 in the runbooks, OPS-3 |
| llama.cpp | The test fixture (b11669) is in the range of published CVEs. v1.2.0 (b13368) fixes most of them. No fixed build is established for CVE-2026-116467, and two CVEs in the optional RPC backend still include v1.2.0 | INF-3 |
| Python and Ubuntu | 3.12.16, 3.13.18 and 3.14.11, Ubuntu 24.04.5 and 26.04.1. Python 3.15 is released, but ONNX Runtime 1.32.0 has no wheel for it | Deferred topic |
| Build tools | uv 0.14.0 is current and pinned. Three packages of the hashed build closure lag | SEC-3, SEC-13 |
| GitHub Actions | Since 2026-10-01 runs, checks and statuses are deleted after the retention period, at most 90 days for a public repository | Run export, SEC-1 |
| SLSA | 1.2 is approved. GitHub describes its attestations against Build Level 2 of version 1.0. The repository claims no level | Deferred topic |
| SBOM | CycloneDX 1.7.2 and ECMA-424 2nd edition, SPDX 3.0.1. CISA and partners published 2026 minimum elements on 2026-07-29 | SEC-5 |
| Secure development | NIST SP 800-218 v1.1 is final, revision 1 is a draft. OWASP ASVS 5.0.0 is current. OSPS Baseline is at v2026.08.28 | SEC-7, SEC-8 |
| AI and agent risks | OWASP lists for LLM applications 2026 and agentic applications 2026, MCP Top 10 in beta | [STPA mapping](../assurance/stpa.md#ai-and-mcp-threat-list-mapping-2026-12-24) |
| Vulnerability data | The KEV schema and licence are unchanged, and the parser accepted the current 1,867 entries. EPSS uses a new model since 2026-06-15. NVD no longer enriches every CVE. CVE Record 5.2.0, OSV 1.9.3, CSAF 2.0 (ISO/IEC 20153:2025) | VUL-1 to VUL-3 |
| EU AI Act | Regulation (EU) 2024/1689 as amended by (EU) 2026/1744: high-risk rules apply from 2027-12-02 (Annex III) and 2028-08-02 (Annex I). Guidelines on Article 50: C/2026/6005 | BRF-4. Test data for REG-1 must separate in-force dates from proposals |
| EU Cyber Resilience Act | Regulation (EU) 2024/2847: reporting duties since 2026-09-11, full application from 2027-12-11. The Commission guidance C/2026/6013 is not binding | [Reassessment triggers](../repository-maintenance.md) |
| Text and data mining | Directive (EU) 2019/790 Article 4(3) and UrhG § 42h(6) allow a machine-readable reservation. RFC 9309 is current, the IETF AI-preference drafts are not final | ACQ-7 |
| Personal data | GDPR Article 14 applies to data that was not collected from the person. EDPB Guidelines 03/2026 on web scraping are a consultation version of 2026-07-07 | [Lifecycle](../lifecycle.md#personal-data-in-collected-content), REC-9 |

These entries describe sources. They are neither a conformity assessment nor legal
advice.

## Hosted settings

Read through the GitHub API on 2026-12-24:

- Only `main` is protected. Merging needs the current `repository-policy`,
  `renovate-policy`, `installed-artifact` and `acceptance` checks and a CodeQL result.
  The rules include administrators, forbid force pushes and deletion, and have no
  bypass actor. No approving review is required.
- Secret scanning and push protection are on. Dependabot security updates are off,
  as the maintenance policy says.
- Immutable releases are off (SEC-6). There are no tags, releases or open pull
  requests.
- The open code-scanning alerts, the Actions allowlist and the configured retention
  period could not be read with the available access.

## Limits

- The list of 167 findings and the probe scripts are not in the repository. The
  finding counts cannot be derived from it again, and repeating an "Executed" check
  needs a new probe.
- No systemd unit ran on the audit machine. Unit findings come from reading,
  `systemd-analyze` and hosted logs.
- The ownership effect of `StateDirectory=` follows from the systemd source, not
  from a test.
- Recovery of a failed main run and a reviewer under a different operating system
  account were not exercised.
- The documented procedures for systemd, TLS to a private address, OAuth, cloud
  dispatch and settlement were compared with the code but not carried out by hand.
- No real model, provider or production host was contacted for a test. The only
  external data run through repository code was the public KEV catalogue. Advisory
  services, package registries and publisher pages were also read.
- Facts about CVEs, packages and law were correct on the date above and will age.
- The scan of the complete public history still reports the older findings listed
  in the [backlog](../implementation-backlog.md#privacy-and-acceptance-limits).

## Successor note (2026-12-24)

Added after the audit. The text above is unchanged.

- Run 51589714117 on `main` at `c296cc72` was the first service run on core schema 14.
  Its Ubuntu 24.04 leg failed with the same `DELIVERY_PROBE_IMPORT_UNEXPECTED`. The
  deployment check of that leg and the whole 26.04 leg passed.
- Commit `d7215ab1` moves the harness runtime from `/run` to `/opt` and reports how
  `/run` is mounted. Runs 51593406405 and 51593852367 then passed on both platforms. In
  the second one Ubuntu 24.04 had a `noexec` `/run`, which supports the inference above.
- This closes OPS-9 and OPS-2. The [receipt](service-acceptance-2026-12-24.json) holds
  the facts.
- [ADR-0069](../adr/0069-readiness-before-claim.md) closes INF-1 and INF-2 with
  `de1ecbab`. Its [receipt](readiness-acceptance-2026-12-24.json) holds the hosted runs.
  Local enrichment now checks the lock, the receipt, the server and the evidence store
  before it claims a job. The backlog sections of both items are gone, so the link of
  INF-1 under "Result" now leads to that decision. Nothing else above this note changed.
- The same work found JOB-9. With an empty evidence directory, one tick of the chunk
  worker failed all four queued jobs with `EVIDENCE_UNAVAILABLE`.

## Successor note (2026-12-25)

- [ADR-0070](../adr/0070-text-storage-limits.md) closes ACQ-1 with `87e801b0`. Its
  [receipt](text-storage-acceptance-2026-12-25.json) holds the hosted runs. A document
  whose full-text index would be too large or would take too long now gets a partial
  index with a mark. `import-text` refuses NUL before it writes any evidence. A feed or
  API item that no document can hold is refused alone and counted, and its run keeps the
  raw response. Core schema 15 carries the change.
- The finding above named only the size of the index. Its time was a second cause: a hex
  dump of 40 KiB also blocked its source.
- Two gaps remain and moved to other items. Search misses words of a partial index
  (RET-1). A source whose items are all refused looks fresh (ACQ-8).
- The same work found ACQ-19. One valid entry without a title or a text still refuses
  its whole feed.

## Second successor note (2026-12-25)

- [ADR-0071](../adr/0071-feed-entries-and-block-breaks.md) closes ACQ-19 and ACQ-4. A feed
  entry without a title or a text is stored with what it has, and block elements no longer
  join words.
- [ADR-0072](../adr/0072-identifier-search.md) closes RET-1 and RET-3. Search finds the
  CVE and GHSA identifiers of a title and text, up to 30,000 per document, also behind the
  indexed part of a partial index.
- [ADR-0073](../adr/0073-staging-file-quarantine.md) closes EVD-1 with a command that
  moves abandoned staging files into a journal.
- [ADR-0074](../adr/0074-job-repair.md) closes JOB-1, JOB-6 and OPS-10. Failed jobs can be
  listed, acknowledged and requeued, and chunk records are stored as done.
- [ADR-0075](../adr/0075-holds-after-retirement-and-capacity-report.md) closes REC-2 and
  REC-6 and the first step of REC-1.
  [ADR-0077](../adr/0077-closure-purge-and-run-history-pruning.md) closes steps 2 and 3 of
  REC-1. Checkpoints still stop at fixed dataset sizes.
- Core schema 16 carries the changes of ADR-0072, ADR-0074 and ADR-0077. The
  [receipt](core-16-acceptance-2026-12-25.json) holds the hosted runs of `8e93c1d9`.
- [ADR-0076](../adr/0076-quality-targets.md) proposes values for BRF-1. The owner has not
  decided.

## Third successor note (2026-12-25)

- [ADR-0078](../adr/0078-streamed-checkpoints.md) closes the last step of REC-1 and with
  it the item. Checkpoints are written and read as a stream, with higher ceilings, and
  `checkpoint --measure` reports the use of each ceiling. The
  [receipt](streamed-checkpoints-acceptance-2026-12-25.json) holds the hosted runs of `be75b13a`.
- Four gaps remain and have items of their own: raw bodies that only collection runs name
  (REC-10), items with very many versions (REC-11), ceilings that were not measured at
  their value (REC-12) and limits that no command reports exactly (REC-13).

## Fourth successor note (2026-12-25)

- The owner accepted the values of [ADR-0076](../adr/0076-quality-targets.md), which closes
  BRF-1. Nothing is measured against them yet. The code that ADR-0076 asks for has its own
  items: the refusal of an identifier that is not in the quotation (ENR-8) and the scorers
  with a run ledger (BRF-6).

## Fifth successor note (2026-12-25)

- [ADR-0079](../adr/0079-numbers-in-the-quotation.md) closes ENR-8. A claim is refused when a
  number or identifier in it is not a whole token of its quotation. The work also found and
  closed a second way in: a quotation could be cut inside an identifier. ENR-9 is new: the rule also
  refuses a number copied out of a longer token. The hosted runs do not cover this change yet.
