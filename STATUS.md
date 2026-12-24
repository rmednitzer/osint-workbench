# Implementation and verification status

This is a development workbench with bounded implemented profiles. The full
reference platform is not complete. Code establishes behavior; revision-bound
receipts establish tested scope; target requirements and ADRs establish neither.
Use the [documentation map](docs/documentation-map.md) to distinguish current
runbooks, target specifications, decisions and historical evidence.

The [2026-10-19 roadmap alignment review](docs/testing/roadmap-alignment-2026-10-19.md)
accounts for all 58 requirements and 51 full scenarios. It corrects overview
drift and operator-file admission, and adds an initial bounded
[ASVS control assessment](docs/security/control-evidence.md). Full-profile
acceptance remains open; the review is not a replacement runtime receipt.

## Security control hardening

[ADR-0064](docs/adr/0064-security-scan-control-boundaries.md) adds immutable
pre-test distribution handoffs and fresh-runner continuity checks, physical ZIP
inventory/metadata scanning, serialized cumulative CAS admission, separately
scoped runtime worker credentials and database mutation ownership, and conservative
cloud reservations until independent settlement. Core migration 13 requires new
worker credentials and enrichment-kind provisioning before service startup.
These changes do not establish hosted CI, operational migration or service
acceptance until their revision-bound results exist. Historical receipts remain
unchanged. Database/WAL quotas and component-confidential queue reads remain
outside the CAS and mutation guards.

## Current runtime qualification

