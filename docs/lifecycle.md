# Retention, preservation holds and logical retirement

This reference increment controls visibility and future processing. It does not
erase database rows, vectors, evidence objects, checkpoints, model memory or copies
already returned to a client. A separate [transactional SQL purge](retired-record-purge.md)
now removes eligible retired records under its own authority and acceptance
contract. Backup expiry and all-copy erasure remain unimplemented.
Reviewed orphan-object cleanup preserves every retained reference;
see [its separate contract](garbage-collection.md). No legal compliance or
global-erasure claim follows from these controls.

## Personal data in collected content

Collected documents can contain personal data. The workbench does not decide
whether or how you may process it. These decisions stay with the operator:

- purpose and lawful basis;
- how data subjects are informed, including about the source;
- retention periods and processing records;
- how objections and erasure requests are handled.

By default an item is `manual` with no expiry. Set `retain_until` where a limit
applies. Logical retirement and SQL purge do not erase evidence files, backups,
exports or copies already returned. Do not assume that an exemption for household,
journalistic or research use applies; each has its own conditions. Relevant texts
include Regulation (EU) 2016/679 (Articles 5, 6, 14 and 30) and EDPB Guidelines
1/2024 (version 2.0) on processing based on Article 6(1)(f). This note is not a
legal assessment.

## State and authority

The lifecycle identity is `(source_id, SHA256(external_id))`, shared by every
document version of that item. Default retention is the `manual` class with no
expiry. Class names are operator-defined labels, not built-in duration schedules;
an absolute timezone-aware `retain_until` controls expiry. No policy is inferred
from the original private setup, a model, or publication date.

Expiry hides all versions from serving and blocks new ingestion/enrichment for
that logical identity. An operator may extend retention again until the item is
permanently retired. Expiry is checked by database views at statement start; no
background sweeper is required to prevent new reads. Already admitted reads may
complete after the expiry boundary.

A preservation hold protects records without extending serving authorization.
Multiple holds can coexist and each has a unique, non-reusable ID. Explicit
retirement is refused while any hold is active. Releasing a hold never makes
expired content visible. All held records and their evidence references remain retained. Orphan cleanup
preserves those references; the separate SQL purge enforces holds before
removing any record or derivative.

`hold` and `release` also work on a retired record that is not purged, and on an
expired one. A hold on a retired record keeps its rows: `purge plan` and `purge apply`
refuse it with `DOCUMENT_HELD`, also for a plan made before the hold. The record stays
retired and invisible. `retention` and `retire` return `DOCUMENT_RETIRED`, and there is no
unretire.

A purge cannot be undone and a later hold cannot reach it. A command for a purged document
returns `DOCUMENT_PURGED` if a lifecycle receipt named that version, and
`DOCUMENT_NOT_FOUND` for another version of the same item, because purge keeps no list of
versions.

After a hold on a retired record, export the policy again and raise the trusted minimum
revision to it. A restore with an older policy does not know the hold. Releases before
[ADR-0075](adr/0075-holds-after-retirement-and-capacity-report.md) reject a history with
such a hold, also after its release: their policy export, checkpoint, restore and purge
then fail. Do not return to one.

Retirement appends a permanent tombstone for the logical identity, cancels its
ready/running document jobs and revokes their fences in the same transaction.
There is no unretire or tombstone-delete command. Replaying or changing the source
under the same identity cannot make it visible again. Copies with a different
source/external identity are separate records and require separate dispositions.
This is not semantic duplicate detection or deletion of every syndicated copy.

Operators use a separate login inheriting `ow_lifecycle`, configured privately as
`OW_LIFECYCLE_DSN`. It has lifecycle and bounded job-control authority, not content
ingestion, model execution or public publishing authority. The ordinary writer
cannot change retention, holds, events or tombstones. No lifecycle tools are added
to MCP. Every change requires an operation ID, actor and rationale; exact retries
return the prior receipt and changed requests with the same ID fail.

Reader content grants now target security-barrier views. Raw document, snapshot,
chunk, assertion, briefing and optional member/vector reads are revoked. The
application also rejects reader identities accidentally granted raw content or
lifecycle access. Active documents, historical document/evidence reads, graph
assertions, cited products and hybrid/reranked candidates use the filtered path.
A product containing a suppressed selected document is withheld as a whole.
Aggregate status reports policy revision, expiry, retirement and hold counts, with
no actor/rationale or private policy keys.

