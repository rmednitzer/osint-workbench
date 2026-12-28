# ADR-0083: Review orphan objects in bounded batches

Status: PROPOSED for the reference maintenance commands. Date: 2026-12-28.

## Decision

EVD-2 extends [reviewed cleanup](0022-reviewed-orphan-garbage-collection.md)
and [store admission](0033-durable-store-admission.md). A store can hold
100,000 objects. The original plan stops at 10,000 directory entries or
64 MiB of old unreferenced data. Even a store with one orphan can exceed the
entry limit. A failed write at a policy or evidence limit can leave an orphan.

Keep the original single-plan behaviour by default. Allow an operator to
select one batch explicitly, read its private plan, then request the next
batch with the prior plan and its independently held digest. Each batch
requires its own review, digest and apply journal. No unattended loop,
new role, database state, service or network path is required.

| Alternative | Consequence |
| --- | --- |
| Raise the content and plan bounds | Increases work under exclusive admission and the number of unlinks covered by one decision. |
| Resume from a directory offset | Directory iteration order can change when a preceding batch removes entries. |
| Apply a prefix then start at the beginning | Cannot review all batches before the first unlink. |
| Use a checked previous plan and digest order | Repeats bounded metadata work. Supports review before any deletion and separate retries after an interrupted apply. |

## Boundaries

Hold exclusive database and store admission for each plan. Recheck full
references and the store identity. Inspect metadata for at most 100,000
objects under at most 256 valid shards. Reject unexpected entries even beyond
the chosen batch. Keep only the lowest 10,001 eligible identities after the
previous key. This bounds candidate memory independently of the size of the
store. Charge each selected object and its distinct shard against 10,000
entries. Stop at the first object that would exceed either that budget or
64 MiB. Verify the contents of selected candidates only. One legal object
always fits in an empty batch.

The format 2 plan records the first scan time, preceding digest and whether
more candidates were seen. A continuation uses the original age cutoff and
a strictly greater digest than the previous last object. The last digest is
held in the private file. The command reports counts and a continuation flag.
A changed reference set, policy revision, dataset or store requires fresh
review. A batch series is a sequence of live scans. Files can change between
calls. Repeat from the beginning to check what remains.

## Verification and recovery

[Native tests](../../tests/test_gc_batches.py) use a real store above 10,000
entries, exercise both budgets, change a hold, reject an unsafe file beyond a
batch, and retry independently journaled plans. Check the [operator
procedure](../garbage-collection.md#plan-in-batches) before use. If interrupted,
reconcile each existing journal before starting another series. Keep the
matching application available to finish format 2 journals before downgrade.
A rollback cannot restore removed bytes. Recover missing required evidence from
a trusted matching backup and verify it against the retained references.
