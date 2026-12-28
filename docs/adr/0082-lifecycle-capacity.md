# ADR-0082: Reserve policy capacity in the writing transaction

Status: PROPOSED for the reference PostgreSQL profile. Date: 2026-12-28.

## Decision and scope

REC-4 extends [ADR-0021](0021-logical-lifecycle-and-restore-policy.md),
[ADR-0032](0032-transactional-retired-record-purge.md) and
[ADR-0078](0078-streamed-checkpoints.md). Each logical item consumes a policy
row even at revision zero. An audit event can make a policy too large to export
after the requested action has already committed. Two transactions can each
observe the same last slot. The collector cannot read the protected decisions.

Keep the current export and checkpoint formats. Core 17 enforces the limits
in [one additive migration](../../src/osint_workbench/migrations/017_lifecycle_capacity.sql).
Accept equality. Refuse an excess in the same transaction, including during
recovery. The constraints cover policy capacity only. The checkpoint has
other [ceilings](../recovery.md#ceilings).

| Option | Effect on recovery, concurrency and authority |
| --- | --- |
| Leave admission to measurement and export | A measurement can be stale by the next write. A prior export can omit a committed hold or deletion. |
| Raise the limits | Moves the failure to a larger history and increases memory required at restore. |
| Scan the entire policy on each insertion | Needs serialization and access to history unavailable to writers and collectors. Work grows with the history. |
| Maintain a protected counter in PostgreSQL | Adds a shared row lock and requires matching the encoder. Reuses the database transaction and preserves restricted logins. |

## Authority and accounting

~~~text
writer or collector  -> new logical item          -> after-insert trigger
lifecycle operator   -> policy changes and events -> insert or update trigger
purge operator       -> revision and event        -> update and insert triggers
restore operator     -> reconciled policy         -> the same triggers
                                                     |
                                                     v
                                    migration owner only, ow_capacity.policy
~~~

The migration owner also owns the policy tables. Only the trigger needs
`SECURITY DEFINER`. It uses a fixed search path, UTC, the inserted transition
table or the old and new row, and static references to the private schema.
It has no dynamic SQL or callable public interface. Reject extra default
grants. A separate schema keeps even a restore grant on all tables in `ow`
away from the counter. No new application grants, service, network path,
MCP operation or external data processor are required.

One row holds the total rows and encoded bytes and which arrays are nonempty.
Insertion counts only rows that actually landed, including in a batch with
conflicts. The first entry in each array costs no separator. An update charges
the difference, including changes to the decimal length of the revision.
PostgreSQL JSONB and the policy encoder use the same separators for the
supported string, integer, boolean and null values. Key order cannot affect
length. Include the control row and digest envelope, count escaped characters
and charge supplementary characters as two Unicode escapes. Any extension
of the value types, encoding or tables needs a new review.

The atomic update serializes competing increments until commit or rollback.
It can increase contention. A conflict or timeout cannot prove that a
preservation request took effect. Existing recovery and lifecycle locks still
govern snapshots and decisions. Privileged DDL, direct repairs and disabling
triggers are outside the application contract. Exclude them operationally.
A failed ingestion can leave an unreferenced evidence object.

## Acceptance and recovery

Compare incremental usage with both an independent SQL recount and the
exported file. Race the last slot with commit and rollback, repeat a key, fail
a page and a purge, and retain every dependent row on refusal. Verify blocked
holds, release, revision growth, Unicode escaping, exact format 3 adoption and
restored UTC timestamps. See [capacity tests](../../tests/test_lifecycle_capacity.py)
and [checkpoint tests](../../tests/test_checkpoint_stream.py).

Stop writers before upgrade. A failed initialization rolls the migration back
and preserves the earlier history. Restore computes capacity from the rows it
loads. Never trust a counter supplied in a checkpoint. To roll back, preserve
the new state and reconcile intervening decisions before using the previous
application with its matching database and evidence. See [operator
actions](../lifecycle.md#policy-capacity) and [upgrade](../deployment.md#stop-upgrade-and-rollback).
