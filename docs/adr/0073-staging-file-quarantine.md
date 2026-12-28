# ADR-0073: Clear abandoned staging files under exclusive store admission

Status: ACCEPTED for the local evidence store. Date: 2026-12-25.

## Context and alternatives

A writer creates a `.staging-` file in a shard directory, links it to the object name
and unlinks it. A process that is killed in between leaves the file. In a test with
PostgreSQL 18 and a writer killed with SIGKILL, both before and after the link, the next
new object failed with `EVIDENCE_BUDGET_UNAVAILABLE` and `gc plan` failed. Only a manual
procedure removed the file, and it relied on the operator stopping every writer.

A writer creates and removes its staging file while it holds the allocation lock, and
it takes that lock only while it holds shared admission on the store root
([ADR-0033](0033-durable-store-admission.md)). The kernel releases both locks when the
process ends. A process that holds exclusive admission therefore knows that no
cooperative writer owns any staging file.

| Alternative | Outcome |
| --- | --- |
| No change, keep the manual procedure | Rejected. All new evidence stops until a person edits private evidence by hand, and a missed running writer loses its file |
| The next writer removes leftovers | Rejected. A writer holds only shared admission. It would add a delete path to every producer, without a record |
| Staging files no longer block writers and count towards the budget | Rejected. Leftovers would accumulate without a signal, and garbage collection would need the same exception and would still refuse a two-link object |
| Reviewed plan, digest and apply, as in garbage collection | Rejected. A plan protects a decision that depends on a database snapshot. Here the lock proves abandonment at the moment of the change, and no bytes are deleted |
| Delete the files | Rejected. A one-link file can hold the only copy of bytes that a row references: a second writer accepts an object without syncing its directory (EVD-3), and a power loss can then keep the staging name and lose the object name |
| One command that quarantines under exclusive admission, with a journal | Selected |

## Decision

1. `staging quarantine` holds exclusive store admission for the whole run. It fails with
   `EVIDENCE_STORE_BUSY` while a writer is alive. It needs no database, so it also works
   while the services and PostgreSQL are stopped.
2. It runs only as the owner of the store root. It never changes an owner or a mode.
3. It handles regular files named `.staging-` plus 32 hex digits in a shard directory,
   owned by that account, readable by it, with no mode bit outside 0640, on the device of
   the root and at most 20 MiB.
4. With one link, it copies the bytes into the journal, syncs the copy and then unlinks
   the staging name. With two links, the other name must be exactly one object in the
   same shard whose bytes match its name. It syncs that directory entry and unlinks only
   the staging name.
5. Every other entry stays and is counted under a fixed code, also a lock file that
   the allocation step would refuse. The exit status is then 1.
6. The journal is a new directory outside the store with permissions 0700; a setgid bit
   from the parent is accepted. Its parent is a real directory. The intent is durable
   before the first change, and the completion after the last. A second run with the same
   journal continues from the intent. The intent can name only staging files.
7. One run handles at most 1,000 staging files and reports how many remain.

## Consequences and rollback

A killed writer no longer needs a manual change to evidence. The journal holds private
bytes until the operator removes it. The runbook keeps it until a checkpoint succeeds,
because that reads every referenced object. No supported command puts quarantined bytes
back as an object; that gap belongs to EVD-3. The command does not restart itself: the store stays
blocked until an operator or a later automation runs it. A writer that does not take
store admission, for example a binary older than ADR-0033, can lose its staging file, so
stop such processes first. The proof depends on `flock` on a local Linux filesystem.

The command adds no schema, role, grant or MCP tool. To roll back, install the earlier
version and use its manual procedure. Quarantined files stay where they are.

## Verification

`tests/test_staging_quarantine.py` kills a real writer with SIGKILL before and after the
link, checks that the command refuses while that writer is alive, and that ingestion and
a garbage collection plan work afterwards. The command itself is killed before and after
directory creation, intent, copy, unlink and completion, and started again. Further cases
cover the refused entry types and lock files, scan order, changed stores, files and
journals, a failed journal write, a setgid journal parent, a group-readable store, the
run bound and the command line.

The kills do not simulate a power loss, so the order of the syncs rests on review. The
foreign staging owner needs root; without it, the test uses a refused mode instead. The
other owner cases change the caller's user ID in the test. Network
filesystems are not covered. [STATUS](../../STATUS.md) names the hosted runs
and the commit that they cover.

## Successor note — 2026-12-28

The EVD-3 fix makes reuse verify the existing object's bytes and synchronize both
its shard and the store root before accepting it. [STATUS](../../STATUS.md) names
the synchronization-order and injected-failure tests. These tests do not simulate
power loss, and the fix does not repair historical missing objects. EVD-3 is closed.
The earlier references above retain the context of this decision. Keep a staging
journal until a checkpoint succeeds and preserve any missing-object case for
[operator reconciliation](../garbage-collection.md#keep-the-journal-until-a-checkpoint-succeeds).