The `diagnose` CLI adds offline sanitized runtime/configuration-presence facts
and an opt-in reader-authority/schema probe. It preserves the seven MCP reads
and makes no readiness, deployment-drift or model-qualification claim. New tests
cover the no-application-I/O boundary, fixed output projection, refusal and native
reader/writer authority; qualification requires their revision-bound CI results.
See [diagnostics](docs/operational-profile.md#sanitized-runtime-diagnostics).

The source-checkout [template comparison](docs/deployment.md#offline-template-comparison)
adds an opt-in read-only comparison of selected installed systemd template bytes.
Its bounded sanitized report distinguishes changed/missing/unsafe files and invalid
reference reads. It does not inspect effective systemd settings, ownership, running
services or private configuration and does not establish deployment qualification.

Foundation CI checks the licence and native policies against the lockfile before
starting the required installed builds. Signed build evidence covers Ubuntu
24.04/CPython 3.12 and Ubuntu 26.04/CPython 3.14. Python 3.13 remains permitted with optional
weekly/manual compatibility coverage. The manual Python 3.15 probe covers locked
dependency wheels only; the application bound remains `>=3.12,<3.15`.
[ADR-0050](docs/adr/0050-required-lts-and-optional-python-profiles.md) supersedes
the earlier three-profile requirement. Historical receipts retain their tested
profiles and counts; this policy change is not a new runtime acceptance result.

[ADR-0065](docs/adr/0065-paired-ranking-comparison.md) defines the offline
`evaluate compare` command, which adds suite-bound baseline/candidate
replays, paired query deltas and split-specific improvement/regression counts.
[Its contract and independent qualification prerequisites](docs/local-quality.md#paired-replay-comparison)
retain exposed-label, missing-population and provenance limits. Comparison does
not run or adopt models, estimate population uncertainty or establish independent
semantic quality; controlled labels and a frozen acceptance protocol remain open.

## Profile readiness

[ADR-0067](docs/adr/0067-profile-readiness.md) adds an optional
[format 2 health report](docs/operational-profile.md#profile-states-and-document-coverage)
for source attempts, successes, freshness, jobs and document-level index
coverage. Operators can require a current nonempty generation with a vector
for every visible head. The default format and thresholds are unchanged.
Coverage measures vector presence.

The [disposable service check](docs/deployment.md#supervised-health-recovery)
now tests format 2 under systemd with a missing reader socket and a later
successful timer tick. It checks both journal messages and the queued jobs.
Qualification requires the two hosted service results for the selected revision.
Operational recovery, sustained service health and independent retrieval
quality still need separate evidence.

## Scoped evidence reads

[ADR-0066](docs/adr/0066-scoped-evidence-reads.md) adds source and publication
filters, rank contributions, a references-only result view and precise document
ranges to the [reader](docs/mcp-read-contract.md#search-scope-and-results).
Index status samples generation and corpus together after the profile checks.
Briefing reads validate the stored shape, recheck selection visibility and
accepted citations together, then report coverage. The
[local publication check](docs/publication-privacy.md#local-source-preflight)
also inspects staged blobs and nonignored new files. Artifact scans refuse
parent traversal and symlinks in the selected directory path. Qualification
requires results for the candidate being deployed. Existing receipts cover
earlier code.

## Commit privacy

The [publication checks](docs/publication-privacy.md#protect-a-new-clone) use
exact email identities. Each clone requires explicit setup. Installed hooks
check commits, outgoing objects and new file versions before transport. An
optional diagnostic checks the owner's last commit email reported by GitHub.
CI inspects the proposed text and actual test merge after GitHub creates it.
An [owner review](docs/publication-privacy.md#review-a-single-test-merge) can
cover the author field of one temporary test object. Every branch commit
still requires the exact approved identities. These checks cannot intercept
independent web actions or recall previously published data.

## Domain observation history

[ADR-0068](docs/adr/0068-domain-observation-history.md) adds an optional
[offline snapshot workflow](docs/domain-observations.md). A new visit can reuse
retained content. The accepted generation advances only after separate review.
Incomplete visits and failed source checks stay in history. Existing document
heads retain their source semantics. No source adapter, structured regulatory
promotion, compliance decision or additional MCP surface is included.

## Current contracts

Core schema **14**, retrieval profile **5**, checkpoint format **2**.
The programme contains 68 ADRs, 58 requirements and 51 full acceptance scenarios.
Native Ubuntu installs use the distro Python in a venv: 24.04/3.12 and
26.04/3.14. Python 3.14 is not the global minimum; see
[runtime support](docs/runtime-support.md#native-ubuntu-installation).
Earlier published SQL resources remain immutable. Legacy checkpoint format 1 is
not silently adopted. The [requirements](docs/assurance/requirements.md) and
[verification matrix](docs/testing/verification-plan.md) retain their full target
scope; passing foundation regressions does not close every scenario.

| Area | Implemented behavior | Material limits and remaining acceptance |
| --- | --- | --- |
| Configuration and storage | Typed external configuration, empty bundled source list, packaged additive migrations, immutable versions/current heads and hashed evidence objects | Single-operator reference; no complete tenancy, physical media integrity or full-host recovery claim |
| Collection | RSS/Atom and opt-in [static HTML extraction](docs/static-html-acquisition.md), public-destination HTTP with DNS pinning/TLS, per-hop redirect checks, framing/byte/deadline limits, due ticks, conditional validators, backoff and bounded Retry-After | No JavaScript rendering, crawling or ZIP/PDF; specialist formats are limited to the explicit KEV adapter; compressed responses rejected; shared-host quotas and representative Internet/deployment acceptance remain open |
| API acquisition | Opt-in HTTPS GET `bounded-json-pages/1` and [KEV-format catalogue acquisition](docs/kev-acquisition.md), checked systemd/file credential references, fixed bearer/API-key headers and [bounded OAuth client credentials](docs/oauth-acquisition.md), per-page atomic continuation, partial freshness and bounded cross-tick loop detection; [runbook](docs/api-acquisition.md) | Explicit all-existing-uses-permitted/unmetered declarations only; opt-in single-source systemd service/timer; no restricted licensed content, other provider adapters, other OAuth flows/asymmetric client authentication, paid queries or actual provider acceptance |
| Item identity | Changed feed containers retain raw run evidence; unchanged items reuse their current heads and enqueue no new work | No feed-absence deletion or whole-feed atomic replacement; exact old-container replay follows ADR-0040 |
| Jobs | Leases, fencing, bounded retries, renewal/cancellation, explicit operation-bound chunk enqueue, ingestion dispositions and verified retained character-chunk output and atomic downstream receipts | Cancellation revokes result acceptance, not physical computation or incurred remote effects; terminal-job deduplication is not a reset command |
| MCP | Seven read-only stdio tools with strict application schemas, UTF-8 byte-budget pagination, exact reader relation/column checks; MCP SDK 2.4 low-level handlers and per-server tracing opt-out | Source enumeration now uses a results envelope; briefing pages retain full product identity with explicit partial scope; live pages are not snapshots; no remote listener or observed assistant-client compatibility matrix |
| Retrieval | Index-owned validated encoder contract and registry checks on builds/activation/reads, local ONNX encoder, token-aware retrieval chunks, exact pgvector/RRF with expiry-filtered candidate pagination, service-owned ONNX pair reranking, atomic generation activation/rollback, explicit member exclusions and instance-local in-flight query sharing | Excluded members remain lexically searchable; majority-excluded builds fail; no ANN, persistent cache, automatic backfill, adopted pretrained quality or general workspace authorization |
| Local inference | Opt-in [local compatible chat API](docs/local-inference-api.md) with managed credentials, classified requests and durable uncertainty/resolution records; synthetic ONNX/GGUF execution, Unix-socket generation, literal source/trusted-template token separation and tokenization-policy generator identity; shared cooperative admission, uncertain-work markers and encoder/reranker parent-death binding | API model/qualification and no-forwarding/unmetered facts are operator declarations; API profile lacks native token isolation/context preflight; actual Ollama/vLLM deployment remains unqualified. Automatic tokenizer suffixes/transformations unsupported; old enrichment kinds stay queued; single-account Linux controls, not a same-UID sandbox or cross-host/GPU scheduler; scheduling overlap and uncertainty remain explicit |
| Enrichment and cited products | Typed extraction proposals, explicitly named quotation-bound label bindings (response v2), original-text evidence spans, append-only operator review, current accepted assertion reads and evidence-bound cited digests | Review requires a separate database principal; actor labels do not establish human independence; subject/object labels need not occur in the quote; no entailment, richer aliases/merges, diversity or semantic-quality acceptance |
| Domain profiles | Offline domain observation history, strict advisory-observation envelope and [evidence-verified KEV operator projection](docs/kev-advisory-projection.md), with explicit source attribution, normalized UTF-8 evidence and unknown current membership | No upstream advisory persistence/applicability engine or implemented regulatory intelligence; catalogue presence does not establish exposure |
| Governed cloud | Explicitly routed/classified compatible chat-completions enrichment, declared provider facts, denial records, Decimal per-currency reservations and unresolved-attempt replay guard | Provider facts are operator declarations; no independent sovereignty verification, live-provider acceptance, native vendor adapters, streaming, batches or silent fallback |
| Accounting | Immutable evidence-digest-bound operator settlement under separate accounting authority; database transition times and row-lock ordering; Read Committed reservation admission before the route lock | No invoice import, automatic reconciliation or settlement correction workflow; settlement asserts an amount, not verified invoice semantics; same terminal job is not requeued automatically |
| Lifecycle and recovery | Retention/holds/logical retirement, filtered reads, current-policy restore reconciliation, bounded private checkpoint/empty-target restore, reviewed orphan GC and transactional retired-record SQL purge | Purge preserves remote ledger rows; CAS/shared feeds/WAL/backups/provider and published copies are not erased; independent policy custody, larger-corpus and full-host/PITR acceptance remain open |
| Deployment | Non-root feed/API collectors, bounded chunk-worker, opt-in local-API enrichment and aggregate-health service/timer templates; explicit group-readable evidence, guarded disposable reference-service harness and opt-in isolated Compose core acceptance | Thresholds are operator choices; unsupported downstream jobs remain queued; historical receipts cover named revisions; no complete stack, dashboard/notification routing, backup automation or operational-host acceptance |
| Publication and supply chain | Positive file selection, source/artifact/new-metadata scans, planned-message preflight, locked builds, Python CycloneDX SBOM, reviewed licence/native-file evidence and separate main-push signing | Private exact-value scans stay outside public CI; native/OS/model composition and redistribution clearance remain incomplete; neither scanner success nor signatures establish anonymity or full assurance |

The opt-in local-API enrichment worker claims only its exact explicitly selected
generator identity, processes a bounded batch and stops on first failure. Its
service keeps uncertainty in persistent private state; model/backend adoption
remains separate. See [ADR-0063](docs/adr/0063-supervised-local-api-enrichment.md).

The generic chunk worker handles only `document.accepted`. Enrichment claims only
its explicitly selected local generator or cloud route identity. Other job kinds
remain queued. Character chunks preserve offsets but are not the token-aware
chunks used by the optional retrieval profile.

[Frozen local ranking diagnostics](docs/local-quality.md) can compare lexical,
encoder and explicit stand-alone ONNX reranker profiles. Both native profiles own
validated manifest snapshots; observations bind model identity and ranking policy,
preserve partial failures and retain
the unsupported-query abstention failure. This does not adopt useful models or
qualify the production retrieval cascade or independent semantic quality.

Governed cloud output refuses exact active-credential reflection after JSON
decoding and before assertion acceptance. The completed remote attempt preserves
usage/exposure and a fixed error; arbitrary encoded-secret detection and general
data-loss prevention are not established. See [cloud routes](docs/cloud-routes.md).

## Verified baseline and evidence scope

The composed operational recovery scenario now connects collected evidence and
scoped worker CLI execution to a fresh installed MCP process after restore under
newer lifecycle policy. It includes retired-read denial and corrupt-CAS refusal
followed by same-session recovery. Its authored in-memory HTTP peer and SDK client
do not qualify Internet acquisition, an independent assistant, OS account isolation
or operational recovery. Use revision-bound native CI for the test result; the
scenario is documented in the [operational profile](docs/operational-profile.md).

Test counts describe a particular revision and its parameter expansion; they are
not a minimum, completion metric or quality score. Use
[proportional test design](CONTRIBUTING.md#proportional-test-design) when changing
coverage. Required runtime profiles and semantic-quality gaps remain separate.


The OAuth service candidate `a567d10a72d3830fde2cffb57e3e0745f1bc4c0a` passed
both LTS service and credential-isolation profiles in run `39170561506`. Its
[receipt](docs/testing/oauth-service-2026-10-19.json) binds source, wheel and
harness/unit hashes to loaded-secret token/resource exchange, denial/backoff,
recovery, non-retention and reader postconditions. Separate-origin TLS and native
SQL cases belong to foundation checks. This does not establish actual provider
contracts, restricted content rights or complete OAuth conformance.

The KEV service candidate `2789f99bf00602b3a81c08d6c9acb20272ec71c7` passed
both LTS service and credential-isolation profiles in run `39166863336`. Its
[receipt](docs/testing/kev-service-2026-10-18.json) binds source, harness/unit
hashes and wheel to synthetic collection, replay, schema refusal and actual
worker/reader acceptance. This is not operational publisher access, full-catalogue
capacity or local-asset applicability evidence. Foundation checks remain separate.

The operational-profile candidate `d4a1e64be1e399eb052db13f35ddcf0fc5234b81`
passed **1,203 tests with no skips on each** of Ubuntu 24.04/Python 3.12,
Ubuntu 24.04/Python 3.13 and Ubuntu 26.04/Python 3.14 in foundation run
`39140321685`. CodeQL run `39140320998` completed; two configured-path findings
were individually reviewed and dismissed, without query exclusions. The separate
two-LTS service run `39140321865` passed collection/chunk/health account, custody,
failure/recovery and accelerated timer acceptance using the same wheel. See
[the detailed evidence](docs/testing/operational-acceptance-2026-10-18.md) and
[service receipt](docs/testing/operational-service-2026-10-18.json).
Later changes need their own checks; these results are not a floating current pass.

The scheduled API candidate `9c03e4eb053998ccd4b5022e81f93941ab1b4f63`
passed the separate Ubuntu 24.04/Python 3.12 and Ubuntu 26.04/Python 3.14 service
jobs in run `39153966588`. Its [service receipt](docs/testing/scheduled-api-service-2026-10-18.json)
binds the wheel and unit/harness hashes to observed authenticated HTTPS,
partial/terminal continuation, accelerated timer, credential failure/replacement,
backoff, recovery and downstream worker/reader outcomes. Its TLS peer is synthetic
and disconnected; no actual provider or operational host was contacted. This
service evidence does not substitute for the candidate's foundation matrix.
The [hardening successor](docs/testing/scheduled-api-hardening-2026-10-18.json)
records both LTS service passes in `39154880281` at
`e3e13af7003ebe31965732e8868ca618838b9e55`, with explicit fixture TLS minimum and
a hash-only synthetic peer verifier. The matching CodeQL disposition is recorded
[individually](docs/testing/codeql-triage-2026-10-18.md#scheduled-api-fixture-successor);
no query/path exclusion was introduced. Older receipt hashes remain historical.


These are installed-wheel tests against disposable PostgreSQL 18/pgvector,
native HTTP/TLS/Unix transports and authored synthetic ONNX/GGUF fixtures. They
establish execution, authority, consistency and failure contracts within those
fixtures. They do not establish pretrained usefulness, live-provider behavior,
sovereignty, real assistant compatibility, representative performance or complete
E01–E51 acceptance. See [runtime support](docs/runtime-support.md) and
[the verification plan](docs/testing/verification-plan.md) for environment gates.

Older evidence remains deliberately revision-bound:

| Evidence | What it establishes |
| --- | --- |
| [Foundation verification receipt](docs/testing/verification-evidence.json) and [query-coalescing receipt](docs/testing/query-coalescing.json) | Their earlier source, wheel, schema and native regression results; their test counts are historical |
| PR #13 baseline `d01f80ac`, foundation `39133727926`, CodeQL `39133727466` | Earlier 1,031-test baseline; its tested PR head `9fd0920d` passed each profile in `39132871377`; superseded by the bounded operational-profile evidence above |
| [Core-10 service successor](docs/testing/documentation-service-2026-10-18.json) | Both LTS systemd/HTTP/SCRAM/timer/head-reuse fixtures at `ebdbf666`; exact wheel digests retained, no pretrained or operational acceptance |
| [Profile diagnostics](docs/testing/profile-diagnostics.json) and [collector deployment](docs/testing/collector-deployment.json) | Named disposable service/model probes; not acceptance of every later schema or dependency |
| [Local quality observations](docs/local-quality.md) | Six document/eight query pretrained diagnostic calls on public authored cases; lexical and encoder aggregates tied, both failed unsupported-query abstention; no model adoption |
| [Dependency currency](docs/testing/dependency-currency-2026-10-18.json), [tool pins](docs/testing/dependency-tools-2026-10-18.json) and [security settings](docs/testing/security-settings-2026-10-18.json) | Dated reviewed selections and observed settings, not perpetual freshness or conformance |
| [Audit dispositions](docs/testing/audit-remediation-2026-10-18.md) and [CodeQL triage](docs/testing/codeql-triage-2026-10-18.md) | Specific corrected findings and unresolved authority/quality issues; per-alert dispositions are not query exclusions |

The [2026-10-19 lock-maintenance service successor](docs/testing/lock-maintenance-service-2026-10-19.json)
records successful actual service and credential-isolation runs on both LTS distro
interpreters at `237660c0`, with the exact updated dependency lock and unchanged
application wheel. This remains core-service fixture evidence; foundation CI
separately verifies the complete runtime/retrieval profiles.

## Open acceptance and release limits

The [backlog](docs/implementation-backlog.md) is the canonical unfinished-work
ledger; the [roadmap](ROADMAP.md) groups its delivery scope. Retain local,
cloud, domain and remote profiles even when their implementation is incomplete.
The [architecture](docs/architecture.md), [profile specifications](docs/profiles/)
and [STPA analysis](docs/assurance/stpa.md) distinguish target controls from bounded
implemented refinements. Security references are adopted engineering inputs, not
claims of formal certification or regulatory compliance.

The PR #9 merge message at `e594e949` contains an agent session URL. A full-range
publication scan still reports it; the incremental scan after PR #13 is clean.
Public history has not been rewritten, and content accessibility behind that URL
has not been established. Planned-message checks do not clear the historical
finding or intercept future GitHub UI edits automatically. PR #23 merge
`02685c13` later copied public upstream release-note URLs into Git metadata and
failed the same policy. The [merge-message settings repair](docs/testing/merge-message-settings-2026-10-19.json)
sets blank default bodies while preserving history and the scanner. New
incremental passes exclude these reviewed historical findings; they do not clear
them.

Keep operational sources, hostnames, credentials, prompts, private inventories,
checkpoints and deployment configuration outside Git and public CI. Prototype
code is feature/failure evidence, never a correctness oracle or a public fixture
source. A private checkpoint is not a consumer export; a verified quote is not a
true assertion; an approved adapter is not permission for remote disclosure.
