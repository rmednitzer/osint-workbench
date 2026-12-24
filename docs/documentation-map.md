# Documentation authority and maintenance map

This map says what each document can establish. Read the current implementation and
its callers before you change a contract. Read the governing requirements and ADRs
before you decide that existing behaviour is correct. A statement in a document
cannot replace runtime, semantic, provider or recovery evidence.

## Start here

| Question | Canonical source | How to read it |
| --- | --- | --- |
| What is implemented and tested? | [STATUS](../STATUS.md) | Current behaviour, limits, known defects and a named verified baseline |
| What should I build next? | [Implementation backlog](implementation-backlog.md) and [roadmap](../ROADMAP.md) | Open items with priority and closing condition. A target is not a shipped feature |
| How do I work on this repository? | [AGENTS](../AGENTS.md), [CONTRIBUTING](../CONTRIBUTING.md) and [SECURITY](../SECURITY.md) | Shared engineering policy, verification commands and disclosure boundaries |
| How do assistants enter that policy? | [CLAUDE](../CLAUDE.md) and [Copilot instructions](../.github/copilot-instructions.md) | Thin entry points, not separate policies |
| Which command and credential do I need? | [Command and credential reference](command-reference.md) | Every CLI command with its database role and environment |
| What is the intended design? | [Architecture](architecture.md), [profiles](profiles/), [requirements](assurance/requirements.md) and [verification plan](testing/verification-plan.md) | Target responsibilities and full scenarios. Implemented parts are smaller |
| Why was a decision made? | [ADR index](adr/README.md) | Read the status and the successor notes. The original text is never rewritten |
| What can go wrong? | [STPA](assurance/stpa.md), [secure development](security/secure-development.md) and [control evidence](security/control-evidence.md) | Loss and control allocations, security boundaries and assessed controls. No completeness or certification claim |
| What did the reviews find? | [Audit of 2026-12-24](testing/repository-audit-2026-12-24.md) and the earlier [reviews](testing/README.md#reviews) | Dated findings. Open ones are in the backlog |
| Which standards and sources does the design use? | [Design references](references.md) | Stable S identifiers, versions and what was considered but not adopted |
| How do I perform a supported task? | The runbooks below | Current commands, identities, prerequisites, effects, failure states and recovery limits |
| What proves an earlier result? | [Evidence index](testing/README.md) and [build evidence](build-evidence.md) | Exact source, artifact and environment. A receipt never applies to a later revision |
| What did the prototype teach? | [Prototype lessons](prototype-lessons.md) | A dated comparison and a source of intent, never an oracle |

## Current operator contracts

| Task | Runbook |
| --- | --- |
| Collect due RSS/Atom sources and handle validators and backoff | [Scheduled acquisition](scheduled-acquisition.md) |
| Acquire declared static HTML with bounded syntactic extraction | [Static HTML acquisition](static-html-acquisition.md) |
| Acquire explicitly permitted unmetered JSON APIs and resolve credential references | [API acquisition](api-acquisition.md) |
| Obtain a bounded machine-to-machine grant without token retention | [OAuth acquisition](oauth-acquisition.md) |
| Acquire a qualified KEV-format catalogue without inferring exposure | [KEV acquisition](kev-acquisition.md) |
| Process jobs, retries and cancellation | [Durable workflows](workflows.md) |
| Build, activate and query a local retrieval generation | [Local retrieval](local-retrieval.md) |
| Generate proposals, review assertions and read cited products | [Local intelligence](local-intelligence.md) and [local chat API](local-inference-api.md) |
| Provision and use the separate reviewer credential | [Reviewer authority](reviewer-authority.md) |
| Diagnose model quality without claiming adoption | [Local quality](local-quality.md) |
| Reconcile uncertain host-local inference ownership | [Inference marker safety](inference-marker-safety.md) |
| Route explicit cloud work and settle retained exposure | [Cloud routes](cloud-routes.md) |
| Validate an offline advisory observation or project stored KEV evidence | [Advisory records](advisory-records.md) and [KEV operator projection](kev-advisory-projection.md) |
| Record observations, compare generations and accept a reviewed snapshot | [Domain observations](domain-observations.md) |
| Apply retention, holds and logical retirement, and handle personal data | [Lifecycle](lifecycle.md) |
| Capture a private checkpoint and restore an isolated target | [Recovery](recovery.md) |
| Remove unreferenced evidence objects or retired SQL derivatives | [Orphan collection](garbage-collection.md) and [SQL purge](retired-record-purge.md) |
| Run disposable core containers with isolated recovery | [Compose core acceptance](compose-core.md) |
| Install and test the service templates | [Deployment](deployment.md) and [runtime support](runtime-support.md) |
| Supervise bounded processing, read health and assess adoption gates | [Operational profile](operational-profile.md) |
| Connect an MCP client to the seven reads | [MCP read contract](mcp-read-contract.md) |
| Maintain dependencies, hosted controls and publication | [Repository maintenance](repository-maintenance.md) and [publication privacy](publication-privacy.md) |
| Interpret Python, native and licence evidence | [SBOM](sbom.md), [native inventory](native-inventory.md), [licence dispositions](security/dependency-licences.md), [native policy](security/native-components.md) and [notice scope](security/supplementary-notices.md) |

## Coherence rules

1. When behaviour changes, update the runbook, STATUS and the affected backlog and
   target allocations in the same change. Write an ADR for a material decision, not
   for copy editing.
2. Preserve published SQL and historical JSON receipts byte for byte. Explain a
   stale comment in immutable SQL in a successor note. An old schema number or count
   in a historical receipt is not a defect.
3. State the boundary of a guarantee. Input validation, database acceptance, process
   ownership, physical work and external effects are different controls. A read-only
   tool may run configured local inference. It cannot select a model or start
   generation.
4. Separate operator attribution from authentication, provider declarations from
   verified sovereignty, quote coordinates from entailment, and private checkpoints
   from consumer exports.
5. Bind counts of passed, failed and skipped tests to a source and an environment.
   Distinguish syntax checks, fixture integration, disposable service tests and
   operational acceptance. Never weaken an acceptance contract to repair a failing
   check.
6. Run `scripts/check_repository.py`. It checks local links, assistant entry points,
   pinned actions and the schema and register facts in STATUS. It does not check
   prose or external links.
7. Run the publication scans for source, artifacts and planned messages with the
   private denylist outside public CI. A clean new scan does not clear older
   findings.
8. Give each new dated record a row in the [evidence index](testing/README.md), and
   each new runbook a row above.
