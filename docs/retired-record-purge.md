# Retired-record SQL purge

This explicit maintenance command deletes a retired logical item's rows and known
derivatives from the current PostgreSQL dataset. It does not perform physical
media erasure, remove CAS files, expire backups or remove previously disclosed
copies. It is separate from logical retirement and orphan-object GC.

## Authority and upgrade

Use the [current schema pair](../STATUS.md#current-contracts), applied with the
existing explicit migration commands. Core v7 introduced purge authority and the `purge`
event; profile v3 scoped retrieval deletion, profile v4 adds exclusion deletion,
and core v9/v10 make the retained accounting ledger readable to the purger.
Core v16 adds indexes for purge and lets the purger delete collection runs with the
separate [prune command](lifecycle.md#prune-collection-run-history); purge deletes none.
Published earlier migrations are unchanged. Checkpoint and lifecycle-policy format
versions are listed with the schema pair; their admitted tables and
event vocabulary still depend on the exact migration pair. Earlier binaries
cannot validate that event and must not operate a dataset after adoption.

Provision a dedicated non-owner login with membership only in the `ow_purger`
application group. Supply its credential outside source control as `OW_PURGE_DSN`.
The migrations grant the group's exact maintenance privileges. The command checks
effective privileges, reachable roles, ownership, delegation, schema history and
full row visibility. Writer, reader, collector, ordinary lifecycle and superuser
identities are refused. No existing worker or MCP reader receives purge authority.
The role can directly delete rows if its credential is used outside this program;
this is an operator boundary, not row-level capability confinement.

Quiesce affected workers before planning. Purge reads only the rows of the retired item
and what refers to them. These limits apply to the rows that one purge deletes: 10,000
rows, 16 MiB of serialized metadata and 4 MiB of plan. An item with very many versions can
pass them. With one chunk and no enrichment a version is about seven rows.

Plan and apply read every briefing to find those that name the target and refuse a
briefing they cannot interpret. They validate the entire lifecycle policy and return
`PURGE_LIMIT_EXCEEDED` if it already exceeds 100,000 rows or 32 MiB of PostgreSQL
JSON row text. Collection runs, other documents and their jobs do not count
towards these limits.

Core 17 also checks the [encoded policy](lifecycle.md#policy-capacity),
including the envelope, escapes and new purge event. A plan reserves no
capacity. If the event would cross a limit, `purge apply` returns
`LIFECYCLE_LIMIT_EXCEEDED`. The transaction rolls back the deletions,
invalidation, revision change and event together. Check
[`checkpoint --measure`](recovery.md#ceilings) with the recovery operator
before maintenance. Stop conflicting deletion work if a preservation request
cannot be confirmed. [Read a receipt](#read-a-purge-receipt) to reconcile
an uncertain acknowledgement.

Plan and apply hold the exclusive lifecycle lock. A hold waits at most 5 s for it and then
returns `LIFECYCLE_BUSY`, so place it again. With 50,000 documents and 2,000 briefings of
50 documents, plan and apply took 3 to 4 s each on a 4-core VM
([ADR-0077](adr/0077-closure-purge-and-run-history-pruning.md#verification-and-limits)).

Remote accounting attempts are not part of a deletion. Purge never deletes or updates
them. Their retention does not imply erasure of accounting or provider records.

## Plan and apply

First place and verify the permanent logical-retirement decision using the
existing lifecycle command. To preserve a record that is already retired, place a
[hold](lifecycle.md) on it: plan and apply then return `DOCUMENT_HELD`, also for a plan
made before the hold. After a release, make a new plan. A hold and an apply take the same
exclusive lock, so one finishes first. A hold that loses to the apply is refused.
Expiry alone never authorizes purge. Select any
retained document version of that logical item; the plan covers every version
with the same source and external key.

```sh
osint-workbench purge plan --document-id "$DOCUMENT_ID" \
  --operation-id "$OPERATION_ID" --actor "$ACTOR" --rationale "$RATIONALE" \
  --file "$PRIVATE_PLAN"
```

The plan is a private, no-overwrite, mode-0600 artifact. Its canonical digest binds
actor, rationale, operation, dataset, policy revision, exact migration/profile
history, each affected primary key and row digest, the shared snapshots and the
invalidated generations.
Review the plan with private tooling. In particular, inspect whole briefings that
will be deleted, retained shared snapshots, generation invalidations and retained
collection references. A digest proves agreement with reviewed bytes/structure;
it does not supply authorization, independent custody or semantic completeness.

```sh
osint-workbench purge apply --file "$PRIVATE_PLAN" --sha256 "$REVIEWED_DIGEST"
```

Apply recomputes the plan under exclusive cooperative lifecycle admission. A new or
changed row of the target, a new briefing that names it, a newly shared snapshot or any
lifecycle decision returns `PURGE_STALE_PLAN`: make a new plan. Ingestion of other items,
their jobs, other briefings and collection runs leave the plan valid. The count of retained
collection references in the plan is the count at plan time. After migration,
make a new plan for an unapplied request. An unexecuted format 1 plan returns
`PURGE_PLAN_FORMAT_UNSUPPORTED`. Retain the old plan and digest to look up
or replay a recorded purge. Apply also
refuses active preservation holds, held collateral products,
unknown/malformed briefing contracts, inconsistent cross-item references,
unsupported schema dependencies or broadened operator authority.

An active hold on the target, or on another item that shares an affected briefing,
vetoes the operation.

All deletions, generation invalidation, policy revision increment and the `purge`
event commit in one database transaction. A failed delete rolls back the event
and all preceding deletes. If the commit acknowledgement is lost, read the
receipt first. Retrying `purge apply` can still execute the deletion if the
event is absent and the plan remains valid. A matching event returns its
stored result with `replayed: true` only after all apply checks pass, including
the current policy limits and absence of reintroduced purged content.

## Read a purge receipt

Use the original private plan and its independently retained digest with the
same dedicated purge login. Keep the output private.

```sh
osint-workbench purge receipt --file "$PRIVATE_PLAN" --sha256 "$REVIEWED_DIGEST"
```

The command accepts both plan formats. It takes the shared lifecycle lock and
checks the current authority, schema, visibility and supported dependencies in
a read-only transaction. It looks up one operation ID from the plan, checks
the event against the request, dataset, revision and deletion counts, and
returns `status: recorded` with the stored decision in `receipt`. The usual
4 MiB plan limit applies. The receipt is limited to 4 KiB in stored and JSON
text form. The command can still read the event when the lifecycle policy
exceeds the replay limit.

| Result | Operator action |
| --- | --- |
| `recorded` | Preserve the decision. It describes the historical transaction. Current policy validity, absence of reintroduced content and erasure of other copies require separate evidence. |
| `PURGE_RECEIPT_NOT_FOUND` | The snapshot contained no event for this operation. Check the target dataset and its recovery history. The outcome remains unconfirmed. |
| `PURGE_OPERATION_CONFLICT` or `INVALID_PURGE_RECEIPT` | Stop and reconcile the plan, digest and durable event with trusted maintenance authority. |
| Digest, admission or backend error | Keep the outcome unconfirmed. Check the reviewed inputs and target before retrying the read. |

Never infer rollback from a failed lookup or completion from missing rows.
Retain the latest lifecycle policy and its digest independently. A receipt
cannot replace that policy during restore.

## Deletion closure and retained data

The command removes target heads/documents/chunks, associated enrichments,
assertions/reviews, linked jobs with their events and acknowledgements, and whole immutable briefings that select
or cite the target. Shared briefings containing any actively held neighbour veto
the operation; they are never silently rewritten. Shared snapshots survive when
any other document still references them. Sources, collection runs/state, lifecycle
items, holds, tombstones and lifecycle decision events remain.

Core 14 includes every domain acceptance and observation for the selected
logical key, even when several occurrences share one document. Each table
has a separate deletion count. Pre-14 receipts retain their original counts.
Regenerate any outstanding plan after migration.

Remote-attempt ledger rows (core v9, settlements from v10) are retained: they hold route, policy and
packet digests with accounting, not document identifiers or content, and their
exposure must survive purge. The purger may only read them for its exact
authority checks. Purge admits only the inventoried non-internal triggers on ledger,
job, review, observation and domain acceptance writes. None fires on DELETE. Unexpected
names, rules, extra triggers and widened events remain refused.

For optional retrieval, only target vectors, exclusions and members are deleted.
Purge events recorded under profile 4 carry a `retrieval_exclusions` count;
earlier events without that key remain valid. Affected
generations are marked failed with `RETIRED_RECORD_PURGED`; their active alias is
removed. Other members/vectors and generation/corpus identities remain. Hybrid
retrieval therefore needs an explicitly rebuilt and activated compatible generation.
This availability consequence appears in the plan. A late builder cannot promote
an invalidated generation back to ready. Lexical reads of surviving documents
remain available.

Purge removes linked job-event history as part of the content closure; the
permanent lifecycle retirement and purge decisions remain as the audit record.
Arbitrary references buried in free-form text, unknown job payloads/results,
external files, process memory and future application profiles are not a proven
semantic deletion closure. Such profiles need explicit reference contracts before
claiming complete erasure. The command neither searches all text for identifiers
nor claims that opaque hashes establish anonymization.

CAS files are untouched. Shared feed bytes can remain referenced by a surviving
snapshot, collection receipt or validator state, and may still contain the retired
material. Existing separately planned orphan GC can later remove only objects
that have become unreferenced and satisfy its age/identity rules. SQL deletion
also leaves PostgreSQL dead tuples, WAL, replicas and storage recovery questions
outside this command. Retained policy identifiers and rationale remain private data.

## Recovery and reversibility

Latest trusted lifecycle policy containing a purge decision causes restore to
reject any checkpoint with matching source/external-key documents, before object
root creation or metadata acceptance. It does not silently strip a historical
checkpoint or attest destruction of that checkpoint. A post-purge checkpoint can
restore the reduced SQL state; retained raw feeds can still contain the material.

Exact known core-v4 through core-v15 checkpoints may be adopted only under the
[published core/profile pairs and normalization rules](recovery.md#verification-boundary)
and when current policy permits their contents. Unknown or mixed histories fail closed.
A joint rollback of checkpoint, policy, digest and trusted minimum revision remains
undetectable offline; independent policy custody remains an operator obligation.

There is no ordinary undelete after a confirmed purge. Reverting application code
or selecting an old checkpoint is not a rollback procedure for the deletion
policy. Stop the operation on failed admission, preserve the plan/receipt, and
resolve the failure before replanning. Full copy expiry, raw-feed disentanglement,
secure media erasure and complete E48 acceptance remain outstanding.
