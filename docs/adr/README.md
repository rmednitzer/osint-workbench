# Architecture decision records

A status word records the state of a design decision, not of its implementation.
[STATUS](../../STATUS.md) records what is implemented and tested. Record bodies
are not rewritten: a later change is appended as a dated note or made in a new
record. Read the notes at the end of a record before relying on its body.

Status is the first sentence of each record's `Status:` line, without the date
and owner; "not stated" means the record has no such line and gives its status in
prose. The last column lists later records that the record's notes or status name, or that declare a change to it.
It includes refinements and partial supersessions, so read the linked record for
the exact relation.

| ADR | Decision | Status | Successor or superseding ADR |
| --- | --- | --- | --- |
| [0001](0001-standalone-extraction.md) | Extract a standalone package through a positive allowlist | PROPOSED |  |
| [0002](0002-data-store.md) | PostgreSQL is the record, graph, job and accounting authority | PROPOSED, revision 2 | [0010](0010-durable-workflows.md), [0018](0018-local-retrieval-reference.md), [0019](0019-proposals-and-local-generation.md), [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md), [0044](0044-ledger-integration-boundaries.md) |
| [0003](0003-mcp-boundary.md) | Read-only MCP adapter with typed, capability-scoped tools | PROPOSED, revision 2 | [0017](0017-remote-mcp.md), [0039](0039-mcp-v2-dependency-refresh.md) |
| [0004](0004-source-configuration.md) | Keep source selection and source URLs outside the repository | PROPOSED |  |
| [0005](0005-retrieval-baseline.md) | Hybrid retrieval and model lifecycle are a complete profile | PROPOSED, revision 2 | [0019](0019-proposals-and-local-generation.md), [0034](0034-bounded-query-coalescing.md) |
| [0006](0006-evidence-semantics.md) | Keep evidence, derivation and review states separate from truth claims | PROPOSED, revision 2 | [0019](0019-proposals-and-local-generation.md), [0031](0031-offline-advisory-observations.md) |
| [0007](0007-verification.md) | Test installed artifacts against real boundaries with independent oracles | PROPOSED, revision 2 | [0025](0025-frozen-offline-quality-diagnostics.md), [0035](0035-python-ubuntu-runtime-support.md), [0050](0050-required-lts-and-optional-python-profiles.md) |
| [0008](0008-publication.md) | Bind privacy review to the exact release bytes | PROPOSED | [0036](0036-publication-security-evidence.md), [0044](0044-ledger-integration-boundaries.md) |
| [0009](0009-deployment-sovereignty.md) | Local-first profiles; remote use only by explicit governed exception | PROPOSED, revision 2 | [0026](0026-bounded-process-supervision.md), [0028](0028-isolated-enabled-source-service-fixture.md), [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md) |
| [0010](0010-durable-workflows.md) | Durable jobs with leases, fencing and a transactional outbox | ACCEPTED for local workflow core; remote effects remain proposed | [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md), [0044](0044-ledger-integration-boundaries.md) |
| [0011](0011-model-runtime.md) | Explicit model manifests and owned model resources | PROPOSED | [0019](0019-proposals-and-local-generation.md), [0037](0037-inference-custody-python-sbom.md) |
| [0012](0012-cloud-policy.md) | Gate cloud dispatch by data class, capability, sovereignty and budget | PROPOSED | [0042](0042-governed-compatible-cloud-route.md) |
| [0013](0013-accounting-batch.md) | Reconciled operation and cost ledger per currency | PROPOSED | [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md), [0044](0044-ledger-integration-boundaries.md) |
| [0014](0014-derived-intelligence.md) | Separate source facts, model proposals and domain interpretations | PROPOSED | [0019](0019-proposals-and-local-generation.md) |
| [0015](0015-quality-gates.md) | Evaluate quality and drift against frozen cases | PROPOSED |  |
| [0016](0016-lifecycle-publication.md) | Treat retention and outbound publication as separate controlled effects | PROPOSED | [0021](0021-logical-lifecycle-and-restore-policy.md), [0022](0022-reviewed-orphan-garbage-collection.md), [0032](0032-transactional-retired-record-purge.md), [0044](0044-ledger-integration-boundaries.md) |
| [0017](0017-remote-mcp.md) | Optional authenticated remote MCP profile | PROPOSED |  |
| [0018](0018-local-retrieval-reference.md) | Bounded local CPU retrieval with exact pgvector search | ACCEPTED for the reference subset | [0019](0019-proposals-and-local-generation.md), [0020](0020-bounded-private-recovery.md), [0021](0021-logical-lifecycle-and-restore-policy.md), [0032](0032-transactional-retired-record-purge.md), [0041](0041-explicit-retrieval-exclusions.md) |
| [0019](0019-proposals-and-local-generation.md) | Native local generation yields proposals that need operator review | ACCEPTED for local reference implementation | [0036](0036-publication-security-evidence.md), [0037](0037-inference-custody-python-sbom.md), [0038](0038-native-file-evidence-notices.md), [0051](0051-honest-assertion-label-bindings.md) |
| [0020](0020-bounded-private-recovery.md) | Restore bounded private checkpoints before expanding lifecycle effects | ACCEPTED for the reference profile | [0021](0021-logical-lifecycle-and-restore-policy.md), [0032](0032-transactional-retired-record-purge.md), [0040](0040-feed-item-version-reuse.md), [0041](0041-explicit-retrieval-exclusions.md), [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md), [0078](0078-streamed-checkpoints.md) |
| [0021](0021-logical-lifecycle-and-restore-policy.md) | Logical retention, holds and tombstones, reconciled with policy at restore | ACCEPTED for the bounded reference profile | [0032](0032-transactional-retired-record-purge.md), [0082](0082-lifecycle-capacity.md) |
| [0022](0022-reviewed-orphan-garbage-collection.md) | Delete orphan objects only from a reviewed plan with a durable journal | ACCEPTED for the bounded reference profile | [0032](0032-transactional-retired-record-purge.md), [0033](0033-durable-store-admission.md), [0083](0083-gc-batches.md) |
| [0023](0023-durable-conditional-acquisition.md) | Persist due times and HTTP validators per source | ACCEPTED for the bounded RSS/Atom profile | [0027](0027-collector-database-authority.md), [0029](0029-bounded-retry-after-scheduling.md), [0032](0032-transactional-retired-record-purge.md), [0040](0040-feed-item-version-reuse.md) |
| [0024](0024-observed-source-reconciliation.md) | Reconcile observed source heads separately from replay | ACCEPTED for the bounded collector | [0040](0040-feed-item-version-reuse.md) |
| [0025](0025-frozen-offline-quality-diagnostics.md) | Freeze offline ranking diagnostics before pretrained execution | ACCEPTED for bounded diagnostic execution |  |
| [0026](0026-bounded-process-supervision.md) | Bound collector runs with an external process supervisor | ACCEPTED for the reference collector units; bounded disposable-runner execution passed in the profile receipt | [0027](0027-collector-database-authority.md), [0035](0035-python-ubuntu-runtime-support.md) |
| [0027](0027-collector-database-authority.md) | Give the collector its own narrow database role | ACCEPTED for the CLI/reference collector boundary | [0040](0040-feed-item-version-reuse.md) |
| [0028](0028-isolated-enabled-source-service-fixture.md) | Test enabled acquisition through an isolated real service fixture | ACCEPTED for explicit disposable-runner acceptance |  |
| [0029](0029-bounded-retry-after-scheduling.md) | Persist bounded per-source `Retry-After` delays | ACCEPTED for the bounded acquisition profile |  |
| [0030](0030-native-transport-trust-verification.md) | Verify transport trust boundaries with native synthetic peers | ACCEPTED for transport verification |  |
| [0031](0031-offline-advisory-observations.md) | Keep attributed advisory observations separate from assessment | ACCEPTED for the bounded offline envelope | [0086](0086-advisory-envelope-v2.md) |
| [0032](0032-transactional-retired-record-purge.md) | Commit retired-record purge and its decision in one transaction | ACCEPTED and implemented within the bounded SQL profile | [0041](0041-explicit-retrieval-exclusions.md), [0042](0042-governed-compatible-cloud-route.md), [0043](0043-remote-attempt-settlement.md), [0044](0044-ledger-integration-boundaries.md), [0081](0081-purge-receipt-read.md), [0082](0082-lifecycle-capacity.md) |
| [0033](0033-durable-store-admission.md) | Hold filesystem store admission through evidence-reference commits | ACCEPTED and implemented within the local Linux profile | [0083](0083-gc-batches.md) |
| [0034](0034-bounded-query-coalescing.md) | Share only in-flight identical embedding queries | ACCEPTED and implemented |  |
| [0035](0035-python-ubuntu-runtime-support.md) | Test the native Python versions of both Ubuntu LTS releases | ACCEPTED; runtime qualification partly superseded by ADR-0050 | [0039](0039-mcp-v2-dependency-refresh.md), [0050](0050-required-lts-and-optional-python-profiles.md) |
| [0036](0036-publication-security-evidence.md) | Bind publication checks and build evidence to reviewed source | ACCEPTED; runtime qualification partly superseded by ADR-0050 | [0037](0037-inference-custody-python-sbom.md), [0038](0038-native-file-evidence-notices.md), [0044](0044-ledger-integration-boundaries.md), [0050](0050-required-lts-and-optional-python-profiles.md) |
| [0037](0037-inference-custody-python-sbom.md) | Anchor inference marker custody and bind Python supply-chain evidence | ACCEPTED | [0038](0038-native-file-evidence-notices.md) |
| [0038](0038-native-file-evidence-notices.md) | Bind recorded native-file identities and supplementary notices | ACCEPTED |  |
| [0039](0039-mcp-v2-dependency-refresh.md) | Adopt MCP SDK v2 with explicit read and telemetry boundaries | ACCEPTED; runtime qualification partly superseded by ADR-0050 | [0050](0050-required-lts-and-optional-python-profiles.md) |
| [0040](0040-feed-item-version-reuse.md) | Reuse unchanged feed item versions | ACCEPTED for the bounded collector |  |
| [0041](0041-explicit-retrieval-exclusions.md) | Record encoder content refusals as explicit retrieval exclusions | ACCEPTED for the reference retrieval profile |  |
| [0042](0042-governed-compatible-cloud-route.md) | One governed compatible cloud route with a reservation ledger | ACCEPTED for the bounded compatible-route slice | [0043](0043-remote-attempt-settlement.md), [0044](0044-ledger-integration-boundaries.md), [0064](0064-security-scan-control-boundaries.md), [0080](0080-remote-job-admission.md) |
| [0043](0043-remote-attempt-settlement.md) | Settle remote attempts by evidence-bound operator assertion | ACCEPTED for the bounded settlement slice | [0044](0044-ledger-integration-boundaries.md) |
| [0044](0044-ledger-integration-boundaries.md) | Admit reservations on fresh snapshots and keep the ledger through purge | Accepted |  |
| [0045](0045-bounded-operational-profile.md) | Bounded chunk worker, read-only health and explicit evidence sharing | Accepted | [0053](0053-reviewer-database-authority.md), [0064](0064-security-scan-control-boundaries.md), [0066](0066-scoped-evidence-reads.md), [0067](0067-profile-readiness.md) |
| [0046](0046-authenticated-api-acquisition.md) | Bounded authenticated JSON API acquisition | Accepted | [0070](0070-text-storage-limits.md) |
| [0047](0047-scheduled-api-service.md) | Supervise explicit API acquisition ticks with a systemd timer | Accepted |  |
| [0048](0048-kev-catalogue-adapter.md) | Explicit KEV catalogue format adapter | Accepted |  |
| [0049](0049-oauth-client-credentials.md) | OAuth client credentials limited to one acquisition tick | Accepted |  |
| [0050](0050-required-lts-and-optional-python-profiles.md) | Require the two Ubuntu LTS profiles; other interpreters are optional | ACCEPTED |  |
| [0051](0051-honest-assertion-label-bindings.md) | Name assertion label bindings without claiming source mentions | ACCEPTED | [0053](0053-reviewer-database-authority.md) |
| [0052](0052-local-inference-chat-api.md) | Explicit operator-controlled local chat API profile | ACCEPTED | [0063](0063-supervised-local-api-enrichment.md), [0064](0064-security-scan-control-boundaries.md), [0069](0069-readiness-before-claim.md) |
| [0053](0053-reviewer-database-authority.md) | Separate reviewer database credential for review acceptance | ACCEPTED for the bounded CLI/SQL profile; candidate verification is subject to the exact PR checks |  |
| [0054](0054-explicit-chunk-operations.md) | Explicit chunk enqueue operations and reported dispositions | ACCEPTED for the bounded chunk/ingestion profile |  |
| [0055](0055-frozen-reranker-diagnostics.md) | Frozen stand-alone local reranker diagnostics | ACCEPTED for bounded offline CPU diagnostics |  |
| [0056](0056-index-encoder-custody.md) | Bind index operations to an owned encoder configuration | ACCEPTED for the bounded local retrieval profile |  |
| [0057](0057-read-reranker-custody.md) | Bind read reranking to an owned reranker configuration | ACCEPTED for the bounded local read profile |  |
| [0058](0058-kev-advisory-projection.md) | Evidence-verified, read-only KEV advisory projection | ACCEPTED for the bounded operator read |  |
| [0059](0059-chunk-output-integrity.md) | Verify retained chunk output before completing a job | ACCEPTED for the bounded character worker |  |
| [0060](0060-expiry-safe-hybrid-pagination.md) | Hydrate hybrid candidates in one visibility-checked statement | ACCEPTED for the bounded exact hybrid profile |  |
| [0061](0061-isolated-compose-core-acceptance.md) | Opt-in disposable Compose test of the core profile | ACCEPTED for a disposable synthetic test profile | [0064](0064-security-scan-control-boundaries.md) |
| [0062](0062-bounded-static-html-acquisition.md) | Opt-in bounded static HTML acquisition | ACCEPTED for the bounded static-text profile |  |
| [0063](0063-supervised-local-api-enrichment.md) | Opt-in bounded supervised enrichment through the local API | ACCEPTED for opt-in supervised execution | [0064](0064-security-scan-control-boundaries.md), [0069](0069-readiness-before-claim.md) |
| [0064](0064-security-scan-control-boundaries.md) | Artifact continuity, bounded evidence store and separate worker authority | implemented; hosted and operational qualification remain separate |  |
| [0065](0065-paired-ranking-comparison.md) | Describe paired ranking changes without adopting a model | ACCEPTED for bounded offline comparison |  |
| [0066](0066-scoped-evidence-reads.md) | Scope reads by source and publication time before ranking | not stated | [0067](0067-profile-readiness.md) |
| [0067](0067-profile-readiness.md) | Report profile observations separately from readiness policy | not stated |  |
| [0068](0068-domain-observation-history.md) | Keep domain observations separate from accepted state | ACCEPTED for bounded offline snapshots |  |
| [0069](0069-readiness-before-claim.md) | Check shared readiness before claiming local enrichment | ACCEPTED for the two local enrichment adapters | [0080](0080-remote-job-admission.md) |
| [0070](0070-text-storage-limits.md) | Bound the full-text index and refuse unstorable items one by one | ACCEPTED for document acceptance and acquisition |  |
| [0071](0071-feed-entries-and-block-breaks.md) | Accept incomplete feed entries and break lines at block elements | ACCEPTED for feed and static HTML extraction |  |
| [0072](0072-identifier-search.md) | Index CVE and GHSA identifiers without word positions | ACCEPTED for lexical search and hybrid lexical candidates |  |
| [0073](0073-staging-file-quarantine.md) | Clear abandoned staging files under exclusive store admission | ACCEPTED for the local evidence store |  |
| [0074](0074-job-repair.md) | Repair failed jobs, and count only unfinished work | ACCEPTED | [0080](0080-remote-job-admission.md) |
| [0075](0075-holds-after-retirement-and-capacity-report.md) | Hold retired records and report usage against the dataset ceilings | ACCEPTED for the reference lifecycle and diagnostics |  |
| [0076](0076-quality-targets.md) | Numeric quality targets before candidate evaluation | ACCEPTED as targets; no candidate has been measured | [0079](0079-numbers-in-the-quotation.md) |
| [0077](0077-closure-purge-and-run-history-pruning.md) | Purge reads only its target, and run history can be pruned | ACCEPTED for the reference maintenance commands | [0081](0081-purge-receipt-read.md), [0084](0084-retain-run-references.md) |
| [0078](0078-streamed-checkpoints.md) | Checkpoints are written and read as a stream | ACCEPTED for the reference recovery commands | [0082](0082-lifecycle-capacity.md) |
| [0079](0079-numbers-in-the-quotation.md) | Refuse a claim whose number is not in its quotation | ACCEPTED for proposals of every generator route |  |
| [0080](0080-remote-job-admission.md) | Commit a remote job claim before the first request write | PROPOSED for the governed compatible route |  |
| [0081](0081-purge-receipt-read.md) | Read a recorded purge without applying a plan | PROPOSED for the reference maintenance commands |  |
| [0082](0082-lifecycle-capacity.md) | Reserve policy capacity in the writing transaction | PROPOSED for the reference PostgreSQL profile |  |
| [0083](0083-gc-batches.md) | Review orphan objects in bounded batches | PROPOSED for the reference maintenance commands |  |
| [0084](0084-retain-run-references.md) | Keep the first run for each source and raw body | ACCEPTED for the reference maintenance commands |  |
| [0085](0085-bounded-mcp-admission.md) | Bound stdio tool-call rate and actual outstanding backend work | ACCEPTED for the bounded stdio server |  |
| [0086](0086-advisory-envelope-v2.md) | Preserve legacy advisory bytes while adding an explicit namespaced v2 envelope | ACCEPTED for the opt-in offline v2 envelope |  |
| [0087](0087-mcp-startup-evidence.md) | Check one visible evidence pair before stdio and align protocol metadata, errors and timestamps | ACCEPTED for the bounded stdio server |  |
| [0088](0088-retrieval-profile-status.md) | Admit retrieval through a recorded profile version without exposing migration history | ACCEPTED for retrieval profile 6 |  |
| [0089](0089-feed-hidden-regions.md) | Exclude matched feed regions without suppressing an unclosed field tail | ACCEPTED for RSS/Atom extraction |  |
