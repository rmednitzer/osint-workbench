# Local workflow contract

The PostgreSQL database clock controls leases and retry eligibility. A claim increments
attempt and allocates a fresh fence. Completion, renewal and failure require the live
fence. Expired claims can be reclaimed; exhausted attempts become failed. An explicit
retryable failure schedules `min(3600, 2 ** min(attempt, 12))` seconds from the database
clock; an expired lease is eligible for immediate reclaim. The default maximum is
five claims. Errors persist bounded codes, never exception messages or source
content. Job-key replay retains the
first accepted payload. Callers needing changed work must use a new versioned key.

Cancellation acquires the job row lock, sets a terminal state and revokes its fence.
It prevents later acceptance by the supplied worker. It does not prove process or
external execution stopped. A completion that wins the same lock before cancellation
remains succeeded. Failed/succeeded/cancelled jobs are not automatically restarted. An
operator can [list, requeue or acknowledge](operational-profile.md#failed-jobs) a
failed job. Other repeated work needs a new explicitly versioned operation.
To cancel a job, set `JOB_ID` to its UUID and run
`osint-workbench job cancel "$JOB_ID"` with `OW_WRITER_DSN`.

Explicitly routed enrichment can call the governed compatible cloud adapter. Its reservation,
dispatch, unknown outcome and separate accounting-settlement rules are described in
[cloud routes](cloud-routes.md); job fencing cannot undo a provider request or charge.

Each command reads one credential variable and never falls back to another.

| Commands | Variable | Login |
| --- | --- | --- |
| `chunk enqueue`, `enrich enqueue`, `job` | `OW_WRITER_DSN` | `ow_writer` |
| `work`, `work-once` | `OW_CHUNK_DSN` | Only `ow_chunk_worker` |
| `enrich work-once` with a native or local API manifest, `enrich work` | `OW_ENRICHMENT_DSN` | Only `ow_local_enricher` |
| `enrich work-once --route` | `OW_DISPATCH_DSN` | Only `ow_dispatcher` |

The workers also read `OW_EVIDENCE_ROOT`. Enrichment logins additionally need an
`ow.worker_kinds` assignment. See the
[command and credential reference](command-reference.md#database-credentials).
`osint-workbench status` (`OW_READER_DSN`, `OW_EVIDENCE_ROOT`) prints the same
aggregate as the MCP `pipeline_status` tool.

`work-once` claims only `document.accepted`. It verifies raw/text objects and document
provenance, derives deterministic character chunks, then locks/rechecks the live job.
Before completion, the worker compares the complete retained document/algorithm
chunk set with deterministic IDs, coordinates, hashes and bodies. Conflicting or
extra rows cause terminal `CHUNK_INTEGRITY_MISMATCH`; the worker preserves them
for investigation and rolls back its new rows. It does not overwrite evidence or
create downstream work to conceal a conflict. Compatible partial sets can complete.
A conflicting preserved downstream payload causes `CHUNK_DOWNSTREAM_MISMATCH`
under the same transaction; its prior job, payload and history stay unchanged.
See [ADR-0059](adr/0059-chunk-output-integrity.md) for concurrency and rollback limits.
Chunks, the `document.chunked` record, success and the attempt event commit together.
A failed transaction accepts none of those effects. Unknown kinds remain queued.
The worker does not claim exactly-once execution: retries can repeat computation.
Only database acceptance is fenced. Chunk identity includes split parameters.
`enrich work-once` is a separate explicit worker for its configured generator;
the core worker does not claim enrichment or arbitrary queued job kinds.

`work --max-jobs` repeats that same claim/acceptance path for one bounded tick
and emits aggregate counts; `work-once` retains its per-job output. Both open
the evidence store read-only. The [operational profile](operational-profile.md)
defines cap/idle/failure semantics, supervision and the unsupported downstream
backlog; the [deployment procedure](deployment.md) covers explicit shared read
custody. Neither command initiates model downloads, inference or cloud work.

## Retry an enqueue or start new work

First distinguish a lost producer reply from a failed job. Preserve the
original request and available receipts privately. A missing reply does
not tell you whether the transaction committed.

| Situation | Operator action |
| --- | --- |
| An explicit enqueue reply was lost | Check the original dataset and current state. Repeating the exact authorized request may create the job if the first call did not commit or the row no longer exists. Never use enqueue as a read probe. |
| A retained job is ready or running | Inspect its state. An expired lease can permit another claim. A new operation could overlap with the original. |
| A job failed | [Check outstanding effects](operational-profile.md#failed-jobs) and resolve the cause. Requeue only an eligible failure with its observed attempt. |
| A job succeeded or was cancelled | Keep the terminal history. Confirm the accepted result or any computation still in progress before considering separate work. |

For a retained explicit chunk job the identity binds the document, snapshot,
chunker and operation ID. Enrichment binds the document, snapshot, generator,
prompt version, operation ID and optional data class. Changing a bound
value can create a second job even with the same operation ID. Keep the
original classification. Never change it to pass a refusal.

A newly inserted job gets its own attempt budget. Use a distinct operation ID
only for separately approved work after reconciling earlier effects.
A new ID cannot revoke an old lease, clear a local receipt or cancel
a provider request. There is no producer reset command. A lost
acknowledgement of a requeue calls for a fresh inspection of the job and
events before any further action.

## Explicit chunk recovery and receipts

After inspecting the original job and correcting its cause, set `DOCUMENT_ID`
to the retained visible document's `document_id`. As the writer, choose an
operation ID for this repair. The example uses `repair-1`.

```sh
osint-workbench chunk enqueue --document-id "$DOCUMENT_ID" --operation-id repair-1
```

Set `JOB_ID` to the returned `job_id` and run `osint-workbench job inspect "$JOB_ID"`.
Use the normal chunk worker for pending work.
Reusing `repair-1` for that document/algorithm preserves the
same job even when failed, cancelled or succeeded. A different ID creates a new
operation with its own retry budget; it never resets the original. Neither enqueue
nor chunking runs enrichment, inference, cloud work or downstream consumers.
Historical versions can be chunked without changing the current source head.
Retired/expired documents remain refused. IDs are bounded nonsecret labels;
see [ADR-0054](adr/0054-explicit-chunk-operations.md) for algorithm binding and rollback.

The enqueue result contains `job_id`, `job_status`, `enqueue_effect` and
`requeued: false`. `pending_or_running` describes current stored nonterminal
state; it does not assert that this call inserted a new row. `terminal_preserved`
means the same terminal job is retained and no new work was scheduled.
`work-once` success adds `downstream_enqueue`; the same receipt is stored in the
job result. A terminal downstream receipt does not turn chunk success into
end-to-end pipeline completion. No worker processes `document.chunked`. Its row is
stored as `succeeded`, so the receipt reports `terminal_preserved`.
Receipts describe committed transaction-time observations; a later worker may
change nonterminal status.

`import-text` retains `document_id` and adds `document_effect` (`inserted` or
`version_replayed`) and a `processing` receipt. A newly inserted job reports
`inserted`/`ready`. A preserved conflicting job reports `existing_preserved` with
unknown ID/status. Immutable replay reports `not_enqueued`, also with unknown
ID/status; it does not inspect or repair earlier jobs. The Python ingestion API
keeps its default document-ID return; `describe=True` opts into this envelope.
Internal current-item reconciliation can report `current_item_reused` without
an enqueue. Collectors need no downstream read/update grants, and their aggregate
accepted-document counts are not processing-success counts.

## Item identity on text import

`import-text` identifies an item by `--source-id` and the file's base name. A
different file with the same name under that source is a new version of the same
item and replaces its current head in search. Retirement or expiry applies to that
name, so later files with it are refused. Re-importing an earlier version does not
move the head back. Use distinct names for distinct items.

## Publication time on text import

When the publisher gives an explicit instant, a writer can preserve it on import.

```sh
osint-workbench import-text --file bulletin.txt --title 'Storage update' \
  --source-id bulletin --published-at 2026-01-01T10:00:00+01:00
```

Use the [same timestamp profile as search](mcp-read-contract.md#search-scope-and-results).
The command converts equivalent offsets to the same UTC instant before deriving
the document ID. A changed publication time can create a new document version.
Omit the option for an unknown time or a date without a time zone. The default
stays null. File modification and import times never substitute for publication.

## Collector admission

Each collector holds a PostgreSQL session advisory lock for one source. Hash collisions
may serialize unrelated sources but cannot grant extra authority. All acceptance uses
that same connection. Lost connections stop acceptance and release the lock. Another
collector then marks previous running receipts interrupted. Each item and run count
commit together; a later failure preserves accepted evidence with a failed run receipt.
Replay deduplicates accepted versions. Last success advances only after all entries
are accepted. Disabled sources update status without acquisition. Parser-invalid items
fail the run rather than silently disappearing. Native HTTP/TLS fixtures route
synthetic peers through the actual transport and parser; production has no switch
to opt out of public-address validation. Item reuse and source-head reconciliation
follow [the scheduled acquisition contract](scheduled-acquisition.md).

A failed command does not establish that the database rolled back. If the
item committed but its acknowledgement was lost, its document and job can
survive in a failed run. An attempt killed after the final commit can already
be successful. Check the original run ID, accepted count and source state.
[Replay under a fresh run ID](testing/acquisition-interruptions-2026-12-31.md)
keeps the original outcome and reuses an accepted version and its job.

The feed parser is a fresh isolated-mode Python process with no inherited credentials,
three CPU seconds, 512 MiB address space, 16 MiB result file and eight-second wall limit.
Resource limits are not a filesystem/network sandbox. Linux is the supported tested
platform. Parser results cross a strict typed JSON boundary. Normalized data remains
untrusted. A parser failure does not overwrite last success or erase partial evidence.

Published migrations are immutable. The runner verifies applied digests, refuses
unknown/gapped histories and applies additive versions under its transaction and
advisory lock. See the [supported schema pair](../STATUS.md#current-contracts).
Roll forward and provision the [runtime roles](operational-profile.md#runtime-capabilities-and-evidence-allocation).
Do not run an older worker against newer state or silently delete workflow history.
Before deployment, preserve the database/object pair and verify isolated restore.
Bounded [recovery](recovery.md), [lifecycle](lifecycle.md), [GC](garbage-collection.md)
and [SQL purge](retired-record-purge.md) are implemented with separate contracts.
Full-host/PITR recovery, all-copy erasure and complete operational acceptance remain
open; workflow crash/replay tests alone do not establish disaster recovery.
