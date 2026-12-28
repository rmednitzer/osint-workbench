# ADR-0081: Read a recorded purge without applying a plan

Status: PROPOSED for the reference maintenance commands. Date: 2026-12-28.

## Context

REC-5 extends the recovery procedure in
[ADR-0032](0032-transactional-retired-record-purge.md) and
[ADR-0077](0077-closure-purge-and-run-history-pruning.md). A purge can commit
and lose its acknowledgement. Its new event can put the lifecycle policy
over the row limit. The next apply then stops before finding that event.
An operator needs to distinguish a durable decision from an uncertain outcome
without risking a new deletion.

## Alternatives

| Option | Consequence |
| --- | --- |
| Keep replay and full policy export as the only commands | Both read the whole policy and count its bytes differently. Apply can also execute a plan that has no recorded event. |
| Look up an operation ID alone | An unrelated plan using the same ID could appear confirmed. |
| Read one event against the reviewed plan and digest | The operator needs both inputs. PostgreSQL can enforce a read-only transaction and the command can verify which decision was recorded. |

## Decision

Use the third option. Keep the existing purge login, authority checks, schema
and dependency checks. Read the bounded private plan and verify the digest
before opening the database. Under shared lifecycle admission take a read-only
repeatable-read snapshot. Select by the event primary key and check the dataset
and revision against the singleton control row. Compare the event, request,
plan digest, logical key, recorded revisions and counts. Require a count for
each table in that plan, even when it is zero. Check both the stored
size and the JSON text size in PostgreSQL before returning the result. A 4 KiB
limit leaves room for the fixed set of counters and bounded identifiers.

The result describes a past transaction. Only plan and apply inspect the
current policy and deletion closure to authorize a deletion. No grant,
migration, new service, MCP operation or change to job requeue is required.

## Failure, verification and rollback

An absent event, mismatched input or unavailable database leaves the outcome
unconfirmed. Keep the reviewed inputs and reconcile the target independently.
The query cannot detect an independently rolled-back database or prove that
the current dataset is free of previously purged content. Keep receipts private.

Exercise loss of the acknowledgement after a real commit, an unapplied
plan, a policy over its limit, a conflicting plan, corrupt results and
unauthorized logins. Verify that only the matching event is returned and no
rows change. See [the operator procedure](../retired-record-purge.md#read-a-purge-receipt).

Rolling back the application removes this command. Existing purge events and
deletions remain. Preserve the plan, digest and independent policy history.
