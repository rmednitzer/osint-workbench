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

Core schema **17**, retrieval profile **6**, checkpoint format **3**.
The programme contains 89 ADRs, 58 requirements and 51 full acceptance scenarios.

- Python: the package accepts `>=3.12,<3.15`. Required tests run on Ubuntu 24.04
  with Python 3.12 and on Ubuntu 26.04 with Python 3.14. See
  [runtime support](docs/runtime-support.md) for optional profiles and for the
  PostgreSQL and pgvector minimum versions.
- Published SQL is immutable. New behaviour arrives through additive migrations.
- Checkpoint format 1 is not converted. A checkpoint restores only into a
  [compatible schema](docs/recovery.md).
- Core migrations 15 and 16 rewrite the document table, so stop all services and keep free
  space for a copy per pending migration and its WAL. Core migration 13 separated the worker
  credentials. An installation from before it needs new logins and `ow.worker_kinds`
  rows. See the [upgrade procedure](docs/deployment.md#stop-upgrade-and-rollback).

## Implemented profiles

Each area links to its runbook. The limits listed here are the material ones; the
runbook has the full contract.

| Area | Implemented | Limits |
| --- | --- | --- |
| [Storage and evidence](docs/architecture.md) | External typed configuration, an empty bundled source list, immutable raw and normalized versions, current document heads, content-addressed objects with integrity checks and a store budget, [store readiness before chunk claims](docs/operational-profile.md#bounded-worker) | One operator, no tenancy. Objects are private unless group reading is configured. Text with NUL or more than 1,000,000 characters is refused |
| [Feeds](docs/scheduled-acquisition.md) and [static HTML](docs/static-html-acquisition.md) | RSS, Atom and one-page static HTML over public HTTP(S), pinned addresses with explicit special-use exclusions on every hop, byte and time limits, conditional requests, due ticks, backoff, bounded `Retry-After`. Identical entries count once. Conflicting entries with the same identity fail the feed. An entry that no document can hold is [refused alone](docs/adr/0070-text-storage-limits.md). An entry without a title or a text is [stored or refused by rule](docs/adr/0071-feed-entries-and-block-breaks.md), and both extractors end lines at block elements | Refused entries are only counted. No JavaScript, crawling, PDF or archives. Compressed responses are refused. Limits are per source, not per host. Rights are declared by the operator; `robots.txt` is not read |
| [JSON APIs](docs/api-acquisition.md), [KEV format](docs/kev-acquisition.md), [OAuth](docs/oauth-acquisition.md) | HTTPS GET pages with atomic continuation and the same refusal of single items, a KEV catalogue adapter, credentials by reference, bearer, API key and client-credentials authentication. Runs report `SOURCE_RETRY_AFTER_CAPPED` for valid waits beyond seven days | One page per tick. Only sources declared unmetered and free for all existing uses. No other provider adapter or OAuth flow |
| [Jobs](docs/workflows.md) | Leases, fencing, bounded retries, renewal, cancellation, operation-bound chunk requests, verified chunk output, separate SQL identities for chunking, local enrichment and remote dispatch | Cancellation stops acceptance, not computation or remote cost. An operator can list, requeue and [acknowledge](docs/adr/0074-job-repair.md) failed jobs under the writer credential. A requeue checks no store, server or route |
| [MCP and CLI reads](docs/mcp-read-contract.md) | Seven read-only stdio tools with untrusted-data warnings, strict schemas, a 64 KiB result limit, source and publication filters, a references view, exact document ranges, an exact reader-grant check and process-local call admission | Live pages, no snapshot across calls. Rate and outstanding work are bounded per server, not across processes. Cancellation does not stop backend work. No remote transport. No assistant client has been tested |
| [Lexical search](docs/mcp-read-contract.md#lexical-matching) | PostgreSQL full-text search with deterministic order. [CVE and GHSA identifiers](docs/adr/0072-identifier-search.md) are found anywhere in a title or text | The `simple` configuration has no stemming, German compound splitting or folding. Phrases and other hyphenated words can be missed in long documents. The index of a very long text can miss some of its words. The status counts such documents |
| [Hybrid retrieval](docs/local-retrieval.md) | Local ONNX embeddings, token-aware chunks, exact pgvector ranking with rank fusion, optional pair reranking, generations with atomic activation, and rollback while the corpus is unchanged | Per generation at most 1,000 documents, 2,000,000 code points and 4,096 chunks. No approximate index, incremental build or persistent cache. No pretrained model is adopted |
| [Local generation](docs/local-intelligence.md) and [local chat API](docs/local-inference-api.md) | llama.cpp over a Unix socket with literal source tokens, or an operator-qualified compatible chat server on loopback or a private address, one shared admission lock, receipts for uncertain work, [checks before a claim](docs/adr/0069-readiness-before-claim.md) so that a refused lock, an unresolved receipt, an unusable server or an unusable evidence store costs no queued job | Runtime, model and no-forwarding facts are operator declarations. No Ollama or vLLM deployment is qualified. One host, no GPU evidence. An unresolved receipt stops local enrichment until an operator resolves it |
| [Extraction, review and digests](docs/local-intelligence.md) | Typed proposals with exact quotations, refused when a number or identifier token of the claim is not in its quotation, append-only review under a [separate credential](docs/reviewer-authority.md), current accepted assertions, cited digests with coverage | Documents up to 16,000 code points. A quotation does not prove the statement. A credential does not prove human independence. No entity merging or diversity |
| [Quality diagnostics](docs/local-quality.md) | Offline replay, paired comparison of two rankings with opt-in bounded query-level statistics, and local lexical, encoder and reranker runs on frozen cases | Public authored cases only. Statistical independence/exchangeability and label custody are unverified. The one pretrained diagnostic tied with a token-overlap baseline, which is not the PostgreSQL search, and did not abstain on either unsupported query. The accepted [quality targets](docs/adr/0076-quality-targets.md) are not measured yet. No model is qualified |
| [Domain records](docs/domain-observations.md) | Offline observation history with separate acceptance, an [advisory envelope](docs/advisory-records.md) and an operator [KEV projection](docs/kev-advisory-projection.md) with verified evidence | No upstream vulnerability store, applicability or prioritization. No regulatory record model. Catalogue presence does not show exposure |
| [Governed cloud](docs/cloud-routes.md) | One explicit compatible route for extraction, deny by default, per-currency reservations, [provisional claims](docs/adr/0080-remote-job-admission.md) during route admission, uncertain-outcome tracking, operator settlement under an accounting credential, refusal of output that repeats the active credential | Provider facts are declarations. No live provider, native adapter, streaming, batch, invoice import or correction. Never a fallback for local work |
| [Lifecycle](docs/lifecycle.md) and [recovery](docs/recovery.md) | Retention, holds also on retired records, logical retirement, reviewed [orphan collection](docs/garbage-collection.md), [quarantine of abandoned staging files](docs/garbage-collection.md#abandoned-staging-files) and [SQL purge](docs/retired-record-purge.md) of one item, [pruning of run history](docs/lifecycle.md#prune-collection-run-history), a streamed private checkpoint with [reported ceilings](docs/recovery.md#ceilings) and restore into an empty target under current policy | Core 17 refuses policy growth past the export limits. Other checkpoint ceilings still apply. Earlier releases cannot read a new checkpoint. The [capacity report](docs/operational-profile.md#capacity-report) knows only bounds for most values. Purge is bounded by its own item and the lifecycle policy. No erasure of backups, WAL, shared containers or external copies. No point-in-time or full-host recovery |
| [Services and health](docs/operational-profile.md) | Non-root, sandboxed systemd templates for feed and API collection, chunking, local API enrichment and health, aggregate readiness with explicit limits and a format 2 report, sanitized diagnostics with a capacity report, an offline [template comparison](docs/deployment.md#offline-template-comparison), an isolated [Compose core](docs/compose-core.md) test | Thresholds are operator choices. A source without a collector attempt is not counted as unobserved, also when its collector has never run. No dispatcher unit, monitoring or alert delivery, backup automation or acceptance on an operational host |
| [Build evidence](docs/build-evidence.md) and [publication](docs/publication-privacy.md) | Locked and hashed builds, tests on the exact installed wheel, signed provenance for main builds with a download check, a Python [SBOM](docs/sbom.md), reviewed licence and native-file evidence, scans of source, artifacts and commit metadata | Native, operating-system and model composition is incomplete. Redistribution is not cleared. No release exists. A clean scan does not prove anonymity |

The generic worker claims only `document.accepted`. Enrichment claims only jobs of
its exactly selected generator identity. A `document.chunked` row records committed
chunks and is stored as done. Every other kind stays queued.

## Evidence for the current code

For ACQ-22, the [interruption matrix](docs/testing/acquisition-interruptions-2026-12-31.md)
passed all six cases on both installed LTS profiles at `8720cd95`. Collector
replay preserves committed versions and jobs, distinguishes staged files from
unreferenced objects and reconciles each run ID. The prior index stayed usable
after an interrupted build. Refused reader connections produced an unavailable
error and the same endpoint recovered. Full E06, in-flight network loss,
operational recovery and reclamation of abandoned generations remain open.

For CLD-5, [charge and admission checks](tests/test_cloud.py) cover
[decimal rounding at a route cap](docs/cloud-routes.md#check-a-cap-boundary).
[Installed checks](docs/testing/cloud-decimal-accounting-2027-01-02.md)
at `eef528b2` distinguished the exact cap from one billionth above it
with a recording connection. Provider billing and database concurrency
need separate evidence.

BRF-6's [offline comparison](docs/local-quality.md#opt-in-query-level-statistics)
adds opt-in binary abstention Wilson intervals and a two-sided nDCG paired
sign-randomization test, with bounded recorded exact/sampling methods. The
[synthetic scorer tests](tests/test_evaluation.py) cover independent known
answers, missing populations, zero-difference pairs, reproducibility, shared-unit
refusal and the normal offline CLI. Default descriptive receipts remain format 1;
the opt-in receipt is format 2 and adds no adoption gate. Full BRF-6, run-ledger,
held-out custody, language/independence qualification and model quality remain
open. Full hosted and publication gates still qualify the exact revision.

For OPS-12, the [real-clock collection tests](tests/test_collection_freshness.py)
compose installed collection, parsing, SQL/CAS evidence, reader state and the
normal health CLI. The [dated receipt](docs/testing/collection-freshness-2026-12-30.md)
binds test commit `1f53dced` and two passing cases on each installed CPython
3.12.14/3.14.4 profile: unchanged 200/304 reuse, stopped test dispatch, retained
success after a failed fetch, disabled/unconfigured state and preserved/null
publisher dates. Full E05, ACQ-8's semantic refusals and deployed scheduler,
public-network, OS-confinement and alert/SLO acceptance remain open. Broader
source and final-revision hosted/build/publication gates qualify the revision
separately.

For SEC-14, the [static gate](CONTRIBUTING.md#bounded-static-analysis) discovers
new application modules and checks Ruff security rules on both application and
script Python. At `004d5ed3`, mypy checked 33 of 49 modules on both LTS
interpreters. The [scope review](docs/testing/static-analysis-2026-12-31.md)
records five refusal checks per interpreter, all 16 deferred modules and the
55 diagnostics still reported when checking every file explicitly. The source
suite passed 1,873 tests with 31 database skips on CPython 3.12.14. Installed
and hosted checks apply separately to each revision. Strict typing and
independent security review remain open.

For SEC-10, the [clone-local setup guard](scripts/guard_commits.py) validates
prospective identities and the existing private policy before writing hooks or
local settings, with fixed safe refusal names. The
[dated receipt](docs/testing/guard-setup-preflight-2026-12-30.md) binds code commit
`17bbcfde` and 48 passing Git-entry-point cases on each CPython 3.12.14/3.14.4
profile. The corrected broader source run retains four current-host systemd
failures reproduced on the parent and 31 database skips; it is not all green.
I/O failures or concurrent changes can leave partial setup. Complete hosted and
final publication gates still apply before integration.

For RET-13, the [native consistency tests](tests/test_retrieval_consistency.py)
distinguish lexical zero hits from a real reader TCP-path outage and same-session
MCP recovery. An asymmetric activation race checks accepted corpus-changed G1
against current G2 with independent document/snapshot citations. The
[dated receipt](docs/testing/retrieval-consistency-2026-12-30.md) binds test commit
`0c66917c` and 116 passing selected cases on each installed CPython 3.12.14/3.14.4
profile, without failures, skips or warnings. Heads stay fixed during the pause.
Full E04, RET-2 inference failure/fallback, semantic quality and model adoption
remain open; complete hosted LTS and publication gates still qualify the final
PR revision separately.

For ACQ-23, the [local matrix](tests/test_network_privacy.py) exercises positive
proxy traps, real spawned changed-answer/multi-hop TLS and instrumented normal
CLI controls for empty feeds, a disabled API and one named configuration sentinel.
The [committed qualification](docs/testing/network-privacy-2026-12-29.md#committed-qualification-successor-2026-12-29)
at `9408ba7f` passed all 79 selected matrix/DNS/TLS/API cases on each installed
Python 3.12.14/3.14.4 profile, without failures, skips or warnings. Exact builds,
locked inventories, normal/isolated origins and unchanged application bytes were
checked. Full source nonintegration had 1,864 passes and the same four systemd
host-permission failures, with exit 1 retained. The earlier uncommitted trials
remain historical. Hosted gates stay separate before integration; full E09,
ACQ-11 Internet/provider qualification and SEC-22 OS/client confinement remain open.

For RET-14, the [combined-state fixture](tests/test_combined_evidence_state.py)
checks four short authored documents through the installed native reader and
real stdio MCP: intact stale evidence, a usable pending proposal, opposing
accepted statements, copied text under another source and null publisher dates.
Exact evidence/citation IDs and existing public states remain distinct; pending
material stays out of briefing items and diversity remains `not_assessed`.
The [dated receipt](docs/testing/combined-evidence-state-2026-12-29.md) binds the
application wheel, test bytes and four passing native tests on Python 3.12.14,
PostgreSQL 18.7 and pgvector 1.0.0. Authored proposals do not establish model
understanding, source independence or full E11 acceptance. No document freshness
field, contradiction detector or new authority was added.

For ACQ-21, the [independent-process collector test](tests/test_collector_process_replay.py)
uses five normal CLI children for a single-item source: held A, competing A,
replayed A, changed B and replayed B. Independent native SQL and file-hash oracles
account for four successful runs, one busy rejection without a run or request,
two retained versions, one head, two jobs and four CAS objects. A remains readable
after B, and all children exit with the source lock available. The [dated receipt](docs/testing/collector-process-replay-2026-12-29.md)
binds the installed application, fixture hashes and eight passing targeted tests
with no skips or warnings on CPython 3.12.14, PostgreSQL 18.7 and pgvector 1.0.0.
The HTTP stream is authored; full E02, other profiles and current-commit LTS gates
are separate. No runtime, schema or permission change follows.

For ACQ-20, the [feed-region tests](tests/test_feed_regions.py) exercise the real
sanitizer and isolated child: matched/nested exclusion, crossed/unclosed recovery,
self-closed tags, comments/attributes, literal references, field fallback and
visible identifiers. Original-span removal preserves ordinary decoding and
Unicode/line positions. On 2026-12-29, the same 44 affected no-database tests
passed on CPython 3.12.14 and 3.14.4; ten ordinary-field controls matched the prior
extraction on both. The affected source acquisition suite passed 93 tests with
no skips or warnings on PostgreSQL 18.7 and pgvector 1.0.0, including label/state
reset, changed-only versions and full-response/304 behavior. These overlapping
runs are not additive or installed/live-provider evidence. The feed label is
`feedparser-html/4`; static extraction remains `static-html/2`. Follow the
[upgrade and rollback procedure](docs/scheduled-acquisition.md#upgrade-to-new-extractor-labels).

For RET-11, retrieval profile 6 publishes the recorded installed version through
an owner-held one-row view with only a reader application column grant. The
[native profile tests](tests/test_retrieval_profile_native.py) cover published
setup states, exact grants, refused owner/default-ACL deviations and fixed CLI
errors; the [source contracts](tests/test_retrieval_profile.py) also reject
version/history guesses. On 2026-12-29, the scoped native authority/capture suite
passed 27 tests and the scoped recovery suite passed 41, without skips, on Python
3.12.14, PostgreSQL 18.7 and pgvector 1.0.0. Thirty source-only contract tests also
passed. A separately byte-qualified retained profile-5 installed wheel produced
an actual checkpoint restored into profile 6 with matching row/evidence digests;
its reader, migrator and recovery commands refused the incompatible new profile.
That dated local compatibility evidence is separate from required current-wheel
installed tests, both LTS defaults, full acceptance and operational deployment.
Use the [matched-binary upgrade and rollback rules](docs/local-retrieval.md#provision-and-configure).

For ACQ-14, the [numeric-host tests](tests/test_numeric_hosts.py) distinguish
ambiguous numeric spellings from standard literals and named DNS authorities,
including the explicit numeric/trailing-dot naming rule. Resolver and request
traps cover initial refusal, redirects and API/OAuth endpoint declarations.
Existing DNS/address/TLS regressions retain whole-answer exclusions, numeric TCP
pinning and original authority/SNI checks. On 2026-12-29, 260 affected no-database
tests passed from source without skips. The unchanged-code syntax control showed
a policy mismatch, not a proved destination-filter bypass. See the [shared URL
policy and upgrade/rollback effects](docs/scheduled-acquisition.md#transport-trust-and-resolver-limits).

For INF-5, the [native reconciliation CLI tests](tests/test_native_reconcile.py)
exercise a missing socket and dead Unix listener with a controlled uncertain
receipt. Both report `INFERENCE_UNAVAILABLE` on stderr, leave stdout empty,
preserve the exact receipt bytes/inode and release admission for a later retry.
A regular-file endpoint keeps its distinct `INFERENCE_SOCKET_UNSAFE` refusal.
Existing marker/wire tests retain busy-slot, ownership, prior-process and receipt
replacement boundaries. These synthetic checks need no database and authorize no
automatic receipt removal, reconnect, fallback or operational service change.

For INF-3, source preparation, the native test identity and CI build now select
llama.cpp v1.2.0/b13368 at `7b923e60`. The [dated advisory and build review](docs/testing/native-fixture-security-2026-12-29.md)
records contained fixes for twelve advisories, seven unknown general CNA ranges, two
RPC advisories still in range but excluded by `GGML_RPC=OFF`, and no established
fixed build for CVE-2026-116467. The local source qualification passed 125 targeted
native tests without skips on Python 3.12.14, PostgreSQL 18.7 and pgvector 1.0.0.
It binds the source archive, build controls and eight ELF hashes; the tarball's
embedded version is not source attestation. Both old and new pins ignore the
obsolete CURL setting. Plain HTTP remains compiled; TLS/UI/RPC disablement and
the unchanged `PATH`-only synthetic-model test invocation are not an egress
sandbox or a model/operational adoption decision. Required installed LTS evidence
and actual deployment qualification remain separate.

For MCP-3, [real stdio tests](tests/test_mcp_protocol.py) check the package version
and fixed unknown-tool JSON-RPC error in current and legacy modes, with private
backend SDK errors withheld. [Serialization tests](tests/test_mcp_serialization.py)
check typed UTC RFC 3339 datetimes without changing content strings or UUIDs.
[Startup tests](tests/test_mcp_startup.py) exercise the actual CLI against a
reader login, missing and inappropriate roots, corrupt selected evidence and an
empty visible corpus. They also show that a partial store containing the selected
pair can pass while another read fails. This establishes only
[bounded readiness](docs/adr/0087-mcp-startup-evidence.md), not corpus identity,
completeness, a whole-startup deadline or whole-call cancellation. MCP-8 and the
remaining E07/E08 acceptance scope stay open.

For ACQ-13, the [continuation tests](tests/test_api_continuation.py) check interval
edits after partial progress and retained server backoff without credential
resolution or dispatch when not due. Native SQL/CAS cases distinguish exact
legacy qualification, due and disabled ticks, mixed or unknown hashes, real
endpoint/authentication-context changes and explicit restart. On 2026-12-29, the
targeted API acquisition, parser, transport, OAuth and continuation suite passed
184 tests with no skips from source on Python 3.12.14, PostgreSQL 18.7 and pgvector
1.0.0. This is separate from installed two-LTS and service evidence. The
[API upgrade order and rollback limits](docs/api-acquisition.md#upgrade-an-existing-api-schedule)
remain material: an unmatched legacy hash or an older binary still resets the
cycle and reserved due time.

For VUL-1, the [v2 advisory tests](tests/test_advisory_v2.py) exercise the explicit
[offline v2 API](docs/advisory-records.md#explicit-version-2-envelope), namespaced
and CVE-less identity, GCVE bounds, literal multiline descriptions, mandatory
EPSS model identity and retained distinct observations. The existing
[advisory tests](tests/test_advisory.py) and [KEV tests](tests/test_kev_projection.py)
remain v1 compatibility oracles. No live source, generic upstream adapter,
exposure assessment or vulnerability-profile acceptance follows.

For OPS-3, the [diagnostic tests](tests/test_diagnostics.py) exercise the ordinary
CLI's exit status and sanitized version fields at the PostgreSQL 18.7 and pgvector
0.8.2 boundaries, unsupported PostgreSQL majors and invalid catalogue values.
Those negative cases control reported metadata. The native installed-entry test
checks a real supported server and its extension catalogue. Reader authority and
schema checks still precede the probe on one session. This reports the
[runtime policy](docs/runtime-support.md#postgresql-and-pgvector-minimum-versions);
it does not inspect binaries or qualify backports, and a core-only installation
does not need pgvector.

For OPS-11, the [help tests](tests/test_cli_help.py) inspect the actual parser tree,
detect missing nested or alias-group descriptions, and exercise every help path
with an invalid synthetic DSN and FIFO configuration paths. Help exits without
opening those backends. Command arguments and dispatch remain unchanged.

The [acceptance coverage review of 2026-12-29](docs/testing/acceptance-coverage-2026-12-29.md)
maps each pass condition of E02, E04 to E09, E11 and E12 at `fecfebe` to named
test assertions and remaining backlog work. This completes SEC-20's inventory;
the full scenarios remain open. The record distinguishes the installed regression
results from missing combined acceptance evidence and records E07's conflict
with the permitted local retrieval profile.

For MCP-2, [stdio tests](tests/test_mcp_protocol.py) exercise rate exhaustion and
refill and refusal before backend dispatch. In both supported protocol modes, a
cancelled call retains its only backend slot until the real thread exits.
[Boundary tests](tests/test_mcp_admission.py) check exact token refill, the burst
ceiling, invalid operator settings, backend and submission failure recovery, and cancellation while an
admitted read is queued in an occupied executor. These tests establish the
[local admission contract](docs/adr/0085-bounded-mcp-admission.md), not whole-call
termination, cross-process fairness or an operational capacity target.

For SEC-21, the [partial-frame resolver test](tests/test_dns_policy.py) starts its
short deadline after a real child is ready. The separate cold-spawn deadline test
is unchanged. The [local timing record](docs/testing/dns-deadline-2026-12-29.md)
reports 20 consecutive passes with eight busy workers on four CPUs, a delayed-start
control that distinguishes the old and new fixtures, and rejection of a two-second
deadline fault. These checks do not establish timing on every host or load.

For OPS-5, the [offline template comparison](docs/deployment.md#offline-template-comparison)
has an explicit `api-shared` profile. The [template tests](tests/test_deployment_templates.py)
exercise the CLI on an API-only fixture, distinguish drift in either sharing
copy, refuse a missing API copy even when the feed copy exists, and refuse
symbolic links to either drop-in directory. This is a read-only file comparison,
not evidence of loaded systemd settings or service acceptance.

For REC-3, the [restore CLI tests](tests/test_operational_recovery.py) cover
assertion reviews, domain observations and acceptances. A login missing
[ownership of an affected table](docs/recovery.md#operator-procedure) receives
`RECOVERY_OWNER_REQUIRED` before any rows or evidence directory are created.
A non-superuser owner preserves the original rows. The
[text storage tests](tests/test_text_storage_limits.py) restore a checkpoint
without those records using table and sequence grants.

For EVD-2, [batched cleanup](docs/garbage-collection.md#plan-in-batches)
checks inventory metadata up to the store object limit. Each plan keeps
the candidate byte and entry limits. [Native tests](tests/test_gc_batches.py)
exercise the CLI on a store with more than 10,000 entries, independent
review and retry, and refusal after a new hold. Full scans still take the
exclusive lock on every batch.

For EVD-3, the [store tests](tests/test_store_admission.py) observe both
directory syncs when another writer publishes the object before the allocation
lock is taken. The [ingest tests](tests/test_integration.py) inject a failure
at each sync during reuse at the byte limit. Neither failure commits a document
or queues a job. These tests do not simulate power loss.

For EVD-4, the [local overlay measurement](docs/testing/evidence-allocation-2026-12-28.md)
exercised the 100,000-object limit on the named wheel and checked concurrent
writes at both budgets. The allocation scan still grows with the store.
There is no service-level latency guarantee.

For JOB-2 and JOB-3, the [worker authority tests](tests/test_worker_authority.py)
exercise the [registration check](docs/operational-profile.md#runtime-capabilities-and-evidence-allocation)
on an empty dispatcher queue and with pending local work. A missing or mismatched
assignment stops startup with `WORKER_REGISTRATION_MISSING`. PostgreSQL refuses
a second login's renewal of a live lease and a worker's event for an unassigned
kind. The second login can reclaim the job after expiry.

For REC-4, core 17 [reserves capacity](docs/lifecycle.md#policy-capacity)
when a transaction adds a logical item or changes the lifecycle policy.
[Native tests](tests/test_lifecycle_capacity.py) exercise the last policy row,
rollback of a refused purge, escaped text, restricted logins and refusal to
upgrade an oversized history. [Restore](tests/test_checkpoint_stream.py) accepts
exact core 16 streams and rebuilds capacity from the reconciled policy.
[Full-size probes](docs/testing/policy-ceilings-2026-12-28.md) captured and
restored policies at the row and byte ceilings separately on the named wheel.
The earlier service and container receipts below cover their named revisions.

For REC-5, [purge receipt](docs/retired-record-purge.md#read-a-purge-receipt)
reads a recorded decision even when policy size prevents replay. The
[purge tests](tests/test_record_purge.py) cover refusal of conflicting plans,
invalid results and unauthorized logins. The [CLI test](tests/test_purge_cli.py)
checks that querying an unapplied plan leaves its target intact. The
[commit fault test](tests/test_purge_boundary_faults.py) reads the event after
a lost acknowledgement. The [job repair tests](tests/test_job_repair.py)
retain the requeue refusal for enrichment jobs failed by restore.

For REC-10, the owner [accepted the growth](docs/adr/0084-retain-run-references.md)
of one retained run per distinct body per source. At `7f53a62` the
[installed CLI check](docs/testing/run-retention-2026-12-28.md) retained all
32 changing bodies and one repeated body through pruning, garbage collection
and restore. The [run history tests](tests/test_collection_history.py) also
cover two sources sharing one body and a later purge of a snapshot.

For SEC-3, the [dependency audit](docs/repository-maintenance.md#ci-and-advisory-auditing)
checks the hashed build requirements separately from the locked runtime and
retrieval dependencies. On 2026-12-28, pip-audit 2.10.1 on Python 3.12.14
reported no known vulnerabilities or skips for six build packages and 46
runtime packages. The [wheel comparison](docs/testing/sec-3-build-wheel-2026-12-28.json)
found only a generator version change and its RECORD entry. With uv 0.14.0
and a fresh cache, both a wrong tomlkit hash and an omitted tomlkit pin
stopped the build.

For OPS-1, the [systemd policy tests](tests/test_systemd_policy.py) cover all
five service and timer pairs and both drop-ins. Live confinement still needs
separate [service acceptance](docs/deployment.md). For SEC-4, the
[publication tests](tests/test_publication.py) check fine-grained GitHub
tokens, stateless installation tokens and additional private-key headers
with synthetic inputs and public-key controls.

On 2026-12-27, 174 targeted tests passed on Python 3.12.16, including native
unit parsing. The policy tests also rejected 43 changes to disposable copies
of the templates. Message preflight rejected all five new synthetic credential
forms without printing their values. The SHA-256 of the `sha256sum` listing
for the changed workflow, scanner and three test files in path order was
`60b80447bf5278614b96ce8fdc1af682e2a3183e5fa5e4a93e0d5dc7f2fa3d4f`.

For SEC-2, [the distribution build](docs/build-evidence.md#ci-retention-and-signed-main-builds)
disables the Actions cache and uses a temporary uv cache. A local hashed
build with uv 0.14.0 left the configured persistent cache empty.

On 2026-12-27, Verify foundation run `52167895814` tested the push to
`main` at `18e2de2c0ce744c5b48f5346ad0663ae36640121`.
Build jobs `161315880876` (Ubuntu 24.04, Python 3.12) and `161315880891`
(Ubuntu 26.04, Python 3.14) both ran `setup-uv` with `enable-cache: false`
and `uv build --no-cache` with build constraints and required hashes. Neither
job restored or saved the shared uv cache.

The installed wheel passed all 2,388 tests on each profile. Both continuity
checks passed. Signing and download verification passed for all four distributions.

## Earlier verification

On 2026-12-27, Verify foundation run `52159925531` on `main` at `90de954b7cf7`
covered ACQ-2, ACQ-3 and ACQ-5. All 2,374 installed-wheel tests passed on
each required profile. Signing and download verification passed for four
distributions. Both distribution jobs restored the shared uv cache on that
revision. It predates the systemd, build and scanner changes.

For ACQ-2, `tests/test_feed_extraction.py` checks that changing only the channel
title of a conflicting feed creates no snapshots, documents or jobs across two
collections. For ACQ-3, `tests/test_api_acquisition.py` checks the stored deadline,
run error and source error for numeric and absolute retry advice. For ACQ-5,
`tests/test_dns_policy.py` checks special-use prefixes and a redirect that must
stop before a second connection.

For ACQ-12, the [API error tests](tests/test_api_errors.py) exercise actual parser
subprocess refusals and CLI configuration errors, and refuse untrusted child
diagnostics. API source files use `API_CONFIGURATION_` codes and cloud policy
files use `CLOUD_POLICY_` codes. The [TLS transport tests](tests/test_api_transport.py)
and [OAuth tests](tests/test_oauth.py) distinguish provider 5xx unavailability
from rejection, preserving the existing 429/503 retry policy. The
[collector tests](tests/test_api_acquisition.py) check stored failure codes and
refusal without admitting content.

On 2026-12-27 the local Python 3.12.14 wheel passed 580 targeted tests with
disposable PostgreSQL 18, synthetic inputs and loopback peers. Its SHA-256 was
`41847957571a712bf14dba9ed1831a1a371362c8e9802f93563de97bb81eeb10`.
These tests did not exercise live providers or Internet DNS.

On 2026-12-27, Verify foundation run `52150524728` on `main` at `e5dd526b99ba`
covered JOB-9, MCP-1 and CLD-7. The installed wheel passed 2,354 tests on each
required profile. Signing and download verification passed for four distributions.
This run predates the acquisition changes.

For JOB-9, Verify foundation run `52137725616` verified PR #105 on 2026-12-27.
GitHub tested merge `635b1cef61a7`, whose tree
matched head `1116eebe6bd2`. The installed wheel passed all 2,352 tests on each
of Ubuntu 24.04 with Python 3.12 and Ubuntu 26.04 with Python 3.14. This includes
the regression in `tests/test_worker_retry.py` that checks the ninth job keeps
its attempt when eight exhausted leases precede it and the store is missing.
Compose core, dependency audits and both build continuity checks also passed.

The local Python 3.12 wheel for the same head passed 96 targeted tests with
disposable PostgreSQL 18. Its SHA-256 digest was
`9add11ef32a4ef58e0f88ecdd2044e1b55ebbd538fd9b4b47234f4e4c0cbc86b`.

The service, signing and download results below cover earlier revisions.
The JOB-9 PR run did not repeat those checks.

| Check | Commit | Run | Result |
| --- | --- | --- | --- |
| Foundation: installed-wheel suite, Compose core and dependency audit | `be75b13a` | 51803920749 | Passed on the first attempt. 2,288 tests passed on each required platform, none skipped |
| Disposable service acceptance under systemd | `be75b13a`, core schema 16 | 51803923238 | Passed on both platforms on the first attempt |
| Signing, download check and CodeQL default setup | `e147ea5e` | 51807927924, 51807926636 | Passed on `main` on the first attempt, with the same application wheel ([record](docs/testing/streamed-checkpoints-main-2026-12-25.json)) |

The [receipt](docs/testing/streamed-checkpoints-acceptance-2026-12-25.json) holds the facts
of the first two runs. They were started by hand on the development branch. Earlier
receipts cover [core schema 16](docs/testing/core-16-acceptance-2026-12-25.json), the
[text storage limits](docs/testing/text-storage-acceptance-2026-12-25.json),
the [checks before a claim](docs/testing/readiness-acceptance-2026-12-24.json) and the
[credential harness](docs/testing/service-acceptance-2026-12-24.json) on a runner with a
`noexec` `/run`. GitHub deletes the originals after its retention period.

The [audit of 2026-12-24](docs/testing/repository-audit-2026-12-24.md) reviewed code,
tests, SQL, CI, deployment files and documentation at `e9482111`. It rebuilt the
wheel and source archive locally and got the same bytes as the signed main build.

## Known defects

The [backlog](docs/implementation-backlog.md) records no priority 1 defect in shipped
behaviour. Its workstream tables and the
[audit](docs/testing/repository-audit-2026-12-24.md) hold defects with a lower priority,
including the limits of [purge and recovery](docs/implementation-backlog.md#evidence-store-and-recovery).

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
