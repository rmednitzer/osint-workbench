# Implementation and verification status

This is a development workbench with bounded implemented profiles. The full
reference platform is not complete, and nothing here is a statement of fitness
for operational use.

This page states what the code does and which evidence covers it. The
[backlog](docs/implementation-backlog.md) holds unfinished work and known defects.
The [evidence index](docs/testing/README.md) lists dated receipts for earlier
revisions. The [documentation map](docs/documentation-map.md) says which document
governs which question. Requirements, proposed ADRs and the
[roadmap](ROADMAP.md) do not establish that something is implemented.

## Current contracts

Core schema **15**, retrieval profile **5**, checkpoint format **2**.
The programme contains 70 ADRs, 58 requirements and 51 full acceptance scenarios.

- Python: the package accepts `>=3.12,<3.15`. Required tests run on Ubuntu 24.04
  with Python 3.12 and on Ubuntu 26.04 with Python 3.14. See
  [runtime support](docs/runtime-support.md) for optional profiles and for the
  PostgreSQL and pgvector minimum versions.
- Published SQL is immutable. New behaviour arrives through additive migrations.
- Checkpoint format 1 is not converted. A checkpoint restores only into a
  [compatible schema](docs/recovery.md).
- Core migration 15 rewrites the document table, so stop all services and keep free
  space for a second copy and its WAL. Core migration 13 separated the worker
  credentials. An installation from before it needs new logins and `ow.worker_kinds`
  rows. See the [upgrade procedure](docs/deployment.md#stop-upgrade-and-rollback).

## Implemented profiles

Each area links to its runbook. The limits listed here are the material ones; the
runbook has the full contract.

| Area | Implemented | Limits |
| --- | --- | --- |
| [Storage and evidence](docs/architecture.md) | External typed configuration, an empty bundled source list, immutable raw and normalized versions, current document heads, content-addressed objects with integrity checks and a store budget | One operator, no tenancy. Objects are private unless group reading is configured. Text with NUL or more than 1,000,000 characters is refused |
| [Feeds](docs/scheduled-acquisition.md) and [static HTML](docs/static-html-acquisition.md) | RSS, Atom and one-page static HTML over public HTTP(S), pinned address resolution, checks on every redirect, byte and time limits, conditional requests, due ticks, backoff, bounded `Retry-After`. An entry that no document can hold is [refused alone](docs/adr/0070-text-storage-limits.md) | Refused entries are only counted. No JavaScript, crawling, PDF or archives. Compressed responses are refused. Limits are per source, not per host. Rights are declared by the operator; `robots.txt` is not read |
| [JSON APIs](docs/api-acquisition.md), [KEV format](docs/kev-acquisition.md), [OAuth](docs/oauth-acquisition.md) | HTTPS GET pages with atomic continuation and the same refusal of single items, a KEV catalogue adapter, credentials by reference, bearer, API key and client-credentials authentication | One page per tick. Only sources declared unmetered and free for all existing uses. No other provider adapter or OAuth flow |
| [Jobs](docs/workflows.md) | Leases, fencing, bounded retries, renewal, cancellation, operation-bound chunk requests, verified chunk output, separate SQL identities for chunking, local enrichment and remote dispatch | Cancellation stops acceptance, not computation or remote cost. `document.chunked` jobs have no consumer. Failed jobs cannot be listed, requeued or acknowledged |
| [MCP and CLI reads](docs/mcp-read-contract.md) | Seven read-only stdio tools with strict schemas, a 64 KiB result limit, source and publication filters, a references view, exact document ranges and an exact reader-grant check | Live pages, no snapshot across calls. No rate limit. No remote transport. No assistant client has been tested |
| [Lexical search](docs/mcp-read-contract.md#lexical-matching) | PostgreSQL full-text search with deterministic order | The `simple` configuration has no stemming, German compound splitting or folding. Identifier search can miss identifiers in long documents. The index of a very long text can miss some of its words. The status counts such documents |
| [Hybrid retrieval](docs/local-retrieval.md) | Local ONNX embeddings, token-aware chunks, exact pgvector ranking with rank fusion, optional pair reranking, generations with atomic activation, and rollback while the corpus is unchanged | Per generation at most 1,000 documents, 2,000,000 code points and 4,096 chunks. No approximate index, incremental build or persistent cache. No pretrained model is adopted |
| [Local generation](docs/local-intelligence.md) and [local chat API](docs/local-inference-api.md) | llama.cpp over a Unix socket with literal source tokens, or an operator-qualified compatible chat server on loopback or a private address, one shared admission lock, receipts for uncertain work, [checks before a claim](docs/adr/0069-readiness-before-claim.md) so that a refused lock, an unresolved receipt, an unusable server or an unusable evidence store costs no queued job | Runtime, model and no-forwarding facts are operator declarations. No Ollama or vLLM deployment is qualified. One host, no GPU evidence. An unresolved receipt stops local enrichment until an operator resolves it |
| [Extraction, review and digests](docs/local-intelligence.md) | Typed proposals with exact quotations, append-only review under a [separate credential](docs/reviewer-authority.md), current accepted assertions, cited digests with coverage | Documents up to 16,000 code points. A quotation does not prove the statement. A credential does not prove human independence. No entity merging or diversity |
| [Quality diagnostics](docs/local-quality.md) | Offline replay, paired comparison of two rankings, and local lexical, encoder and reranker runs on frozen cases | Public authored cases only. The one pretrained diagnostic tied with a token-overlap baseline, which is not the PostgreSQL search, and did not abstain on either unsupported query. No model is qualified |
| [Domain records](docs/domain-observations.md) | Offline observation history with separate acceptance, an [advisory envelope](docs/advisory-records.md) and an operator [KEV projection](docs/kev-advisory-projection.md) with verified evidence | No upstream vulnerability store, applicability or prioritization. No regulatory record model. Catalogue presence does not show exposure |
| [Governed cloud](docs/cloud-routes.md) | One explicit compatible route for extraction, deny by default, per-currency reservations, uncertain-outcome tracking, operator settlement under an accounting credential, refusal of output that repeats the active credential | Provider facts are declarations. No live provider, native adapter, streaming, batch, invoice import or correction. Never a fallback for local work |
| [Lifecycle](docs/lifecycle.md) and [recovery](docs/recovery.md) | Retention, holds, logical retirement, reviewed [orphan collection](docs/garbage-collection.md) and [SQL purge](docs/retired-record-purge.md), a private checkpoint and restore into an empty target under current policy | Purge and checkpoint stop at whole-dataset ceilings. No erasure of backups, WAL, shared containers or external copies. No point-in-time or full-host recovery |
| [Services and health](docs/operational-profile.md) | Non-root, sandboxed systemd templates for feed and API collection, chunking, local API enrichment and health, aggregate readiness with explicit limits and a format 2 report, sanitized diagnostics, an offline [template comparison](docs/deployment.md#offline-template-comparison), an isolated [Compose core](docs/compose-core.md) test | Thresholds are operator choices. A source that only `import-text` fills counts as unobserved until it is listed as disabled. No dispatcher unit, monitoring or alert delivery, backup automation or acceptance on an operational host |
| [Build evidence](docs/build-evidence.md) and [publication](docs/publication-privacy.md) | Locked and hashed builds, tests on the exact installed wheel, signed provenance for main builds with a download check, a Python [SBOM](docs/sbom.md), reviewed licence and native-file evidence, scans of source, artifacts and commit metadata | Native, operating-system and model composition is incomplete. Redistribution is not cleared. No release exists. A clean scan does not prove anonymity |

The generic worker claims only `document.accepted`. Enrichment claims only jobs of
its exactly selected generator identity. Every other kind stays queued.

## Evidence for the current code

Application code and SQL are those of commit `87e801b0` (2026-12-25). Since then only
documentation changed.

| Check | Commit | Run | Result |
| --- | --- | --- | --- |
| Foundation: installed-wheel suite, Compose core and dependency audit | `87e801b0` | 51752006966 | Passed on the first attempt. 2,066 tests passed on each required platform, none skipped |
| Disposable service acceptance under systemd | `87e801b0`, core schema 15 | 51752010372 | Passed on both platforms on the first attempt |
| Signing, download check and CodeQL default setup | `bac6dafb` | 51722529009, 51722527524 | Passed on `main`. They cover the code before [ADR-0070](docs/adr/0070-text-storage-limits.md), which changed eight modules and added core migration 15 |

The [receipt](docs/testing/text-storage-acceptance-2026-12-25.json) holds the facts of
these runs. The first two were started by hand on the development branch. It also holds
the foundation run of the commit before `87e801b0`, whose container restore failed.
Earlier receipts cover the
[checks before a claim](docs/testing/readiness-acceptance-2026-12-24.json) and the
[credential harness](docs/testing/service-acceptance-2026-12-24.json) on a runner with a
`noexec` `/run`. GitHub deletes the originals after its retention period.

The [audit of 2026-12-24](docs/testing/repository-audit-2026-12-24.md) reviewed code,
tests, SQL, CI, deployment files and documentation at `e9482111`. It rebuilt the
wheel and source archive locally and got the same bytes as the signed main build.

## Known defects

These are the priority 1 defects in shipped behaviour. The backlog states the
consequence and the closing condition of each, and an interim procedure where one
exists. Its workstream tables and the
[audit](docs/testing/repository-audit-2026-12-24.md) hold further defects with a
lower priority.

| Backlog item | Effect |
| --- | --- |
| [ACQ-19](docs/implementation-backlog.md#acq-19-one-entry-without-a-title-or-a-text-blocks-its-feed) | One valid feed entry without a title or a text refuses its whole feed. Nothing from that source is accepted while the entry stays in it |
| [ACQ-4](docs/implementation-backlog.md#acq-4-text-extraction-hides-identifiers-from-search) | Feed text joins words across table cells, most headings and definition lists, so search misses an identifier that follows another word there |
| [RET-1](docs/implementation-backlog.md#ret-1-exact-identifier-search-misses-stored-identifiers) | Lexical search can miss an identifier that a long document contains, for example behind the indexed part of a partial index |
| [EVD-1](docs/implementation-backlog.md#evd-1-one-abandoned-staging-file-stops-new-evidence) | A staging file left by a killed writer blocks new evidence and orphan collection |
| [JOB-1](docs/implementation-backlog.md#job-1-failed-jobs-cannot-be-listed-requeued-or-acknowledged) | Failed jobs count against the health threshold until their document is retired and purged |
| [JOB-6](docs/implementation-backlog.md#job-6-chunk-events-stay-pending) | Every processed document leaves one pending job that nothing claims. It counts towards the pending threshold in the health check until an operator cancels it, retires its document or sets a retention deadline that has already passed |
| [REC-1](docs/implementation-backlog.md#rec-1-whole-dataset-ceilings-block-purge-and-checkpoint) | Purge and checkpoint stop working above fixed dataset sizes, without a warning. Collection history counts towards them |
| [REC-2](docs/implementation-backlog.md#rec-2-a-retired-record-cannot-be-held) | A hold cannot protect a record that is already retired |

## What the evidence does not show

- Tests use disposable PostgreSQL 18 with pgvector, native HTTP, TLS and Unix
  transports, and authored synthetic ONNX and GGUF models. They show execution,
  authority, consistency and failure behaviour inside those fixtures.
- They do not show useful model quality, behaviour of a live provider or assistant
  client, sovereignty, representative performance or operational recovery.
- All 58 [requirements](docs/assurance/requirements.md) and 51
  [scenarios](docs/testing/verification-plan.md) keep open full acceptance. The
  [alignment review](docs/testing/roadmap-alignment-2026-10-19.md) assigns each one.
- A test count belongs to one revision and its parameter expansion. It is not a
  target or a quality score. See
  [proportional test design](CONTRIBUTING.md#proportional-test-design).
- [Security references](docs/security/control-evidence.md) are engineering inputs.
  No certification or regulatory compliance is claimed.

## Publication history

Public history contains two merge messages that fail a full-range publication
scan: `e594e949` holds an agent session link, and `02685c13` holds upstream release
links. History was not rewritten. The
[merge-message repair](docs/testing/merge-message-settings-2026-10-19.json) prevents a
recurrence through blank default message bodies. A clean incremental scan does not
clear these findings.

Keep operational sources, hostnames, credentials, prompts, inventories,
checkpoints and deployment configuration outside Git and public CI.
