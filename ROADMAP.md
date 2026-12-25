# Capability roadmap

The goal is a self-hostable, source-configurable workbench for collecting,
preserving, enriching and retrieving evidence, with scoped MCP reads. The complete
programme stays in scope. A small core or a large test count does not establish
full acceptance.

This page groups the scope. [STATUS](STATUS.md) says what works today and how it was
tested. The [backlog](docs/implementation-backlog.md) owns the open items, their
priority and the evidence that closes them.

| Delivery group | Existing foundation | Remaining direction | Backlog |
| --- | --- | --- | --- |
| Acquisition | RSS/Atom, static HTML, bounded JSON APIs, OAuth client credentials and KEV-format catalogues. Conditional requests, backoff and due scheduling | Rights signals, partial and changed sources, further formats and authentication, isolated JavaScript rendering, qualified real providers | [ACQ](docs/implementation-backlog.md#acquisition-and-parsing) |
| Evidence and workflows | Immutable versions, private content-addressed storage, fenced leases, retries, repair of failed jobs, quarantine of abandoned staging files, separate worker roles and read-only inspection | A store check before a chunk job is claimed, dependency scheduling and automatic backfill | [JOB](docs/implementation-backlog.md#jobs-and-orchestration), [EVD](docs/implementation-backlog.md#evidence-store-and-recovery) |
| Retrieval | Lexical search with source and publication time filters and a separate index of CVE and GHSA identifiers. Local ONNX embeddings, exact pgvector ranking, rank fusion and pair reranking with explicit exclusions | Language handling, a text index that the reader's search uses, an answerability rule, a labelled fallback when inference fails, larger and resumable generations, optional approximate index with an exact oracle | [RET](docs/implementation-backlog.md#retrieval) |
| Local inference | Native and local chat API generation, encoding and reranking against synthetic models. One cooperative admission lock, checked before a job is claimed | Licensed models with measured quality, qualified servers, controlled model promotion, resource and fairness limits, acceleration profiles | [INF](docs/implementation-backlog.md#local-inference-and-models) |
| Enrichment, context and briefings | Typed proposals with exact quotes, review through a separate database credential, cited briefings | Long documents, support per label, aliases and merges, contradictions, workspace context, an analyst workflow, model-written analysis, independent evaluation of support and omissions | [ENR](docs/implementation-backlog.md#enrichment-graph-and-context), [BRF](docs/implementation-backlog.md#briefings-and-quality) |
| Vulnerability and regulatory intelligence | Strict offline advisory envelope, KEV projection for operators, domain observations with reviewed acceptance and history | Persisted CVE, vendor, OSV and EPSS observations, applicability to installed software, instruments, procedures and date types of regulation | [VUL](docs/implementation-backlog.md#vulnerability-intelligence), [REG](docs/implementation-backlog.md#regulatory-intelligence) |
| Optional cloud and accounting | One compatible enrichment route with policy refusal, reservations, retained unknown exposure, a dispatcher database role and manual settlement | A supervised dispatcher with its own egress boundary, vendor adapters, streaming, batches, invoice reconciliation and corrections, evidence from a real provider | [CLD](docs/implementation-backlog.md#governed-cloud-and-accounting) |
| MCP and authorization | Seven typed read-only stdio tools with bounded pages | Authenticated remote transport, authorization per request and principal, tested assistant clients | [MCP](docs/implementation-backlog.md#mcp-and-authorization) |
| Recovery and lifecycle | Private streamed checkpoint and restore with reported ceilings, retention, holds, retirement, orphan collection, SQL purge of one item and pruning of old collection runs | Measured checkpoint ceilings, encrypted and scheduled checkpoints, erasure of all copies, full-host recovery | [REC](docs/implementation-backlog.md#evidence-store-and-recovery) |
| Operations and publication | Service templates for collection, chunking, health and local enrichment, an offline template check, a container test profile, signed build evidence | Monitoring with verified alert delivery, capacity baselines, consumer export and publishing bound to an accepted product, a first release | [OPS](docs/implementation-backlog.md#deployment-and-operations), [EXP](docs/implementation-backlog.md#export-and-publication), [SEC](docs/implementation-backlog.md#secure-development-and-release) |

Establish lifecycle, recovery and permission boundaries before adding effects that
depend on them. Parsing, domain contracts and quality design can advance
separately. New remote or publishing paths keep the existing release, budget,
disclosure and reconciliation prerequisites. Keep the useful intent of the
[prototype](docs/prototype-lessons.md) and correct its failure modes. Never import
private catalogues, units, prompts or operating history as public fixtures.

Each increment needs reviewable code and configuration, the relevant ADR and STPA
allocation, tests that detect the consequential failure, and results bound to one
source revision and artifact. No remaining profile is dropped merely to claim
completion.

The [alignment review of 2026-10-19](docs/testing/roadmap-alignment-2026-10-19.md)
and the [coverage table](docs/implementation-backlog.md#requirement-and-scenario-coverage)
account for every requirement and full scenario. The
[audit of 2026-12-24](docs/testing/repository-audit-2026-12-24.md) compared this
programme with the code and with current standards. Passing regression tests do not
promote a profile to full acceptance.
