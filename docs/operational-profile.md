# First supervised profile and adoption gates

The bounded profile is RSS/Atom, explicitly configured [static HTML](static-html-acquisition.md),
or single-source API collection,
durable character-chunk processing,
lexical reads and seven stdio MCP tools. Optional local retrieval can be selected
explicitly. It requires separate model-quality and resource acceptance; installing
it does not make it adopted. Enrichment, cloud and domain profiles retain their
own implementation and acceptance work in [the backlog](implementation-backlog.md).
See [ADR-0045](adr/0045-bounded-operational-profile.md).

## Goal and acceptance

On an operator-provisioned supported Ubuntu host, approved external source
configuration shall produce immutable evidence and accepted jobs; bounded worker
ticks shall produce committed chunks; authorized reads shall return verified
content; failed/stale/unconfigured dependencies shall produce a failed aggregate
health result. A private checkpoint plus separately trusted current policy shall
restore into an isolated empty target and preserve accepted content while
respecting later retirement. All real sources and operational deployment details
remain external.

| Gate | Implementation/evidence needed | Adoption condition |
| --- | --- | --- |
| Collection and processing | Installed synthetic transport/parser/DB/store, real timer and worker acceptance | Operator approves actual sources, expected cadence, shared-host limits and egress |
| Read authority | Exact reader grants, actual read-only service storage and seven-tool protocol tests | Intended assistant client tested; its disclosure boundary accepted |
| Health | Explicit thresholds and failed/unavailable-state tests | Operator selects thresholds and monitoring response; no implied SLO |
| Retrieval | Compatible active generation and native inference tests | Independently labelled relevance/abstention and licence/resource gates accepted |
| Recovery | Composed capture/current-policy/empty-target restore and denied rollback tests | Independent custody, backup schedule/expiry, off-host durability, recovery point/time and representative volume measured |

These gates distinguish implemented mechanics from operational acceptance. The
revision-bound results belong in [STATUS](../STATUS.md); this table is not a pass.

## Bounded worker

`osint-workbench work --max-jobs 32` uses only `OW_CHUNK_DSN` and a read-only
`OW_EVIDENCE_ROOT`. The cap is 1–1000 claims per tick, default 32; it is a work
bound, not a throughput target. It claims only `document.accepted`. Successful
jobs commit independently. A failed job increments the aggregate failure count
and yields exit 1 after remaining bounded work; a backend exception stops the
tick with a redacted error. `limit_reached` does not mean more jobs exist, and
`idle_observed` means no job returned by this bounded claim poll, not an empty
queue. A claim can reap its limit of exhausted attempts before reaching an
eligible job; a later tick must poll again. The failed count covers jobs attempted
by this tick, not exhausted jobs reaped during claim admission.

