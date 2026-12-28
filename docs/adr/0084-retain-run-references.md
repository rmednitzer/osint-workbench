# ADR-0084: Keep the first run for each source and raw body

Status: ACCEPTED for the reference maintenance commands. Date: 2026-12-28.

## Decision

For REC-10 the owner accepts the growth left by
[ADR-0077](0077-closure-purge-and-run-history-pruning.md). Keep the earliest
run by `(started_at, run_id)` for each `(source_id, raw_sha256)` with a raw
body. This applies even when a snapshot or another source names the body.
Two sources can retain two rows for one stored object. A source that names
a new body on every run keeps every such row and body.

A run can be the only record linking a source to the bytes it returned.
The same body can contain several items. A later purge can remove the last
snapshot of it. The owner gives preservation of that link priority over
automatically reclaiming space.

| Option | Consequence |
| --- | --- |
| Keep the existing first reference per source and body | Selected. Operators can prune old repeats and runs without a body while preserving all distinct source and body associations. |
| Drop the first reference when another copy is visible | Loses the association for that source. A later purge may make the body eligible for garbage collection. |
| Expire every old run and release bodies named only by runs | Can permanently remove evidence after cleanup. Age alone gives no authority to release it. |
| Keep every run | Preserves repeat timings and counts but increases the checkpoint load even for an unchanged source. |

## Operating limits and recovery

[Pruning](../lifecycle.md#prune-collection-run-history) bounds the work of
one step. It sets no lifetime or maximum size for this history. A changing
source can exhaust the shared evidence budget or prevent a new checkpoint.
Measure [store capacity](../operational-profile.md#capacity-report) and
[checkpoint usage](../recovery.md#ceilings) before adding load. Pause
collection when capacity cannot be established. Cleanup can remove only
eligible unreferenced objects.

This decision changes no command, grant, hold, purge or recovery format.
Reversing the decision requires a new owner review covering shared bodies,
preservation holds, purge, garbage collection and restore. Reverting this
record frees no space. A checkpoint made before pruning can restore pruned
rows subject to current policy. Protect the matching database and evidence
if a new checkpoint cannot be made.

The [retention check](../testing/run-retention-2026-12-28.md) compares a
changing source with a stable one through pruning, cleanup and restore.
