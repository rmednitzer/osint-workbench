# Evidence index

This directory holds dated evidence and the target
[verification plan](verification-plan.md). Every record is bound to the commit,
artifact and environment that it names. A record never applies to a later
revision, and a passing record does not close a requirement or full scenario.
[STATUS](../../STATUS.md#evidence-for-the-current-code) names the evidence for the
current code.

Records are not rewritten. A correction is a new dated file or an appended
successor note. Add a row here with each new record.

## Reviews

| Date | Record | Question it answers |
| --- | --- | --- |
| 2027-01-02 | [Cloud charge rounding](cloud-decimal-accounting-2027-01-02.md) | How caller precision affected reservations, estimates and the decision one billionth above a route cap |
| 2026-12-31 | [Static analysis scope](static-analysis-2026-12-31.md) | Which modules and scripts the gate checks, what new-file and suppression errors it refuses, and which type diagnostics remain |
| 2026-12-31 | [Acquisition interruption and replay](acquisition-interruptions-2026-12-31.md) | How collector runs, objects and jobs reconcile after interruption, which generation stays readable and how the reader reports a connection outage |
| 2026-12-30 | [Collection freshness](collection-freshness-2026-12-30.md) | Whether real-clock staleness, conditional/manual reuse, a failed fetch and disabled sources keep collection clocks separate from publisher dates on installed application bytes |
| 2026-12-30 | [Clone-local setup preflight](guard-setup-preflight-2026-12-30.md) | Whether setup input refusals precede local writes, preserve hook/config inputs and retain normal synthetic Git flows |
| 2026-12-30 | [Retrieval consistency](retrieval-consistency-2026-12-30.md) | Whether one real stdio MCP session distinguishes lexical no hits from an owned reader TCP outage/recovery, and a paused native read keeps its accepted generation and exact fixture citations |
| 2026-12-29 | [Collector process replay](collector-process-replay-2026-12-29.md) | Whether independent installed collector processes account for source-lock contention, immutable replay and changed bytes without duplicate or lost accepted effects |
| 2026-12-29 | [Native fixture security](native-fixture-security-2026-12-29.md) | Which upstream fixes the v1.2.0/b13368 source contains, which advisories remain unresolved or mitigated, and what the local synthetic qualification establishes |
| 2026-12-29 | [Acceptance coverage](acceptance-coverage-2026-12-29.md) | Which parts of E02, E04 to E09, E11 and E12 are exercised at `fecfebe`, and which obligations remain open |
| 2026-12-29 | [Resolver partial-frame deadline](dns-deadline-2026-12-29.md) | Whether the short deadline is independent of interpreter startup, still rejects an overrun and passes the declared CPU load |
| 2026-12-28 | [Collection run retention](run-retention-2026-12-28.md) | Which runs and raw bodies survive pruning, garbage collection and restore for stable and changing sources |
| 2026-12-28 | [Lifecycle policy ceilings](policy-ceilings-2026-12-28.md) | What happened at exactly 100,000 policy rows or 32 MiB, and when adding one row or byte |
| 2026-12-28 | [Evidence allocation](evidence-allocation-2026-12-28.md) | How long new writes took on a local overlay and what happened when two writers competed for the last slot |
| 2026-12-25 | [Streamed checkpoint CodeQL alerts](checkpoint-codeql-triage-2026-12-25.md) | Why four path alerts of pull request 102 were dismissed |
| 2026-12-25 | [Staging and capacity CodeQL alerts](staging-codeql-triage-2026-12-25.md) | Why nine path alerts of pull request 101 were dismissed |
| 2026-12-24 | [Repository audit](repository-audit-2026-12-24.md) | Which defects, stale claims and open standards questions exist at `e9482111` |
| 2026-10-19 | [Roadmap alignment](roadmap-alignment-2026-10-19.md) | Which workstream owns each requirement and full scenario |
| 2026-10-19 | [Test cost](test-cost-review-2026-10-19.md) | Where test time goes, and which costs were cut without dropping a case |
| 2026-10-19 | [OAuth fixture CodeQL alerts](oauth-codeql-triage-2026-10-19.md) | Why two alerts were dismissed |
| 2026-10-18 | [Audit dispositions](audit-remediation-2026-10-18.md) | What the review of `a5251478` found, corrected and left open |
| 2026-10-18 | [Documentation coherence](documentation-coherence-2026-10-18.md) | How documents were reconciled with code at `d01f80ac` |
| 2026-10-18 | [Inference and SBOM review](inference-sbom-review-2026-10-18.md) | Marker custody, the first Python SBOM and eight CodeQL path alerts |
| 2026-10-18 | [CodeQL triage](codeql-triage-2026-10-18.md) | The first alerts and their individual dispositions |
| 2026-10-17 | [Audit remediation](audit-remediation.md) | Evidence-store and parser faults found at `52610dcd` |

## Hosted runs

The [run export of 2026-12-24](workflow-runs-2026-12-24.json) keeps the facts of
every run that tracked files cited by number at `e9482111`, plus six later ones.
GitHub deletes runs after its retention period, so use the export when a link no
longer opens. [Evidence retention](../repository-maintenance.md#evidence-retention)
has the dates.

## Disposable service acceptance

These runs start the real systemd units on throwaway hosted runners with
synthetic peers. None contacts a provider or an operational host. Schema means the
core schema version.

| Commit | Schema | Run | Record | What it added |
| --- | --- | --- | --- | --- |
| `064be8bb` | 7 | 39063644712 | [Collector deployment](collector-deployment.json) | Collector account, sandbox, state directory, supervisor timeout, conditional requests, retry and timer |
| `ebdbf666` | 10 | 39136643892 | [Documentation successor](documentation-service-2026-10-18.json) | The collector checks on both LTS platforms, with head reuse |
| `d4a1e64b` | 10 | 39140321865 | [Operational profile](operational-service-2026-10-18.json) | Chunk worker, health and shared read custody. [Details](operational-acceptance-2026-10-18.md) include the foundation run of the same commit |
| `9c03e4eb` | 11 | 39153966588 | [Scheduled API](scheduled-api-service-2026-10-18.json) | API collection over TLS, credential failure and replacement, continuation |
| `e3e13af7` | 11 | 39154880281 | [Scheduled API hardening](scheduled-api-hardening-2026-10-18.json) | Explicit TLS minimum and a hash-only peer verifier in the fixture |
| `2789f99b` | 11 | 39166863336 | [KEV format](kev-service-2026-10-18.json) | Catalogue collection, replay and schema refusal |
| `a567d10a` | 11 | 39170561506 | [OAuth](oauth-service-2026-10-19.json) | Client-credentials exchange, denial, backoff and non-retention |
| `237660c0` | 11 | 39218774672 | [Lock maintenance](lock-maintenance-service-2026-10-19.json) | The same profiles with an updated dependency lock |
| `67dad7f6` | 12 | 39434384345 | Run export | Static HTML acquisition: collector account, conditional reuse and versions, parser failure recovery, extractor identity, worker and reader |
| `42b61dfb` | 12 | 39554107050 | Run export | Local API enrichment: identity, batch cap, credential recovery, and uncertainty that survives a restart |
| `72da7b60` | 13 | 39988687211 | Run export | The same checks with separate worker credentials |
| `ab73c240` | 13 | 51531270915 | Run export | Format 2 health report, missing reader socket and timer recovery. One leg passed on its second attempt |
| `c296cc72` | 14 | 51589714117 | [Service acceptance](service-acceptance-2026-12-24.json) | First run on core schema 14. The credential harness failed on Ubuntu 24.04, every other check passed |
| `d7215ab1` | 14 | 51593406405, 51593852367 | [Service acceptance](service-acceptance-2026-12-24.json) | Corrected credential harness. Both runs passed, the second one with a `noexec` `/run` on Ubuntu 24.04 |
| `de1ecbab` | 14 | 51666892207 | [Readiness acceptance](readiness-acceptance-2026-12-24.json) | Local API enrichment leaves queued jobs unclaimed during a server outage and an unresolved receipt. The record also holds the foundation run of the same commit |
| `87e801b0` | 15 | 51752010372 | [Text storage acceptance](text-storage-acceptance-2026-12-25.json) | The same checks on core schema 15. The record also holds the foundation run of the same commit and both runs of the commit before it. There the container restore failed, because its login has only table rights and could not execute the new index function |
| `8e93c1d9` | 16 | 51776497952 | [Core 16 acceptance](core-16-acceptance-2026-12-25.json) | The same checks on core schema 16. A completed chunk job leaves nothing pending, and an unclaimed job fails the health check. The record also holds the foundation run of the same commit |
| `be75b13a` | 16 | 51803923238 | [Streamed checkpoints](streamed-checkpoints-acceptance-2026-12-25.json) | The same checks with checkpoint format 3 in the code. This run takes no checkpoint. The record also holds the foundation run of the same commit, whose tests and container profile do |

## Foundation and profile records

| Record | Scope |
| --- | --- |
| [Local network/privacy matrix](network-privacy-2026-12-29.md#committed-qualification-successor-2026-12-29) | ACQ-23 committed local profile at `9408ba7f`: all 79 matrix/DNS/TLS/API cases passed on each installed LTS; source 1,864 passed plus four retained systemd host failures. Exact build/runtime inputs and earlier trial history are recorded. Hosted gates remain separate; full E09, ACQ-11 and SEC-22 stay open |
| [Combined evidence state](combined-evidence-state-2026-12-29.md) | Installed application `8941965d` and exact new test bytes: four short authored documents through native reader and real MCP, independent integrity/review/source-time states, pending exclusion and unassessed diversity. Bounded RET-14 evidence, not full E11 or semantic-quality acceptance |
| [Foundation receipt](verification-evidence.json) | `064be8bb`: 630 installed-wheel tests, core schema 7, with the validation history before it |
| [Signed main build](streamed-checkpoints-main-2026-12-25.json) | `e147ea5e`: signing, download check, 2,288 tests per platform and CodeQL on `main` with checkpoint format 3 |
| [Query coalescing](query-coalescing.json) | `79a167b9`: 645 tests with shared in-flight query embeddings |
| [Profile diagnostics](profile-diagnostics.json) | Early hosted encoder and service probes, including the failed attempts |
| [Public encoder diagnostic](public-encoder-diagnostic-307766f/) | Six documents and eight queries with one pretrained encoder and a token-overlap baseline. Both missed the frozen abstention target |
| [Runtime policy](runtime-ci-policy-2026-10-19.json) | The move to two required LTS platforms |

## Dependencies, tools and settings

| Record | Scope |
| --- | --- |
| [Currency](dependency-currency-2026-10-18.json), [audit](dependency-audit-2026-10-18.json), [tools](dependency-tools-2026-10-18.json) | State of locked packages, advisories and pinned tools on 2026-10-18 |
| Lock maintenance: [10-19](lock-maintenance-2026-10-19.json), [10-20](lock-maintenance-2026-10-20.json), [11-05](lock-maintenance-2026-11-05.json), [11-05 successor](lock-maintenance-2026-11-05-successor.json), [11-05 pydantic](lock-maintenance-2026-11-05-pydantic.json), [11-07](lock-maintenance-2026-11-07.json), [11-16](lock-maintenance-2026-11-16.json), [11-16 ml-dtypes](ml-dtypes-maintenance-2026-11-16.json) | Reviews of the wheels changed by the lock updates of these dates: hashes, licence texts and native files. Not every lock update has a record here. The current reviewed state is in the [licence evidence](../security/dependency-licences.md) and the [native policy](../security/native-components.md) |
| [Repository settings](repository-settings.json), [security settings](security-settings-2026-10-18.json), [merge messages](merge-message-settings-2026-10-19.json) | Hosted settings before and after each change. The records show the state on their date only |

## Application wheel comparisons

Each file compares the application wheel before and after a change: the changed
members, whether metadata and licence bytes changed, and a count of native files.
Some files also list added or removed members and give digests. The files are named
`*-wheel-DATE.json`; `readme-alignment-secret-successor-2026-10-19.json` is one of
them under another name. None of them is a licence approval.

Not every change that alters the wheel metadata has a file here. The current
reviewed state and the history are in the
[licence evidence](../security/dependency-licences.md).
