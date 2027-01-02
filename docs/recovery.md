# Private checkpoint and isolated recovery

Format 3 is a bounded logical checkpoint of the workbench's `ow` application tables
and their referenced immutable evidence. It is **private data**, not a public
export. It contains source identifiers, document contents, job payloads, reviewer
identities/rationales, accounting/settlement metadata and stored products. Do not
commit, publish or send it to an AI provider. `.owcp` files are ignored by Git as
an additional backstop.

The file is not encrypted or signed. Store it on operator-managed encrypted storage
with restricted access, and keep its returned SHA-256 receipt separately in a
trusted location. Replacing both the file and the trusted digest defeats the
integrity check. No claim of anonymity, secure erasure or disaster recovery for
the whole host is made.

The receipt's `sha256` is the digest of the whole file, the value that `sha256sum`
prints. This differs from format 2 and from policy and plan files, whose receipts
identify the JSON payload without its envelope.

## File format

A format 3 file is a sequence of lines, each one a JSON array:

1. a header with the capture time, the migration history, the database identity and
   the table names;
2. for each table a marker, then one line for each row, as PostgreSQL renders it;
3. for each referenced object, in digest order, a line with its digest and length,
   then its bytes and a line break;
4. a trailer with the number of rows of each table, of objects and of object bytes.

Restore accepts exactly this order and these counts, and nothing after the trailer.
It still reads format 2, one JSON document, which earlier releases wrote. The release
before format 3 refuses such a file with `INVALID_CONFIGURATION_OR_INPUT` and writes
nothing. See [ADR-0078](adr/0078-streamed-checkpoints.md).

