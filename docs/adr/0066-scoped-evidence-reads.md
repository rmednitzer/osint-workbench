# ADR-0066. Scope evidence reads before ranking and limit disclosure

Accepted for the local reference profile on 2026-12-23. Verification depends
on the specific installed build. See the [standards mapping](../references.md#s10)
and [hazard analysis](../assurance/stpa.md#scoped-evidence-reads-adr-0066).

## Context and decision criteria

An analyst needs to restrict a query to a source and a publication interval,
understand which rankings contributed and inspect evidence gaps without sending
every excerpt to a client. A compatible generation can predate today's heads.
A writer can also recompute a digest over extra fields in a stored briefing.
For contributors, an unstaged edit can mask different bytes in the Git index.

Preserve the seven read tools, lifecycle authority, immutable identities, bounded
output and local execution. Prefer existing SQL, schema types, Git plumbing and
operator policy. A query, model output or publication finding must never grant
authority to disclose further data.

## Alternatives

| Option | Consequence |
| --- | --- |
| No change | Clients must receive extra text and filter an already limited page. Health cannot distinguish drift from a current compatible index. |
| Filter after fusion or reranking | Higher-ranked ineligible rows can consume the whole candidate budget and suppress an eligible result. |
| Add a separate query service, remote authorizer or model-generated confidence | Introduces another copy, authority or inference boundary. No such dependency is necessary for deterministic selection. |
| Use the existing reader and a separate local release check | Keeps selection before limits, controls the returned fields and checks prospective public bytes without adding a running service. Selected. |

## Decision

- Bind exact source and optional half-open publication bounds to the active
  lifecycle view before lexical and semantic selection. Deduplicate document IDs,
  preserve contribution positions and reapply scope at hybrid hydration under
  [ADR-0060](0060-expiry-safe-hybrid-pagination.md). Keep local reranking bounded.
  Let writers preserve a known publication time on manual text imports. Apply
  the same UTC conversion as the bounded JSON acquisition path. Omitting the
  field preserves the existing undated input and identity calculation.
- Use one strict input contract for MCP discovery and dispatch. The reader also
  validates search semantics. Apply the requested projection after ranking.
  Return document and snapshot IDs only in reference rows. Preserve the existing
  excerpt default and identify the returned text ranges and complete body hash.
- Report index currency separately from encoder compatibility and recorded
  exclusions. Allow the operator to require a matching generation without
  changing the default health policy. Sample generation, registered space,
  exclusions and ordered head IDs in one statement after the profile probes.
  A current index can have partial coverage.
- Validate the closed briefing format, then recheck selection visibility and
  all accepted citations in one statement. Use Read Committed for this check
  and index status. A snapshot fixed by an earlier query can hide a committed
  withdrawal or ingest. Hybrid ranking keeps its repeatable snapshot.
  Check each cited span against its full verified text
  before deriving counts or serving a page. Distinct source IDs and distinct
  text hashes answer separate questions. Neither establishes independence.
- Offer an explicit [local preflight](../publication-privacy.md#local-source-preflight)
  over index, current and prospective files. Check names and bytes with redacted
  findings. Preserve separate checks for archives, Git metadata and planned text.

## Consequences, blast radius and rollback

Strict clients must accept the [new fields](../mcp-read-contract.md) and omit
unused selectors. References can be linked and retrieved by an authorized
client. Scope filters do not isolate workspaces. Candidate limits bound returned
rows, while PostgreSQL can still scan and sort a larger eligible set subject to
the statement timeout. Live pages can change between calls. Malformed or
duplicate-citation digests can become unreadable. Preserve them for review.
No database migration, role, checkpoint, dependency, telemetry or network
endpoint changes.

For rollback, stop clients relying on the new selectors or minimum disclosure
first. Remove the optional current-index requirement from affected invocations.
Restore the reviewed application and compatible clients together, keep the same
schema and evidence, and recheck reader grants and search behaviour. An older
reader can disclose additional fields and overlook malformed products. Suspend
affected reads until a safe version is available. Preserve separate index and
artifact review. Reverting code cannot recall text or IDs already shared.

## Verification

Use [lexical windows](../../tests/test_search.py), [native ranking and
expiry](../../tests/test_vector_index.py), [health failures](../../tests/test_health.py),
[writer-forged digests](../../tests/test_intelligence.py), [real protocol
clients](../../tests/test_mcp_protocol.py), [byte pagination](../../tests/test_mcp_pagination.py)
and [temporary Git repositories](../../tests/test_commit_publication.py).
Require the supported installed profiles. Keep hosted release, independent
semantic evaluation and deployment qualification separate.
