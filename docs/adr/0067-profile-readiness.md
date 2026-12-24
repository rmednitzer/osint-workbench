# ADR-0067. Separate profile observations from readiness policy

Accepted for the local reference profile on 2026-12-24. This refines
[ADR-0045](0045-bounded-operational-profile.md) and
[ADR-0066](0066-scoped-evidence-reads.md) for R12, R15 and R50.

## Context and decision criteria

An attempt can leave a previous success in place. A generation with a matching
head digest can contain explicit exclusions or lose vectors. Operators need
to tell those cases apart without reading documents, disclosing source details
or changing the meaning of installed health checks.

Preserve the existing reader grants, lifecycle filtering, explicit thresholds
and default JSON. Bound the document sample, keep unavailable counts distinct
from zero and expose only fixed labels and aggregate facts.

## Alternatives

| Option | Consequence |
| --- | --- |
| No change | A current-index pass leaves vector coverage unknown. Operators need separate source-level inspection. |
| Subtract exclusions from corpus size | A missing vector with no recorded exclusion appears covered. |
| Require full coverage by default | Rejects intentional lexical and partial profiles and changes existing automation. |
| Add a versioned observation and an optional strict gate | Preserves existing decisions and allows a caller to require document coverage. Selected. |

## Decision

Offer [format 2](../operational-profile.md#profile-states-and-document-coverage)
through the local health CLI. Report per-profile states separately from the
operator's decision. Count enabled sources with attempts, successes, partial
or failed updates and fresh successes in one query. Keep job limits over all
kinds. On an unavailable reader or an incompatible core schema, withhold
component readiness.

Use the existing bounded head sample in the active-generation statement.
Count each head at most once using the lifecycle-filtered vector and exclusion
views. Only expose counts for a current, compatible generation. The strict gate
also requires a nonempty corpus and a vector for every head. Keep model
execution, document text, identifiers and error strings out of the report.

## Consequences, blast radius and rollback

The extra vector lookups apply only to the opt-in sample. Database work can
exceed returned rows and remains subject to existing timeouts. Source, queue
and index samples can differ in time. Later changes can invalidate a result.
Neither completeness of source history nor vector quality follows from a pass.
The change adds no write authority, migration, MCP selector, runtime dependency,
provider or network endpoint.

For rollback, stop callers that need the strict guarantee before removing the
new flags. Restore the reviewed application and format 1 consumers together.
Preserve the same schema and evidence. Recheck reader access and all configured
limits. Verify vector coverage separately before resuming dependent work.

## Verification

Use [reader and CLI failures](../../tests/test_health.py), [native coverage
and concurrent ingest](../../tests/test_vector_index.py) and the
[hazard checks](../assurance/stpa.md#profile-readiness-adr-0067).
Test the installed wheel on both supported profiles. Supervised deployment
recovery and the full E05, E14, E15 and E46 scenarios remain separate gates.
