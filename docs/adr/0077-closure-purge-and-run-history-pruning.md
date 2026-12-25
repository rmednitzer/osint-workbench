# ADR-0077: Purge reads only its target, and run history can be pruned

Status: ACCEPTED for the reference maintenance commands. Date: 2026-12-25.

## Context

`purge plan` and `purge apply` read the whole dataset and stopped at 10,000 rows or 16 MiB.
1,500 small documents passed the limit, and so did 10 documents with 10,000 collection
runs. Every collection run adds one `ow.collection_runs` row that nothing removed: 96 rows
a day for one source at the default interval. Past the limit no supported command could
delete records. One digest over the whole dataset also made every plan stale after any
collection run.

| Alternative | Outcome |
| --- | --- |
| No change | Rejected. Purge stops after about 104 days of one source |
| Raise the ceilings | Rejected. Run history grows without limit |
| Select the rows of the target by query, and read every briefing | Selected |
| Find briefings by a text search for the identifiers of the target | Rejected. A briefing of an unknown format can name the target in another way |
| Keep a table of the documents that each briefing names | Rejected for now. It changes the producers and needs a backfill |
| Keep the digest over the whole dataset, computed on the server | Rejected. Every collection run still makes the plan stale |
| Delete old runs as a side effect of `collect` | Rejected. Deletion stays an operator action with a preview |
| Prune old runs, but keep the first run of each body of each source | Selected |
| Also delete the first run when a snapshot names the same body | Rejected. A later purge of that snapshot would release the body for garbage collection |
| Select the prunable runs of the whole history in one step | Rejected. Source by source without a bound, 5,000,000 runs that are all kept took 61 s under the lock |
| Read a bounded number of runs in one step and continue from the last run read | Selected |
| Delete all old runs and let garbage collection release the bodies | Not decided. It changes which evidence is retained |

## Decision

1. Purge selects the rows of one logical item by queries over whole tables. It reads every
   briefing, in batches, and refuses one that it does not understand. It validates the whole
   lifecycle policy, and refuses purged content that has returned for any item.
2. `MAX_ROWS`, `MAX_METADATA` and `MAX_PLAN` apply to the rows of the deletion. The policy
   keeps the ceilings of its export: 100,000 rows and 32 MiB.
3. A plan (format 2) binds the request, the dataset, the policy revision, the migrations,
   each row that it deletes, the shared snapshots and the invalidated generations. A new
   reference to the target changes one of these, and apply returns `PURGE_STALE_PLAN`.
   Other ingestion, jobs, briefings and collection runs leave the plan valid. Every
   lifecycle decision, also on another item, changes the revision and makes it stale. The
   count of retained collection references is information for the reviewer.
4. A format 1 plan is never applied: `PURGE_PLAN_FORMAT_UNSUPPORTED`. If an earlier release
   recorded its purge event, the same plan and digest still replay the result.
5. Core migration 16 adds nine indexes and grants `ow_purger` DELETE on
   `ow.collection_runs`. Eight indexes serve foreign keys that PostgreSQL checks for each
   deleted row; three of them are on `ow.domain_observations`. The ninth,
   `collection_runs_body`, serves pruning. A test reads the catalog and requires an index
   for every foreign key that refers to a table from which purge deletes. The one exception
   is `ow.retrieval_members.document_id`: the primary key starts with `generation_id`, and
   PostgreSQL 18 can skip over its values. Purge sends its deletes in one pipeline per
   table.
6. `runs plan --older-than-days N [--after P]` previews, and
   `runs apply --cutoff T --sha256 D [--after P]` deletes, under `OW_PURGE_DSN` and the
   exclusive lifecycle lock. A run goes if it ended before the cutoff, is not `running`,
   and either names no object or is not the first run of its source with that object. A
   cutoff within the last day is refused.
7. One step reads at most 50,000 runs, by source and start time, and prints `next`, the
   place where it stopped. `null` means that it reached the end. `--after` starts the next
   step there. A place that names no source of the dataset is refused. The digest binds the
   dataset, the cutoff, the start and the run identifiers.

## Consequences and rollback

- Garbage collection and checkpoints see the same evidence references before and after a
  prune. A plan of `gc` stays valid.