Application database sessions take a shared lifecycle advisory lock in autocommit
**before** starting their data transaction. Lifecycle changes take the exclusive
lock. A waiting repeatable-read/serializable transaction therefore cannot inherit
a pre-retirement snapshot. Ingestion, index acceptance/activation, job completion
and cited-product creation either precede retirement or observe its effects.
Enrichment dispatch also holds shared admission while checking the document and
calling its configured local runtime or explicitly governed cloud route. An
in-flight remote request remains outside SQL rollback. Long collection/model work
may delay retirement; lock acquisition is bounded and reports `LIFECYCLE_BUSY`,
never successful retirement.

This is a cooperative, database-scoped barrier for the current application, not
protection against a superuser, older binaries or arbitrary direct SQL writers.
Stop old processes during upgrade. It does not prove an already dispatched
computation stopped or recall text already disclosed. See PostgreSQL's
[advisory lock](https://www.postgresql.org/docs/18/explicit-locking.html) and
[view security](https://www.postgresql.org/docs/18/sql-createview.html) contracts.
Unrelated runtime work still proceeds concurrently under shared locks; lifecycle
changes serialize the reference dataset. Finer-grained admission remains a scaling
decision requiring equivalent race tests.
Application sessions also set UTC explicitly, so checkpoint and policy history
comparisons do not depend on different login roles' timezone defaults.
Equivalent row timestamp offsets compare as instants; original request/result
encoding remains unchanged for operation-hash verification.

Collection skips retired/expired items with a durable `suppressed_documents` count
and continues accepting other feed entries. Raw feed objects can contain several
items and remain in the private evidence archive. Retirement does not imply that
such shared bytes have been erased.

## Operator commands

Configure credentials outside the checkout. Replace the symbolic IDs and private
paths deliberately; these examples contain no operational configuration.

```sh
osint-workbench lifecycle inspect --document-id DOCUMENT_SHA256
osint-workbench lifecycle retention --document-id DOCUMENT_SHA256 --operation-id retention-1 --actor operator --rationale 'Selected retention policy' --retention-class short-lived --retain-until "$RETAIN_UNTIL"
osint-workbench lifecycle hold --document-id DOCUMENT_SHA256 --operation-id hold-1 --actor operator --rationale 'Preserve for review' --hold-id review-1
osint-workbench lifecycle release --document-id DOCUMENT_SHA256 --operation-id release-1 --actor operator --rationale 'Review completed' --hold-id review-1
osint-workbench lifecycle retire --document-id DOCUMENT_SHA256 --operation-id retire-1 --actor operator --rationale 'Approved logical retirement'
osint-workbench lifecycle export-policy --file /private-storage/current.owpolicy
```

Set `RETAIN_UNTIL` to a future timestamp with a UTC offset, for example in the form
`YYYY-MM-DDTHH:MM:SSZ`.
Retirement is permanent through the supported API; inspect holds and scope first.
To select indefinite retention, supply the class and omit `--retain-until`. A past
deadline hides the item immediately and cancels unfinished document work. A future
deadline hides it when reached; queued work then fails validation before model
dispatch. Cancellation revokes acceptance authority and does not prove physical
termination. Audit receipts preserve the original job fence.

Policy export is an explicit separate operation after changes. Keep its file and
receipt outside the database/evidence rollback set, on operator-managed encrypted
storage; keep the trusted hash, dataset ID and minimum accepted revision
independently. Export failure does not undo already committed lifecycle decisions.
Quiesce other policy writers when capturing the final policy for recovery, and
retain at least the last committed revision independently. An export describes its
snapshot; later decisions require a newer export and receipt.
Inspect the current revision and retry export using a new filename before relying
on recovery. `.owpolicy` files contain private identifiers and audit actors; the
Git ignore rule is a backstop, not a disclosure policy.
The policy receipt hashes the sorted-key JSON payload, excluding the outer
envelope. A raw-file checksum is a separate value. A checkpoint receipt differs: it
is the checksum of the file.

## Policy capacity

Core 17 accepts a change up to and including 100,000 policy rows, revision
100,000 and 32 MiB for the full encoded export. The row count includes logical
items, holds, tombstones and events. A new item uses one row even at revision
zero. A hold or retirement adds two rows. A release keeps the hold row and
adds an event. Purging SQL records adds an event and frees no policy rows.
Escaped text can use more bytes than its UTF-8 input. There is no compaction.

Reserve headroom for preservation requests. With the recovery operator, use
[`checkpoint --measure`](recovery.md#ceilings) to inspect exact usage. It
measures a snapshot and reserves nothing. The revision alone cannot show
remaining capacity. PostgreSQL [charges the changes](adr/0082-lifecycle-capacity.md)
inside the writing transaction. Concurrent inserts may wait for each other.
An existing key or replayed decision does not consume another slot.

| Result | Operator response |
| --- | --- |
| `LIFECYCLE_LIMIT_EXCEEDED` | The policy change or new item did not fit. Stop new ingestion and purges. Preserve the last verified export, checkpoint and evidence, measure current use and escalate the capacity issue. |
| A hold fails or its acknowledgement is uncertain | Immediately quiesce conflicting deletion work and contact the preservation owner. Keep the requested operation ID and verify the actual decision and active holds. Never report protection on a refused request. A smaller purge might still fit. |
| `LIFECYCLE_CAPACITY_UNAVAILABLE` | Stop writes. Have the migration owner verify the installed schema, enabled triggers and private counter against the policy. Keep the database and evidence together. |

An individual feed item commits separately. Earlier accepted items remain.
An API page rolls back together with its cursor. A failed SQL transaction may
leave unreferenced evidence bytes. Use the reviewed [garbage collection
procedure](garbage-collection.md) after reconciliation. Never clear history,
edit the counter or lower the trusted revision to make space.

For an upgrade, stop all clients and follow the [deployment
procedure](deployment.md#stop-upgrade-and-rollback). Core 17 requires a UTF-8
database and the owner of the policy tables. It adds the private `ow_capacity`
schema. Grant no application login access to that schema or execution of the
trigger function. As the migration owner, compare the two results below in
one statement with writers stopped. Values should agree with each other and
the measured export. The recount reads at most 100,001 rows of each table.

```sql
SELECT policy_rows, policy_bytes FROM ow_capacity.policy
UNION ALL
SELECT policy_rows, policy_bytes FROM ow_capacity.measure();
```

An oversized earlier installation requires a separate recovery decision.
The migration refuses it and retains the original history. Preserve a matching
copy of the whole database and evidence if a current policy cannot be
exported. An older export cannot stand in for later decisions.

## Prune collection run history

Every collection run adds one row to `ow.collection_runs`. An operator removes old rows
with the purge credential, `OW_PURGE_DSN`. Nothing removes them by itself.

```sh
osint-workbench runs plan --older-than-days 90
osint-workbench runs apply --cutoff "$CUTOFF" --sha256 "$REVIEWED_DIGEST"
```

`plan` changes nothing. It prints the `cutoff`, the number of `runs` that apply would
delete, `next` and a `sha256`. `apply` takes the printed cutoff and digest, and returns
`runs_deleted` and `next`.

The history is handled in steps. One step reads at most 50,000 runs, by source and start
time, so 1,000,000 runs need about 20 steps. `next` is `null` when the step reached the
end. Otherwise it names the place where the step stopped. Give it to both commands of the
following step, until `next` is `null`:

```sh
osint-workbench runs plan --older-than-days 90 --after "$NEXT"
osint-workbench runs apply --cutoff "$CUTOFF" --sha256 "$REVIEWED_DIGEST" --after "$NEXT"
```

A step can print `runs` 0 with a `next`: everything that it read stays. There is nothing
to apply. Plan again with `--after`. A step without `--after` starts at the beginning, so
repeating it does not reach later runs.

`apply` returns `RUN_PRUNE_STALE_PLAN` if the rows are no longer the same, for example
after another prune, or if `--after` differs from the plan. After a lost reply, plan again
with the same `--after`. A place that is damaged or names no source of this dataset returns
`INVALID_RUN_PRUNE_REQUEST`. Both commands hold the exclusive lifecycle lock, in a
measurement for up to 5.2 s. A preservation hold waits 5 s for it. Repeat a hold that
returns `LIFECYCLE_BUSY`.

A run is deleted if it ended before the cutoff, is not `running`, and either names no raw
object or is not the first run of its source that names that object. The cutoff is at
least one day old. So every raw object that a run named is still named, also after a later
purge removes a snapshot of it. Garbage collection and checkpoints keep the same objects.

The deleted rows held times, error codes and the counts of accepted, suppressed and
refused entries. A checkpoint from before the prune still holds them and restores them.

### Budget for retained runs

The [retention decision](adr/0084-retain-run-references.md) keeps the earliest
run by `(started_at, run_id)` per source and raw digest. For `runs plan` the
age range is 1 to 3,650 days. No cutoff releases a body. If every fetch
returns previously unseen bytes, budget for one retained row per fetch and
one file per new digest across the store. A second source naming the same
body adds a retained row without adding a file.

Before increasing collection frequency or adding a source:

1. Check [capacity](operational-profile.md#capacity-report) with the writers'
   evidence root and byte budget. Allow for raw bodies, extracted text and
   any unreferenced objects already on disk. The store admits 100,000 objects,
   at most 20 MiB each, with a default total budget of 1 GiB. Producer limits
   may be lower. A partial count cannot establish room for the next run.
2. Run [`checkpoint --measure`](recovery.md#ceilings) with the recovery
   credential. Collection runs count toward the 5,000,000 rows across all
   tables. Check the 16 GiB file limit, `within_limits` and the space to
   restore `object_bytes`. Allow for new data between checks.
3. If the projected load will not fit, pause collection and review capacity.
   [Batched cleanup](garbage-collection.md#plan-in-batches) can reclaim old
   orphans only. Keep referenced bytes and a matching database copy. If the
   retained data alone fills a limit, obtain a capacity or retention decision
   before resuming.

## Recovery policy and compatibility

See [current contracts](../STATUS.md#current-contracts) for the schema pair and
checkpoint format. The lifecycle-policy format is 1. Core v5 introduced collection
scheduling; core v6/v7/v8 add collector/purge authority and item-reuse grants;
core v9/v10 add remote accounting and settlement; core v11 adds private API
progress that restore clears before reconciliation. Core v12 separates reviewer
credentials and preserves legacy reviews as inactive history. Core v13 records job
claim and remote-operation ownership; core v14 adds domain observations and
reviewer acceptances; core v15 bounds the full-text index and counts refused items;
core v16 adds identifiers to that index, adds indexes for purge and pruning and lets the
purger prune collection runs. Core v17 adds [policy capacity](#policy-capacity).
Retrieval v3/v4 add scoped purge authority and explicit
exclusions; v5 narrows writer UPDATE grants. Published earlier migration bytes
remain unchanged. Provision the lifecycle login separately and
run `migrate-retrieval` when that optional profile is installed. Core-only migration
does not claim an old optional profile is upgraded. An unsafe reader configuration
fails closed until the profile's grant migration completes.

A checkpoint captures lifecycle state and its dataset UUID. Restore now
requires a separate current policy file, its trusted SHA-256 and an independently
retained minimum revision. It checks dataset identity, revision/history consistency,
preserved holds and monotonic tombstones before inserting anything. The policy's
operation history must reconstruct its retention/hold/tombstone state; missing
records, gaps, duplicate operations and inconsistent states are refused. Newer
policy keys are retained even when their documents were accepted after the older
checkpoint. Current policy is applied transactionally before any restored records
can be served. This does not make the restored dataset complete for later writes.

Offline restore cannot establish that a jointly rolled-back policy file, digest
and minimum-revision receipt are actually current. Independent receipt custody is
an explicit operational dependency, not a freshness guarantee supplied by a hash.

Format-1 checkpoints and schema-v3/profile-v1 pairs are explicitly rejected by the
new restore command. They remain readable with the previous tool revision in a
fresh isolated installation. Keep that binary/source and migration pair until
recovery with the current release is verified. Do not reconnect a legacy restore to
consumers: upgrading it alone invents a new dataset UUID and cannot establish the
current lifecycle policy of an existing dataset. Automated legacy
adoption/reconciliation is not implemented. If recovery with the current release is
unavailable, preserve the legacy pair and resolve dataset/policy lineage explicitly
before serving it.

Exact supported core-v4 through core-v15 format-2 history adoption is validated by
the current recovery command against its listed core/profile pairs. Core-only
histories are adopted only from core v11 through v15. Missing
scheduling or later profile/ledger state adopts empty values, and core-v4
collection receipts adopt unknown HTTP status, where permitted. The dataset UUID
and mandatory current policy reconciliation remain required. See the exact schema/profile and purge
history conditions in [recovery](recovery.md) and [SQL purge](retired-record-purge.md).

See [the recovery procedure](recovery.md) and ADR-0021. Beyond the bounded SQL purge,
backup expiry, restored deletion of bytes, remote copies, future context/cache profiles and
complete E39/E45/E48 acceptance remain outstanding.
