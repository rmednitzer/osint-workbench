# ADR-0074: Repair failed jobs, and count only unfinished work

Status: ACCEPTED. Date: 2026-12-25.

## Context and alternatives

Measured on PostgreSQL 18 with core 15, after `import-text` of one document and one
chunk worker run: health reported `HEALTH_SOURCE_UNOBSERVED` and
`HEALTH_PENDING_JOBS_EXCEEDED` at a limit of 0, although all supported work was done.

- Each processed document left a ready `document.chunked` job that nothing claims.
  [ADR-0059](0059-chunk-output-integrity.md) uses it as the record of the committed
  chunk set. No consumer exists. A restore failed each such job.
- Nothing listed, requeued or acknowledged a failed job. `health` counted every one
  until its document was retired and purged.
- A source that only `import-text` or `observation record` created is enabled and was
  counted as never observed.

| Alternative | Outcome |
| --- | --- |
| No change. The operator cancels jobs, raises limits and edits rows with SQL | Rejected. The health result stays unusable as a signal |
| Stop creating `document.chunked` | Rejected. It removes the conflict check of ADR-0059, and stored rows and older checkpoints still need a rule |
| A consumer that only marks the job done | Rejected. It adds a unit and a claim for work that does not exist |
| Leave the rows ready and exclude the kind from the counts | Rejected. A restore still fails them |
| Store the row as done | Selected |
| A new login role for job repair | Rejected. `ow_writer` can already update every job and runs `job cancel`. A new role adds a credential and narrows nothing |
| Record acknowledgements as job events | Rejected. Worker logins can append events for their own kinds and could hide their failures |
| Requeue with a fresh attempt budget | Rejected. Attempt numbers would repeat and the maximum would no longer bound the claims |
| Disable a source that has no collector | Rejected. A restore and every import would have to guess the intent of a row |

## Decision

Core 16 adds `migrations/016_job_repair_search_and_purge.sql`.

1. A `document.chunked` row is stored as `succeeded` with attempt 0. A trigger does
   this on insert, so the worker needs no new grant and its code does not change.
   The migration sets stored ready and running rows, and rows that a restore failed,
   to `succeeded`. Only a row that has events gets the closing event `EVENT_RECORDED`:
   one event for every stored row would fill the row limit of checkpoints. Cancelled
   rows stay.
2. `ow_writer` lists, acknowledges and requeues failed jobs. `job list` returns at
   most 500 jobs, filtered by kind and error code.
3. An acknowledgement is a row in `ow.job_acknowledgements` with actor, rationale,
   login and time. The writer can insert and read it, not change or remove it. It
   counts only while the event that it names is the newest one of its job, or 0 if
   the job has none, so any later event ends it. A writer can insert rows for event
   numbers that do not exist yet. Each counts only while that event is the newest of
   the job. Actor text is not authentication.
4. `health` compares `failed_jobs` minus `acknowledged_failed_jobs` with
   `max_failed_jobs` and reports both numbers.
5. `job acknowledge` and `job requeue` require the attempt that the operator saw.
   A job that failed again since then refuses with `JOB_ATTEMPT_CHANGED`.
6. A requeue keeps the attempt count, so the maximum of five claims holds and a new
   claim gets a new fence. It appends the event `requeued` with the old error code.
7. A requeue is refused with a fixed code:

| Code | Case |
| --- | --- |
| `JOB_KIND_NOT_REQUEUEABLE` | A kind other than `document.accepted` or `document.enrich/…`, or no document |
| `JOB_ATTEMPTS_EXHAUSTED` | The attempt count reached the maximum |
| `JOB_CANNOT_SUCCEED` | The error follows from the stored job, its rows or the definition that its kind binds, for example the context size or a disabled route. A code that a fixable cause can also raise, or that judges model output, is not in this set |
| `JOB_OUTCOME_UNKNOWN` | `INFERENCE_OUTCOME_UNKNOWN`. See [marker safety](../inference-marker-safety.md) |
| `JOB_REMOTE_UNSETTLED` | A remote attempt of the job is neither denied, released nor settled |
| `JOB_RECOVERY_UNSAFE` | An enrichment job that a restore failed |
| `DOCUMENT_RETIRED_OR_EXPIRED` | The document is not visible |
| `STALE_ENRICHMENT_SOURCE` | An enrichment job for a version that is no longer current |

8. A source counts as unobserved only if a collector attempted it and none
   succeeded. A source without any attempt is counted in `uncollected_sources`. An
   installation whose enabled sources are all of this kind can be ready, and the
   format 2 acquisition state is `manual`.

## Consequences and rollback

- A settled remote attempt permits a requeue. The provider may then perform and
  charge the work again, as the ledger already permits for that operation ID.
- A requeue does not check that the store, the server or the route works. The chunk
  worker and the remote route still claim first (JOB-9 and CLD-7), so an early
  requeue costs one attempt.
- A restore cannot know about an enrichment requeue that happened after its
  checkpoint. A job that had failed before the checkpoint can be requeued again in
  the restored dataset, and a remote route can then charge twice.
- A collector that has never run leaves no source row, or a row without an attempt
  if an import came first. Health does not report either case as unobserved. An
  operator who expects collection checks `uncollected_sources`.
- Acknowledgements follow their job through purge and checkpoints. Purge receipts of
  earlier cores stay valid. Actor and rationale are private data.
- Core 15 software refuses core 16. To roll back, restore the pair of database and
  objects that was captured before the upgrade with the previous version.

## Verification

`tests/test_job_repair.py` runs against PostgreSQL 18 with the writer, chunk worker,
enricher, dispatcher, reader and collector logins. It covers the refusals, the
fencing of an old lease, the attempt bound, the denials, the ledger rule, purge, the
upgrade from core 15 and the restore of core 15 and core 16 checkpoints. The systemd
service harness, whose expectations change, runs only on hosted runners.
[STATUS](../../STATUS.md) names the hosted runs and the commit that they cover.

## Successor note (2026-12-27)

JOB-9 changed the [chunk worker](../operational-profile.md#bounded-worker).
It checks the evidence store before spending an attempt. Requeue itself still
does not check the store.

## Interpreting a refusal (2027-01-02)

[Remote admission](0080-remote-job-admission.md) can roll back a provisional
claim while retaining a separate ledger entry. A requeue refusal reports
one reason only. The budget check precedes the ledger check. Use the
[operator procedure](../operational-profile.md#failed-jobs) before retrying
or starting separate work, including after a restore.