- A prune records no policy event. A checkpoint taken before a prune still holds the pruned
  runs and restores them. They hold no document content.
- The counts of pruned runs are gone: accepted, suppressed and refused entries, times and
  error codes.
- The history still grows by one row for each distinct body of each source. A feed whose
  bytes change at every fetch keeps every run. Only a decision to release raw bodies that no
  snapshot and no collection state names can bound that.
- Purge still stops when the policy passes its ceilings. Each logical record has one policy
  row, so this happens below 100,000 records.
- An item with very many versions can pass `MAX_ROWS`. With one chunk and no enrichment a
  version is about seven rows, so about 1,400 versions.
- Plan and apply hold the exclusive lifecycle lock. A hold waits at most 5 s for it and then
  returns `LIFECYCLE_BUSY`. The time of a purge grows with the number of briefings and
  records. The time of a prune step is bounded by the runs that it reads.
- A step that reads only kept runs selects nothing. 1,000,000 runs need about 20 steps, each
  started by the operator, and every pass reads the kept runs again. A run that becomes
  prunable before the place of a later step waits for the next pass from the start.
- **Rollback.** An earlier release refuses core 16. To go back, restore the database and
  evidence pair from before the upgrade. Pruned runs and purged rows do not return to a
  core 16 dataset.

## Verification and limits

Native PostgreSQL 18 tests purge in a dataset far above the old limits, refuse at each
remaining limit, change the dataset between plan and apply, and place faults in rows that
the target does not select. They check that pruning keeps the references of garbage
collection, restores a checkpoint of the pruned data, upgrades core 15 with data and adopts
a core 15 checkpoint.

Measured with the restricted login on PostgreSQL 18 with 1 GB of memory on a 4-core VM that
ran other work (load 4 to 6). Records have one version, one chunk, one job and two events.

| Corpus | Target | Plan | Apply |
| --- | --- | --- | --- |
| 30,000 documents, 600 briefings of 50 documents | 5 rows | 1.3 s | 1.7 s |
| same | 9,001 rows | 1.8 s | 2.3 s |
| 50,000 documents, 200,000 runs, 2,000 briefings of 50 documents | 5 rows | 3.3 s | 3.9 s |
| same | 9,001 rows | 4.0 s | 3.8 s |

The process used at most 138 MiB. Without the first five indexes, the apply of 9,001 rows
took 10.8 s in the first corpus. At 50,000 documents the policy took about 1 s and the
briefings 2.4 to 2.9 s, so a corpus with more briefings of this size holds the lock longer
than a hold waits. Domain observations, measured on the same machine with 100,000
observations of another record:

| Observations of the target | Rows deleted | Apply without the three indexes | Apply with them |
| --- | --- | --- | --- |
| 1,500 | 3,005 | 36.1 s | 0.4 s |
| 4,000 | 8,005 | not measured | 0.7 s |

Retrieval members, 100,000 documents, 500,500 members and a target with 500 member
versions (1,003 rows): apply took 1.1 s with 5 generations and 2.9 s with 500 generations.

Single steps of a prune in a history of 5,000,000 runs, each a plan and an apply:

| History and first step | Steps | Runs deleted | Slowest plan | Slowest apply |
| --- | --- | --- | --- | --- |
| 30 sources, 20 runs for each body of a source, from the start | 5 | 237,499 | 3.5 s | 2.9 s |
| same, from the middle of the last source | 2 | 79,165 | 1.5 s | 3.0 s |
| 1 source, every body distinct, from the start | 5 | 0 | 5.2 s | 2.0 s |
| same, 300,000 runs before the end | 5 | 0 | 2.7 s | 0.9 s |

A step holds the exclusive lock for its plan and again for its apply. Steps of 200,000 runs
held it for up to 10.7 s. With 50,000 runs the slowest command took 5.2 s. A preservation
hold waits 5 s for the lock, so it can still return `LIFECYCLE_BUSY` during a prune and has
to be repeated.

The purge tables above were measured with empty domain and retrieval tables, and without
the indexes of the domain tables and of pruning. Not measured: remote attempt volumes,
purge of a corpus that is large in every table at once, a complete pass with the final
bound and more than 5,000,000 runs. [STATUS](../../STATUS.md) names the hosted runs and the
commit that they cover.