Explicit [chunk operations and receipts](workflows.md#explicit-chunk-recovery-and-receipts)
allow writer-requested recovery without resetting earlier jobs. `work-once`
reports the downstream disposition; bounded `work` retains aggregate tick counts.

After skipping locked rows and reaping exhausted attempts, `work` and `work-once`
check the locked candidate and up to seven other due jobs with attempts left.
This follows the [local readiness rule](adr/0069-readiness-before-claim.md).
If valid payloads have visible snapshots, the store must supply both text and
raw bytes for at least one such snapshot. Otherwise the command exits 1 with a store error
before spending an attempt. An idle poll needs no store. Malformed jobs and
invisible snapshots still go through normal claim and failure handling.

If all sampled pairs are incomplete, even a healthy ninth job waits. Check the
mount, worker access and matching database and store versions. Restore missing
objects or review and cancel irrecoverable jobs before retrying. When another
pair is readable, a missing object fails its own job. A failed check rolls
back reaping in that poll. An outage after the check can still cost an attempt.
Stop `osint-workbench-work.timer` before maintenance or rollback to a version that
claims first. Earlier failures still need [job repair](adr/0074-job-repair.md).

A processed document leaves a `document.chunked` row that records its committed
chunk set. It is stored as `succeeded`, because no worker processes it. It does not
count as pending.

## Readiness and response

### Sanitized runtime diagnostics

Run `osint-workbench diagnose` for a fixed JSON report of application version,
numeric Python version, architecture, standard GIL build status, required
Ubuntu/Python/x86-64 profile matching and presence of
the reader DSN, evidence root and encoder/reranker manifest environment variables.
Presence means a nonempty value, not valid configuration. The offline default
does not connect to PostgreSQL, open application configuration/evidence/model
files or execute inference. It reads OS release metadata to identify the runtime.
It prints no environment values, paths, source identities or exception messages.
Unreadable or malformed UTF-8 OS release metadata yields an unknown OS profile.
A runtime match is not an installed-artifact qualification receipt.

Use `osint-workbench diagnose --check-reader` to opt into the existing bounded
database connection and reader-authority validation, followed by a schema-version
read on that same caller-owned session. A compatible schema is then checked
against the [PostgreSQL and pgvector version policy](runtime-support.md#postgresql-and-pgvector-minimum-versions).
The format 1 report adds a fixed `reader.versions` block. Each component has a
bounded observed `version`, its `minimum` and a state; PostgreSQL also identifies
its `supported_major`. An absent optional pgvector is `not_installed`. Schema or
authority failure leaves the version fields unchecked.

Only `compatible` exits 0; missing configuration, unsafe/unavailable authority,
invalid status, schema mismatch and `runtime_mismatch` exit 1 with fixed states. This
check needs only `OW_READER_DSN`; it does not instantiate models or require an
evidence root. `compatible` establishes this sampled reader/schema and reported
version check only. It does not inspect loaded binaries, verify vendor backports
or enforce these minimums on other application commands.
It does not test evidence permissions/integrity, active retrieval generation,
deployment-template drift, model identity/quality, freshness, backup or alerts.
Use `status`, explicit `health` thresholds and the separate adoption gates for
those tasks. Offline diagnostics exit 0 even for an unconfigured installation
or a runtime outside the required profiles; inspect the reported fields.

### Capacity report

`osint-workbench diagnose --check-capacity` needs `OW_READER_DSN` and uses the same
reader/schema/version gate for database counts. It also reads
`OW_EVIDENCE_ROOT`, and `OW_EVIDENCE_MAX_BYTES` for the byte budget of the store. Set the
last one to the value of the producers, or the reported limit is the default. The command
exits 0 if the reader is compatible, whatever the usage is.

`capacity` has one entry for each ceiling: `limit`, `used`, `at_least` and `at_most`.
`used` is exact. `at_least` and `at_most` bound a value that the reader cannot count.
`unknown` means that nothing shows the value. It does not mean zero or safe.

| Entry | What it shows | Command that stops past the limit |
| --- | --- | --- |
| `purge_rows`, `purge_metadata_bytes`, `purge_plan_bytes` | Limits of the rows that one purge deletes, not of the dataset; always unknown | `purge plan`, `purge apply` |
| `checkpoint_rows`, `checkpoint_file_bytes` | Lower bounds | `checkpoint`, `restore` |
| `policy_revision`, `policy_rows`, `policy_bytes` | The revision is exact, the rows are a lower bound | New items and policy changes, including purge events. Export, checkpoint and restore also check capacity |
| `gc_store_entries`, `gc_candidate_bytes`, `gc_plan_bytes`, `gc_references` | Entries count the whole inventory. Candidate bytes are bounded by store size. References are a lower bound. | Default `gc plan` checks the entry count. [Batches](garbage-collection.md#plan-in-batches) limit selected entries and bytes per plan. All plans keep the envelope and reference limits. |
| `evidence_objects`, `evidence_bytes` | Exact | New objects are refused once the count or the budget is reached |
| `evidence_staging_files` | Exact, with limit 0 | New objects are refused while a staging file exists |

A normal write has a staging file for a moment. A value that stays above 0 means that a
writer left one behind and new evidence is blocked: follow
[abandoned staging files](garbage-collection.md#abandoned-staging-files).

The row sum contains these rows that the reader may count:

- all documents, snapshots, sources and chunks, and the jobs that are ready, running,
  failed or cancelled;
- the visible document heads and assertions;
- with the retrieval profile: embedding spaces, generations, the active alias and the
  visible members, vectors and exclusions;
- the policy history: its events, active holds, tombstones and the lifecycle items of
  visible heads and retired records, and the control row.

It leaves out briefings, collection runs and their state, finished jobs, job events and
acknowledgements, reviews, ledger attempts, domain history and released holds. The lower
bound of `checkpoint_file_bytes` adds visible document and chunk text to the sizes of
referenced objects. `gc_references` and those sizes come from at most 10,001 visible
snapshots, so the report cannot show that `gc_references` passes its limit.
[Pruning](lifecycle.md#budget-for-retained-runs) keeps the first run of each
distinct body for each source. When every fetch brings a new digest, the
checkpoint row count can grow while the reader's lower bound stays flat.

Use these rules when deciding whether a command will fit.

- `at_least` above `limit` shows that the command will refuse.
- `used` or `at_most` within `limit` shows that this limit does not stop it.
- A lower bound within `limit`, or `unknown`, shows nothing. For the checkpoint and
  policy limits, the operator of `OW_RECOVERY_DSN` reads the exact numbers with
  [`checkpoint --measure`](recovery.md#ceilings). No command reports them for the purge
  and `gc` limits yet ([backlog REC-13](implementation-backlog.md)).

A count holds the shared lifecycle lock, which a hold and every other lifecycle change
waits for. So each count has its own session and a timeout of 1 s, and no new count starts
after 3 s. A count that fails, runs out of time or is skipped is missing from the sums,
which then stay lower bounds. `missing_counts` names each of them. A value with no count
at all is `unknown`.

The store scan stops after 10 s or 100,000 objects and then gives lower bounds only. It
also gives lower bounds if a name disappears while it runs, as during a write or a
collection. A name that is neither an object nor a staging file, or a store that this
account cannot read, leaves all store values `unknown`. The report contains no path or
identifier. No threshold is recommended here: decide from the growth that you observe
between two reports, but only if `missing_counts` is empty in both. Allow room for
[policy decisions](lifecycle.md#policy-capacity), especially holds. Purging a
record consumes an additional policy row.

### Aggregate health

Run `osint-workbench health --max-source-age-seconds AGE --max-pending-jobs PENDING
--max-failed-jobs FAILED`, replacing every uppercase token with an explicit
operator-approved integer. Source age accepts 1–31,536,000 seconds; job limits
accept 0–1,000,000. These are configuration bounds, not recommended thresholds.
The command needs `OW_READER_DSN` and `OW_EVIDENCE_ROOT`, as other reads do.
`osint-workbench status` with the same two variables prints the aggregate that the
`pipeline_status` tool returns, without applying any limit.
Add `--require-retrieval` only with an explicitly configured encoder manifest and
an accepted retrieval profile. No model or provider is selected automatically.

Use `--require-current-index` when a compatible generation alone is insufficient.
It implies `--require-retrieval`. A missing or incompatible generation yields
`HEALTH_RETRIEVAL_UNAVAILABLE`. A ready generation with changed or unknown
heads yields `HEALTH_INDEX_NOT_CURRENT`. Without the stronger flag, drift
remains visible and does not itself fail readiness.

The `corpus_state` sample is `current`, `changed` or `unavailable`. It compares
up to 1,001 sorted active head IDs against the generation digest, with the extra
row detecting overflow of the 1,000-document build limit. After the profile
checks, a single statement reads the active generation, registered space,
exclusions and ordered IDs. It sees ingests committed before that statement
starts. It fetches no bodies and runs no models. Later changes can make the
sample stale.
Check `excluded_documents` separately. A current index may still have explicit
encoder exclusions. A null count means unavailable. On drift, review the
[build limits and activation procedure](local-retrieval.md) before rebuilding.

`status` also reports `acknowledged_failed_jobs`, the part of `failed_jobs` that an
operator has [acknowledged](#failed-jobs).

`status` also reports `partially_indexed_documents`. These are the stored document
versions, retired ones included, whose
[full-text index](mcp-read-contract.md#lexical-matching) can miss words of the text. No
health limit applies to them. With the reader login this query lists the visible ones:

```sql
SELECT document_id FROM ow.visible_documents WHERE search_vector @@ $$'partial index'$$::tsquery;
```

### Profile states and document coverage

The default health report remains format 1. Add `--profile-states` to the same
command for format 2. Keep the three explicit numeric limits. The new
`profiles` object describes what was observed. The top-level `ready` value,
exit status and `reasons` apply the operator's gates. For example, a lexical
installation can be ready with retrieval `unconfigured`. An unmatched attempt
can degrade acquisition while the last success still meets the age limit.

| Profile | Interpreting the sample |
| --- | --- |
| `acquisition` | `unconfigured` means no enabled sources. If no enabled source has a collector attempt, the state is `manual`. Without a recorded success, the state is `unobserved` or `unavailable` if there is an error. With a recorded success, any gap in freshness, unmatched attempt or future attempt makes it `degraded`. Otherwise it is `ready`. |
| `jobs` | `ready` means the pending count and the unacknowledged failed count are within the supplied limits. `degraded` means one or both limits were exceeded. `ready_jobs` and `running_jobs` split the all-kind pending count. A pass cannot establish worker progress. |
| `retrieval` | `unconfigured` means no encoder or no active profile. An incompatible generation or required migration yields `unavailable`. A compatible generation is `ready` with complete document coverage and `degraded` otherwise. |

Each source count in `facts` describes enabled sources at the sample, except
`sources` which also includes disabled ones. Counts can overlap.

- `attempted_sources` and `successful_sources` count sources with a recorded
  attempt and a recorded success respectively. `unmatched_attempts` counts
  sources whose latest attempt has no success at or after it. This can include
  work in progress. `future_source_attempts` flags timestamps ahead of the
  database statement clock. These are counts of sources, not an event history.
- `fresh_sources` requires a fresh source state and a nonfuture success within
  the supplied age. `retained_after_error_sources` counts errors alongside an
  earlier success. `partial_sources` counts the current `API_PARTIAL` marker.
  A retained success after an error does not count as fresh.
- `coverage_state` compares `indexed_documents` with `active_documents` for
  a compatible current generation in the same statement as the head sample.
  Each visible head needs at least one visible vector for this generation and
  no explicit exclusion. Additional chunks never fill a missing head. A
  nonempty match is `complete`. Gaps give `partial`. Zero heads give `empty`.
  For changed or unknown heads and unavailable profiles the state is
  `unavailable` and both counts are null.

Add `--require-complete-index` to require `complete` coverage. It implies
`--profile-states`, `--require-current-index` and `--require-retrieval`.
`HEALTH_INDEX_INCOMPLETE` means the head digest matched but coverage was
partial or empty. Check exclusions, vector retention and the active generation
before a reviewed rebuild or rollback. The probe never repairs the index.
Vector presence cannot establish chunk integrity, encoder quality or recall.

With valid thresholds, format 2 reports `HEALTH_UNAVAILABLE` on reader setup
or query failure, `HEALTH_INVALID_STATUS` on invalid aggregate counts and
`HEALTH_SCHEMA_MISMATCH` on a different core schema. In these cases each
profile is `unavailable` and unmeasured counts are null. Restore the scoped
reader and compatible configuration, then repeat the same probe.

### Exit status and response

Exit 0 means this metadata sample met all supplied limits. Exit 1 means failed
readiness or a sanitized configuration/backend failure. Disabled sources do not fail
freshness, but no enabled sources fails readiness. An enabled source with no
successful observation, stale success, recorded error or future success time also
fails. A source that only `import-text` or `observation record` created has no
collector attempt. It counts in `uncollected_sources`, not in `unobserved_sources`,
and has nothing to become stale. An installation that only imports is ready when its
other limits pass. In format 2 its `acquisition` state is `manual`. A collector that
has never run cannot be told apart from an import, so a monitor of an installation
that collects must also expect `uncollected_sources` to be what it intends.

Source freshness uses database time and its configured freshness
state in addition to the supplied maximum age. Equality with a job limit passes.

The JSON contains fixed reason codes and aggregate counts. It excludes source
names, URLs, model responses, raw exceptions and paths. It does not verify every
evidence object, run a search, execute a model, check a backup, test notification
delivery or prove sustained availability. Status and source aggregates are sampled
in separate transactions; a concurrent update can change the next observation.

The report has `format`, `kind` (`aggregate_health`), `ready`, `reasons`,
`thresholds` and `facts`. Format 1 `facts` are `schema_version`, `sources`,
`enabled_sources`, `unobserved_sources`, `uncollected_sources`, `stale_sources`,
`error_sources`,
`future_source_successes`, `pending_jobs`, `failed_jobs`,
`acknowledged_failed_jobs`, `retrieval`,
`retrieval_state`, `corpus_state` and `excluded_documents`. An unmeasured count is
null.

Without `--profile-states` or `--require-complete-index`, a reader that cannot be
set up produces no report. The command prints `{"error": "CODE"}` on standard
error, for example `DATABASE_CONFIGURATION_REQUIRED`, `UNSAFE_READER_IDENTITY`
or `BACKEND_UNAVAILABLE`. An out-of-range limit prints
`INVALID_HEALTH_THRESHOLDS` the same way. A monitor must treat exit 1 without a
report as a failure.

| Reason code | Failed condition | Operator response |
| --- | --- | --- |
| `HEALTH_UNAVAILABLE` | The reader query failed; in format 2 also reader setup | Inspect private local service and dependency state; restore the scoped login without broadening runtime grants |
| `HEALTH_INVALID_STATUS` | Aggregate values are malformed or inconsistent | Verify that binary and schema match; inspect private database state |
| `HEALTH_SCHEMA_MISMATCH` | Core schema differs from the installed binary | Install the matching binary or follow [the upgrade order](deployment.md#stop-upgrade-and-rollback) |
| `HEALTH_UNCONFIGURED` | No enabled source | Verify the approved source configuration and that collection has run |
| `HEALTH_SOURCE_UNOBSERVED` | A collector attempted an enabled source and recorded no success | Verify due scheduling, acquisition receipts and transport |
| `HEALTH_SOURCE_STALE` | A source is marked stale or its success is older than the limit | As above; retain the last good evidence |
| `HEALTH_SOURCE_ERROR` | A source has a recorded error, including `API_PARTIAL` | Inspect acquisition receipts and transport; retain the last good evidence |
| `HEALTH_SOURCE_CLOCK_SKEW` | A recorded success is in the future | Reconcile the database clock and recorded state before trusting freshness |
| `HEALTH_PENDING_JOBS_EXCEEDED` | Ready plus running jobs exceed the limit | Check job kinds, worker ticks and lease state. An enrichment tick that cannot use its server claims nothing and names the cause in `blocked` |
| `HEALTH_FAILED_JOBS_EXCEEDED` | Unacknowledged failed jobs exceed the limit | See failed jobs below |
| `HEALTH_RETRIEVAL_UNAVAILABLE` | Required retrieval is missing or incompatible | Inspect manifest and generation compatibility; use labelled lexical fallback if policy allows it |
| `HEALTH_INDEX_NOT_CURRENT` | Heads changed since the generation or cannot be compared | Review build limits, then rebuild and activate |
| `HEALTH_INDEX_INCOMPLETE` | Current generation lacks vectors for some heads, or there are none | Check exclusions and the active generation |

### Failed jobs

`HEALTH_FAILED_JOBS_EXCEEDED` compares the failed jobs that nobody has
acknowledged with the limit. The facts report `failed_jobs` and
`acknowledged_failed_jobs`. The following commands use `OW_WRITER_DSN`.

```sh
osint-workbench job list
```

`job list` shows the oldest failed jobs first, 100 by default and at most 500.
Use `--kind` and `--error-code` to filter the results and `--limit` to bound the
list. For example, `--kind document.accepted --limit 20` selects up to 20
chunk jobs. Add `--include-acknowledged` to include handled failures. If
`truncated` is true, more jobs match the selection.

Set `JOB_ID` and `ATTEMPT` to `job_id` and `attempt` from the same row. Check its
`kind`, `last_error` and `document_id`, then inspect the job's events.

```sh
osint-workbench job inspect "$JOB_ID"
```

**Check the original effect before retrying or replacing work.** A refusal
reports the first stop. For example, on the last allowed claim,
`JOB_ATTEMPTS_EXHAUSTED` can hide an unknown inference outcome, an
unsettled provider attempt or a restore that lost later history.
A new operation can run and incur another charge.

1. Match the job, attempt and document to the original request. Keep
   the original operation details and receipts private. `job inspect`
   omits the payload. A truncated list cannot rule out other failures.
2. Check any [native receipt](local-intelligence.md#recover-from-inference_outcome_unknown),
   [local API receipt](local-inference-api.md#ambiguous-outcome-and-explicit-resolution)
   or [remote exposure](cloud-routes.md#settlement) for that work.
   After a [restore](recovery.md#operator-procedure), also check the
   old host and any effects since the checkpoint. Stop if the effect
   or authority to repeat it remains uncertain.
3. Choose an action for the observed failure. Both commands below
   refuse a later failed attempt with `JOB_ATTEMPT_CHANGED`. Refresh
   the record and review the new failure before acting.

**Requeue** only after removing the cause, for example by mounting the evidence
store. The command keeps the attempt count and returns the job to the queue.
It checks no store, server or route. Each committed claim spends another
attempt. A remote requeue can result in a new charge even after settlement.

```sh
osint-workbench job requeue "$JOB_ID" --attempt "$ATTEMPT"
```

**Acknowledge** if the job must not or cannot run again. Set `ACTOR` and
`RATIONALE` to record who handled the failure and why. The job stays failed.
A later event on the job ends the acknowledgement.

```sh
osint-workbench job acknowledge "$JOB_ID" --attempt "$ATTEMPT" \
  --actor "$ACTOR" --rationale "$RATIONALE"
```

#### Interpret a requeue refusal

These refusals leave the job unchanged. They do not authorize a new enqueue.

| Code | What to check |
| --- | --- |
| `JOB_NOT_FOUND`, `JOB_NOT_FAILED`, `JOB_ATTEMPT_CHANGED` | Check the dataset, job ID, status and attempt again. Never substitute a later attempt automatically. |
| `JOB_KIND_NOT_REQUEUEABLE` | Inspect the job kind and stored input. Only document chunking and enrichment can qualify. |
| `JOB_ATTEMPTS_EXHAUSTED` | The budget is spent. Inspect the original failure and outstanding effects even if this is the only code returned. |
| `JOB_CANNOT_SUCCEED` | Investigate the stored input and its dependencies. Preserve conflicting chunks and receipts. A new job cannot repair corrupt evidence. |
| `JOB_OUTCOME_UNKNOWN` | A failed job recorded `INFERENCE_OUTCOME_UNKNOWN`. Resolve the matching receipt. Resolution leaves that failure in place. |
| `JOB_REMOTE_UNSETTLED` | Reconcile every attempt of the operation under the accounting procedure. Keep unresolved reservations. |
| `JOB_RECOVERY_UNSAFE` | Restore failed an enrichment job. Reconstruct any later effects independently. The restored job cannot be requeued in this state. |
| `DOCUMENT_RETIRED_OR_EXPIRED`, `STALE_ENRICHMENT_SOURCE` | Respect the visibility or current-version decision. Do not retry a different version under the old identity. |

If a separately authorized operation is still necessary, follow the
[producer retry procedure](workflows.md#retry-an-enqueue-or-start-new-work).
Acknowledge the original failure only after handling it. Acknowledgement
changes the health count without resolving a receipt or settling a charge.

### Service monitoring

Install service templates only after the account/storage procedure in
[deployment](deployment.md). A failed health unit is observable locally through
systemd/journald. Operator monitoring and alert routing must be configured and
tested separately; the repository sends no notifications. Keep private journals
and collector details out of public CI/support artifacts.

## Recovery and cutover

Follow [recovery](recovery.md) for private capture and isolated restore. Keep the
current policy revision and its trusted digest outside the rollback set. Do not
put recovery-owner credentials in a recurring worker or infer independent custody
from two files on one host. Stop writes before a planned cutover, verify the
restored database/evidence pair with representative reads, and resume collection
only after explicitly re-enabling approved sources. A source checkpoint restores
with sources disabled. Restore does not requeue uncertain chargeable work.

The repository acceptance adds a composed synthetic collected/chunked recovery
path, including later-policy retirement and invalid-digest/rollback refusals.
The collected jobs run through separate CLI processes with only the chunk-worker
credential. After isolated restore, a fresh installed CLI MCP subprocess receives
only the reader credential and evidence root. The SDK client searches retained
content, verifies its document/evidence reads, checks retired document/snapshot
refusals and disabled-source state, then exercises corrupt raw-evidence refusal
and successful reread after fixture repair in the same session. Queued unsupported
downstream work remains explicit and is quarantined by restore rather than
silently counted as processed. These are synthetic SDK-client integration checks,
not independent assistant-client acceptance or production evidence repair guidance.
This tests logical recovery mechanics across processes. Automation with least
backup authority, scheduling, remote storage, retention/expiry, custody failure,
large-corpus limits and target-host recovery timing still need implementation and
operator acceptance. No RPO/RTO or operational go-live is inferred from the fixture.


## Optional local API enrichment service

The separate [bounded local-API worker](local-inference-api.md#optional-bounded-supervised-worker)
can process explicitly enqueued extraction jobs under a selected manifest. It does
not expand the core chunk worker, approve proposals, qualify a useful model or
close the full enrichment/domain roadmap. Its persistent uncertainty and loaded
credential custody require separate provisioning; the timer is never enabled by
installation. Current revision-bound service evidence belongs in STATUS.

An unreachable server, an unresolved receipt or an unusable evidence store fails
the unit and leaves the queue as it is. `failed_jobs` then stays the same and
`pending_jobs` can grow, so monitor the state of the unit as well. The tick prints the
code in `blocked` to the journal.


## Runtime capabilities and evidence allocation

See [ADR-0064](adr/0064-security-scan-control-boundaries.md). Provision the chunk
login with only `ow_chunk_worker`. Local enrichment uses only `ow_local_enricher`
and `OW_ENRICHMENT_DSN`; governed generation uses only `ow_dispatcher` and
`OW_DISPATCH_DSN`. Keep `ow_writer` for explicit operator production commands.
Do not combine these memberships or share a login across deployed components.

The database administrator registers the selected enrichment login in
`ow.worker_kinds` with its exact `document.enrich/GENERATOR_SHA256` kind and
`local` or `remote` execution class. Use the generator identity from the selected
validated manifest; changing that manifest requires an explicit assignment update.
Use `local` for `ow_local_enricher` and `remote` for `ow_dispatcher`. Chunk
workers need no row.

After checking the login's authority, `enrich work-once` and `enrich work`
check the assignment before polling the queue or contacting the generator.
If the login, class and kind do not match one row, the command exits 1 with
`WORKER_REGISTRATION_MISSING`, even when idle. No attempt is consumed. Check
the selected manifest or route and have the administrator correct the assignment
before restarting the worker. The worker cannot register itself.

Queue reads remain shared. PostgreSQL checks the assignment again when a worker
changes a job or inserts an event. Only the claiming login can renew a live
lease, even if another worker of the same kind knows the fence. After expiry
another worker can claim the job with a new fence.

Select `OW_EVIDENCE_MAX_BYTES` consistently for every writer sharing a CAS root.
The default is a finite 1 GiB library safety bound, not an operational capacity
recommendation. A store also admits at most 100000 objects. Exact deduplication
continues at either limit. A writer reusing an existing object verifies its bytes
and syncs the shard directory and evidence root before metadata can commit.
This also applies when another writer published the object during the wait for
the allocation lock. If either sync fails, check the storage before retrying.

New bytes that exceed the byte budget fail with
`EVIDENCE_BUDGET_EXHAUSTED`. A store that already holds 100000 objects refuses
new bytes with `EVIDENCE_BUDGET_UNAVAILABLE`. Unknown files and abandoned staging
files cause the same code. Run
[`staging quarantine`](garbage-collection.md#abandoned-staging-files) first: it clears
what a killed writer left and reports other entries. If it reports none, count the
objects before starting a custody or integrity investigation. Inspect retention and
capacity. Keep referenced evidence even when the store is full. For more than
10,000 entries, use [reviewed cleanup batches](garbage-collection.md#plan-in-batches)
for eligible orphans.

Every new object lists and checks the whole store under one lock. The
[local overlay measurement](testing/evidence-allocation-2026-12-28.md)
reached the 100,000-object limit. Median time for a new 1 KiB object was
47.79 ms at 10,000 existing objects and 450.23 ms at 99,999. Measure your own
filesystem and writer load before choosing an operating limit. The private
`.allocation-lock` is part of the writer protocol; do not replace it while writers
are active. External filesystem, database/WAL and backup quotas remain required.

Quiesce workers before migration 13 and provision the new logins before restart.
Historical running jobs can be reclaimed after expiry. Historical remote attempts
with unknown ownership remain for separate accounting, never automatic release.
Recovery does not import `worker_kinds`: reprovision deployment assignments under
administrator authority on the isolated restored target. Binary rollback requires
the matching pre-migration database; an old binary is not a schema downgrade.