Restore accepts format 3 at the exact migration history, the existing core-only
16-to-17 transition, or the explicitly named
core16/profile5 and core17/profile5 transitions below. The separate published-pair
adoption rules [below](#verification-boundary) for older schemas apply to format 2;
an arbitrary history prefix is never accepted.

## Capture contract

`checkpoint` uses one PostgreSQL repeatable-read, read-only transaction. Migration
history must match packaged migrations and every application table must be
classified. Row-level security on any application table is unsupported and causes
checkpoint or restore to fail before publishing a file or accepting target data,
even when the maintenance owner could bypass that filtering. Records committed
after the MVCC snapshot are excluded; this is not zero-data-loss backup or WAL/PITR.
A timestamp identifies capture transaction start, not completion or the last
accepted source event. See PostgreSQL's
[transaction isolation contract](https://www.postgresql.org/docs/18/transaction-iso.html).

All raw/text evidence referenced by snapshots, collection runs and private cached-body
pointers is read through the integrity-checking store. Unreferenced files are excluded.
A damaged or missing object fails the capture. Capture also checks the provenance of
documents, chunks, quotes, vectors, briefings and domain observations, the lifecycle
policy, and that no purged document is present. The output is a new 0600 file, promoted
without overwrite after fsync. The checks of documents and spans read a body once for
its digest, once for its chunks, once for its quotes and once for each retrieval
generation that holds it, never once for each span. A failed capture removes its
temporary file. A killed capture leaves a private `.checkpoint-` file beside the target;
inspect it and remove it.

## Other work during a capture

A capture takes the shared lifecycle lock only while it establishes its snapshot.
On the measured host that took under 0.1 s, and each of its lock waits ends after 5 s.
It keeps shared evidence store admission and one database transaction until the last
object is read.

| Other command | During a capture |
| --- | --- |
| Ingestion, collection, workers, search and MCP reads | Proceed |
| `lifecycle` retention, hold, release and retire, `purge`, `runs apply` | Proceed. The checkpoint does not include a change made after its snapshot |
| `migrate`, `migrate-retrieval` with a pending migration | Fails at once with `RECOVERY_CAPTURE_RUNNING`. Run it again after the capture |
| `gc plan`, `gc apply` | Fails at once with `EVIDENCE_STORE_BUSY` |
| `staging quarantine` | Fails after 5 s with `EVIDENCE_STORE_BUSY` |

A purge that commits during a capture leaves the purged content in that checkpoint.
A restore under a newer policy refuses it. Take a new checkpoint after a purge.

The open snapshot keeps `VACUUM` from removing rows that were deleted or updated
after it began. Run long captures when such growth is acceptable.

## Ceilings

| Ceiling | Value | Reason |
| --- | --- | --- |
| Rows of all tables | 5,000,000 | A restore is one database transaction |
| File size | 16 GiB | Bounds the disk space and the two passes of a restore |
| One row | 16 MiB | A row is held in memory |
| Referenced objects | 100,000 | The limit of the evidence store |
| Lifecycle policy rows and bytes | 100,000 and 32 MiB | The policy is held in memory and `export-policy` has the same limits |

A capture that passes a ceiling, and a restore of a file that passes one, fail with
`RECOVERY_LIMIT_EXCEEDED`. A file longer than 16 GiB is refused as
`INVALID_RECOVERY_BUNDLE`. The policy is also checked by its own codes. A full disk
is `RECOVERY_NO_SPACE`.

The union of the checkpoint's logical items and the current policy must
also fit. The control revision can be identical even when the keys differ.
PostgreSQL renders timestamps in UTC, so the resulting policy can differ
in size from the input file. A combined policy over a limit returns
`LIFECYCLE_LIMIT_EXCEEDED` and leaves the target empty and the evidence
directory absent. Follow [policy capacity](lifecycle.md#policy-capacity).
Passing the policy checks leaves the other ceilings in force.

One statement of a capture or restore may run for 600 s. A longer one fails with
`RECOVERY_TIMEOUT`, also on a restore host that is slower than the capture host. A
statement that an operator cancels gets the same code, and a lock timeout gives
`BACKEND_UNAVAILABLE`. The checks of all document digests and the sort of the object
references are single statements, so their time grows with the dataset.

[Local boundary checks](testing/policy-ceilings-2026-12-28.md) exercised the
100,000 policy rows and 32 MiB of policy data separately. The other ceilings
remain unmeasured at their limits. [ADR-0078](adr/0078-streamed-checkpoints.md)
records earlier measurements with more documents and chunks.

The checkpoint receipt reports the exact use of each ceiling in `usage`, and
`object_bytes`. To read them without writing a file, run a measurement with the
same login and store:

```sh
osint-workbench checkpoint --measure
```

It reads and checks everything that a capture reads, holds the same locks for as
long, and reports `within_limits`. It counts past a ceiling where a capture stops.

A restore writes a new store, so the objects must also fit the evidence budget of the
restoring process. Set `OW_EVIDENCE_MAX_BYTES` to at least `object_bytes`; the
default is 1 GiB. A smaller budget fails with `EVIDENCE_BUDGET_EXHAUSTED` before the
store directory is created.

Core storage, all document versions/heads, collection receipts, jobs/events,
chunks, enrichments, assertions/reviews, briefings and remote-attempt ledger rows
(including settlements) are included. When installed, the exact retrieval
profile's spaces, generations, members, exclusions, vectors and active alias are
included. PostgreSQL rebuilds the generated full-text vectors, partial ones included.
Prompt/response
and settlement-evidence digests are retained metadata; they do not cause the
referenced external files or provider records to be fetched or bundled.

Credentials, database roles/grants, source URL catalogs, external routing policy,
inference ownership receipts, model/tokenizer binaries and host/deployment
configuration, provider invoices and private settlement-evidence files are outside
the bundle. Protect and recover them separately. A
checkpoint is insufficient to reconstruct the whole installation.

The checkpoint includes its dataset UUID, retention, holds, tombstones and audit
events. Captured lifecycle state is not sufficient authority to restore: a separately
retained current policy and trusted receipt are mandatory. See
[lifecycle controls](lifecycle.md) for semantics, custody and legacy compatibility.

## Operator procedure

Run only on the installation you intend to back up. Set `OW_RECOVERY_DSN` privately
to an operator identity able to read every application table; the normal reader
intentionally lacks that authority. Set `OW_EVIDENCE_ROOT` to its evidence store.
The output's parent directory must already exist on private storage.

```sh
osint-workbench checkpoint --file /private-storage/checkpoint.owcp
```

Retain the returned digest independently. `sha256sum /private-storage/checkpoint.owcp`
prints the same value. Test recovery before relying on the file. Writes accepted after capture are outside its recovery point; account for
them explicitly through an operator-selected replay or later checkpoint.

Provision a **fresh isolated database**, with no collectors, workers or clients
connected. Use the matching application/lock version, PostgreSQL major version
and, where present, pgvector extension version. Provision separate login roles and
run the existing core migrations; also run `migrate-retrieval` when the source
profile included retrieval. Restore does not execute DDL/SQL supplied by a bundle
and never imports credentials or database grants.

Set `OW_RECOVERY_DSN` to a dedicated restore login on the isolated target.
If the checkpoint contains rows for `ow.assertion_reviews`, `ow.domain_observations`
or `ow.domain_acceptances`, the effective PostgreSQL role must own each of
those tables that has rows to restore, or be a superuser. The insert triggers
check the exact table owner to preserve the original principals and timestamps.
Table grants or schema ownership alone cannot substitute for table ownership.
Checkpoints without these rows still work with the grants used by the
[Compose profile](compose-core.md#acceptance-and-recovery-evidence).

On `RECOVERY_OWNER_REQUIRED`, restore has written no rows and created no
evidence directory. Check the target and use the migration identity that owns
the affected tables. Keep runtime grants unchanged.

Set `OW_EVIDENCE_ROOT` to an **absent** directory whose private parent already exists.
The target application tables must be empty apart from the migration's fresh
revision-zero control row. Set `CHECKPOINT_SHA256`, `POLICY_SHA256` and
`MINIMUM_POLICY_REVISION` from independently retained trusted receipts. Current
policy must belong to the checkpoint's dataset and cover at least its captured
revision and the independently retained minimum. Export it after lifecycle changes
using the operator-only `lifecycle export-policy` command.

```sh
osint-workbench restore --file /private-storage/checkpoint.owcp --sha256 "$CHECKPOINT_SHA256" --policy-file /private-storage/current.owpolicy --policy-sha256 "$POLICY_SHA256" --minimum-policy-revision "$MINIMUM_POLICY_REVISION"
```

Restore reads the file twice through one open descriptor, and each read checks the
whole file against the digest. The first read checks the digest, the structure, the
object digests, the current policy and purged content, before the database or the
object root is touched. Restore then checks authority and compatibility, locks the
target tables, checks that the target is empty and inserts the rows with fixed table
names and bound values in one transaction. It checks provenance and that the
referenced and the stored object sets are equal before it creates the object root.
It writes each object durably, and commits only after the second read has matched
the digest. A file that changes between or during the reads fails with
`RECOVERY_DIGEST_MISMATCH`. No bundle path, SQL statement, model download or network
request is executed.

Preserved review/event identities remain ordered and their sequences advance.
Current retention, holds and monotonic tombstones override captured policy before
the metadata transaction commits. Reader views cannot serve retired/expired
records, their assertions/products or their vector candidates after restore. Their
private physical bytes remain retained; this is not erasure.
Any validation/constraint failure rolls back database records. A reference or span
that a database constraint refuses is `RECOVERY_PROVENANCE_MISMATCH`. A failed or
killed attempt may leave a private object directory; do not reuse it or delete it
automatically. Inspect and move it aside before a fresh attempt. If acknowledgement
is lost after commit, inspect the target's IDs/counts and read behaviour; retrying
against a populated target is deliberately refused.

All source rows become disabled. Ready/running jobs become failed with
`RECOVERY_RECONCILIATION_REQUIRED` and an appended event; historical fences cannot
accept completions. Running collection receipts become interrupted and incomplete
vector builds become failed. Completed records and compatible active retrieval
generations are preserved. Remote attempts retain their recorded statuses,
reservations, costs and settlements; restore neither releases uncertain exposure
nor automatically retries an operation. These changes are intentional recovery
dispositions, not byte-for-byte resurrection of a running process.

Before connecting consumers, check representative old/current document IDs,
evidence hashes, review states, cited products and search through the actual reader
and MCP client. Inspect stale products and degraded retrieval explicitly. Restore
the correct private model configuration and verify its identities before hybrid
reads. Keep cloud routing disabled until provider/accounting state has been
reconciled separately. The restored ledger reflects the checkpoint, not attempts,
charges or settlements recorded after it; a matching hash cannot recover those
external facts. Reconcile ownership of any computation still running on an old
host; a restored job cannot prove that computation has stopped. Reconcile external
effects and additional deployment-specific policy before enabling sources or
submitting explicit new operations. Keep external supervisors stopped: an explicit
`collect` with an enabled private configuration updates the source row and can
re-enable collection. Disabled restored rows are not a fleet-wide interlock.
There is no overall deployment readiness gate, all-copy erasure, cross-host
reconciliation or general operator command to resume quarantined work. The
separate [transactional SQL purge](retired-record-purge.md) is implemented within
its retired-record dependency closure; it is not a deployment readiness gate.

## Verification boundary

`tests/test_recovery.py` exercises fresh disposable PostgreSQL databases, a real
MCP stdio client, reviewed products and withdrawal after recovery, preserved
identity sequences, concurrent acceptance exclusion, native ONNX/pgvector hybrid
reads, core-only CLI round trips, corrupted objects/metadata, foreign-key rollback,
unknown tables, resource limits, symlink/no-overwrite and non-regular-file rejection.
`tests/test_checkpoint_stream.py` restores a dataset above every format 2 ceiling and
compares each row and object, refuses truncated, reordered, edited and extended
files and a file that changes during a restore, runs holds, ingestion, migration and
collection during a capture, and lowers each remaining ceiling.
The [CI receipt](testing/streamed-checkpoints-acceptance-2026-12-25.json) applies only to
its named revision. There are no operational data, cross-major restore, encrypted-backup service,
PITR, host-loss exercise or complete lifecycle acceptance claims. Format-1
checkpoints require their previous isolated tool/schema pair; they are rejected
here, not silently assigned a new policy lineage. Full consumer export and outbound
publishing remain pending.

Core v5 includes private collection schedules and validator state. Restore clears
validators, cache pointers and failure/due state before acceptance and leaves
sources disabled. Exact core-v4/profile-v2 format-2 layouts may adopt an empty
schedule and unknown historical HTTP status into the current layout; unknown
migrations/layouts still fail closed. This does not enable core-v3/format-1 adoption.

Core v6 adds a collector role and a fixed `document.accepted` outbox default,
without changing checkpoint table layouts. Exact published core-v5 format-2
migration/profile hashes can be adopted under the same independent current-policy
checks; exact v4 normalization remains supported. Mixed, modified or incomplete
histories are rejected. Restore does not provision an operational login or enable
sources. Provision and validate the separate collector principal after recovery.

Core17/profile6 restores format 3 from the exact published core16/profile5 and
previous core17/profile5 histories, with every prior digest, database identity and
ordered table/column layout checked. Core-only core16 to core17 remains supported.
Core16/profile6 never shipped and is refused. The target's own migration creates
the version view and its ACL; no view data or bundle SQL is loaded. Restore
reports `adopted_retrieval_v5` for a qualified profile-5 source upgraded to 6.
It rebuilds the private counter while loading the policy. No checkpoint contains
that counter. Keep older binaries with the corresponding older database and
evidence; old tools reject the six-entry retrieval history.

The supported layout is the
[current schema pair and checkpoint format](../STATUS.md#current-contracts).
Core v7 adds purge history and the separately scoped purger; core v8 adds collector item-reuse grants only; core v9 adds the remote
attempt ledger; core v10 adds settlement columns and the accounting role;
core v11 adds private API cursor/profile/page/history state;
core v12 adds authenticated review provenance. Core v13 records job claim and
remote operation ownership. Core v14 adds domain observations and reviewer
acceptances. Core v15 bounds the full-text index and counts refused items per
collection run. Core v16 adds identifiers to the full-text index and indexes for purge and
pruning, and lets the purger prune collection runs. Profile v4 adds explicit retrieval
exclusions and v5 narrows writer UPDATE grants. Exact published legacy pairs
are admitted only when every recorded migration digest and expected column/table
set matches:

| Checkpoint core | Optional retrieval profile | Normalization into core 17/profile 6 |
| --- | --- | --- |
| 4 | 2 | Empty collection schedule, unknown historical HTTP status, empty ledger/exclusions |
| 5–6 | 2 | Empty ledger/exclusions |
| 7 | 3 | Empty ledger/exclusions |
| 8 | 3 or 4 | Empty ledger; empty exclusions only for profile 3 |
| 9 | 4 | Preserve attempts; add unset settlement columns and empty API progress |
| 10 | 4 | Preserve attempts/settlements; add empty API progress |
| 11 | 4 | Preserve API layout; restore clears continuation as usual |
| 12 | 5 | Preserve authenticated review provenance and add missing ownership fields |
| 13 | 5 | Preserve job and remote-operation ownership fields |
| 14 | 5 | Preserve domain observations and acceptances |
| 15 | 5 | Preserve refused-item counts; add empty job acknowledgements |
| 16 | 5 | Preserve acknowledgements and reconstruct policy capacity |
| 17 | 5 | Exact prior history and layout; target creates only the new profile metadata projection |

The last row accepts both format 2 and format 3, without applying an older
data-layout normalization. Earlier format-2 pairs retain their exact published
digest/layout gates. The view is excluded from checkpoint table records; the
header includes `retrieval/6` after upgrade. PostgreSQL major and exact pgvector
version/schema identity checks are unchanged.

A new reader binary must accompany the new view grant. Old reader startup
rejects the extra readable relation even for lexical-only reads; a cached old
process may not immediately revalidate. Quiesce old processes for an authorized
upgrade. A code revert neither removes that grant nor restores the old migration
or checkpoint pair. Never delete ledger rows or edit published SQL to downgrade;
use a reviewed forward fix or restore the matching older database/evidence pair
with reconciliation of subsequent operations.

Collection runs of the histories before core 15 get a refused-item count of 0. Before
core 15 an item that could not be stored failed its run.

Before core 16 a `document.chunked` row was stored as unfinished work. Restore stores
it as `succeeded` and keeps its event history as it was, so that history can end with a
claim or a failure. Other ready and running jobs become failed with
`RECOVERY_RECONCILIATION_REQUIRED`. Follow the
[failed-job procedure](operational-profile.md#failed-jobs) before retrying.
A restored chunk job still needs a visible document and a remaining
attempt. A restored enrichment job with that failure cannot be requeued.
Check for effects since the checkpoint even for a job already failed at
capture. Current checkpoints keep acknowledgements.

Histories before core 14 start with empty domain tables. Restore never
synthesizes observations or decisions from existing documents. Current private
checkpoints include domain receipts and reviewer principals. The chain,
source evidence, membership changes and recorded decisions are checked before
restoring files. Provision reviewer credentials separately.

All admitted core 4–11 reviews gain `authority=legacy_writer` and a null database
principal. Their historical labels/decisions remain intact, but they no longer
qualify assertions for products. A fresh authenticated review is required.
From core 12, checkpoints preserve the original reviewer principal as historical
provenance. Restore does not create or authenticate that principal.

For admitted histories through core 12, `jobs.claimed_by` and
`remote_operations.database_principal` start null. The deployment's
`worker_kinds` assignments are outside the dataset. Provision and verify
[runtime authority](operational-profile.md#runtime-capabilities-and-evidence-allocation)
independently before resuming processing.

Exact core-only checkpoints from versions 11 through 16 in format 2 and
version 16 in format 3 can be adopted into a core-only target. Earlier
core-only pairs remain unsupported. Restore rejects mixed histories and
changes between core-only and retrieval installations.
A checkpoint of the current history, in either format, takes the exact-history path
without legacy normalization.
All restored collection schedules clear API continuation, profile hash, page count
and cursor history as well as HTTP validators, and sources remain disabled. A
restored cursor never silently resumes an external collection.
Restore does not provision the accounting login. It checks current independently
retained lifecycle policy before accepting historical content. A pre-purge
checkpoint containing records forbidden by that
policy fails with `RECOVERY_PURGED_CONTENT_PRESENT`; restoring hidden rows and
merely filtering them is not a substitute. Compatible post-purge state and exact
older supported histories follow the explicit adoption rules in the SQL purge
procedure. A rollback of both dataset and policy custody cannot establish that
the policy is current. No restore command authorizes reversal of a purge.
