# Command and credential reference

This page says what each `osint-workbench` command needs to run. The linked
runbook owns the procedure, effects, limits and recovery. `cli.py` is the
authority: change this page together with any command, credential or default.

## Behaviour shared by all commands

- Configuration comes from environment variables and explicit file arguments.
  The CLI does not read a `.env` file.
- Results are JSON on standard output. `mcp` is the exception: its standard output
  carries protocol frames only.
- Refusals and errors are `{"error": "CODE"}` on standard error. The code is a
  fixed identifier. Backend messages, DSNs and paths are withheld on purpose.
- Every database command checks its own credential variable. No command falls back
  to another one.

| Exit status | Meaning |
| --- | --- |
| 0 | The command completed. Read the JSON before treating it as success: `work-once` and `enrich work-once` also exit 0 after recording a failed job, `enrich work-once` also when it is `blocked`, and `observation record` exits 0 after storing an ineligible observation |
| 1 | An error code was printed, or the printed result itself reports failure: a failed source in `collect`, a failed job in `work` or `enrich work`, an `enrich work` tick that was `blocked`, `health` not ready, `diagnose --check-reader` or `--check-capacity` without a compatible reader, `evaluate local` not completed |
| 2 | `evaluate replay` or `evaluate local` missed the suite's targets. The argument parser also uses 2 for an unknown command or option |

| Common code | First thing to check |
| --- | --- |
| `DATABASE_CONFIGURATION_REQUIRED` | The credential variable for this command is unset |
| `INVALID_CONFIGURATION_OR_INPUT` | An argument or file failed validation, or `OW_EVIDENCE_ROOT` is unset |
| `MODEL_CONFIGURATION_UNAVAILABLE`, `MODEL_CONFIGURATION_INVALID`, `MODEL_CONFIGURATION_TOO_LARGE` | A model manifest cannot be opened, is not a regular file, or exceeds 64 KiB. The error does not name the file |
| `API_CONFIGURATION_UNAVAILABLE`, `API_CONFIGURATION_INVALID`, `API_CONFIGURATION_TOO_LARGE` | The `collect-api` source file is unavailable, not regular or invalid, or exceeds 64 KiB |
| `CLOUD_POLICY_UNAVAILABLE`, `CLOUD_POLICY_INVALID`, `CLOUD_POLICY_TOO_LARGE` | A cloud policy file is unavailable, not regular or invalid, or exceeds 64 KiB |
| `UNSAFE_READER_IDENTITY`, `UNSAFE_COLLECTOR_IDENTITY`, `UNSAFE_WORKER_IDENTITY`, `UNSAFE_REVIEWER_IDENTITY` | The login has the wrong group, an extra group or a broadened grant |
| `WORKER_REGISTRATION_MISSING` | Check the enrichment login, generator kind and execution class in [`ow.worker_kinds`](operational-profile.md#runtime-capabilities-and-evidence-allocation) |
| `LIFECYCLE_BUSY` | A migration, lifecycle change, purge or garbage collection holds the database admission lock |
| `INFERENCE_BUSY`, `INFERENCE_OUTCOME_UNKNOWN` | Another process holds [host-local inference admission](inference-marker-safety.md), or an earlier local request has [no confirmed outcome](local-inference-api.md#ambiguous-outcome-and-explicit-resolution). Enrichment reports either code as `blocked` and claims no job |
| `BACKEND_UNAVAILABLE` | Any unclassified failure, including an unreachable database, missing migration or missing grant. Inspect the database log privately |

## Database credentials

Create one dedicated login per component and grant it exactly the group shown. The
groups are `NOLOGIN` roles created by the [migrations](workflows.md). Do not share a
login between components or combine these groups. The runtime checks refuse
overlapping, owner and administrator identities wherever the table says "only".

| Variable | Login requirement | Commands |
| --- | --- | --- |
| `OW_MIGRATION_DSN` | Schema owner that may create the application roles and, for retrieval, the `vector` extension | `migrate`, `migrate-retrieval` |
| `OW_WRITER_DSN` | `ow_writer` | `import-text`, `observation record`, `chunk enqueue`, `enrich enqueue`, `job`, `index build`, `index activate`, `briefing create`, `cloud-exposure` |
| `OW_COLLECTOR_DSN` | Only `ow_collector` | `collect`, `collect-api` |
| `OW_CHUNK_DSN` | Only `ow_chunk_worker` | `work`, `work-once` |
| `OW_ENRICHMENT_DSN` | Only `ow_local_enricher`, plus an administrator-inserted `ow.worker_kinds` row of class `local` for its exact job kind | `enrich work-once` with a native or local API manifest, `enrich work` |
| `OW_DISPATCH_DSN` | Only `ow_dispatcher`, plus a `worker_kinds` row of class `remote` | `enrich work-once --route` |
| `OW_REVIEWER_DSN` | Only `ow_reviewer` | `review`, `observation accept`, `observation history` |
| `OW_READER_DSN` | Only `ow_reader` | `search`, `status`, `health`, `mcp`, `briefing show`, `advisory`, `diagnose --check-reader`, `diagnose --check-capacity` |
| `OW_LIFECYCLE_DSN` | `ow_lifecycle` | `lifecycle` (all actions) |
| `OW_GC_DSN` | `ow_lifecycle` plus the SELECT grants listed in [garbage collection](garbage-collection.md#authority-and-assumptions) | `gc plan`, `gc apply` |
| `OW_PURGE_DSN` | Only `ow_purger` | `purge plan`, `purge apply`, `purge receipt`, `runs plan`, `runs apply` |
| `OW_RECOVERY_DSN` | For `checkpoint`, an operator able to read every application table. For `restore`, a dedicated target login. [Review and domain records](recovery.md#operator-procedure) require ownership of the affected tables or a superuser | `checkpoint`, `restore` |
| `OW_ACCOUNTING_DSN` | `ow_accounting`, never combined with `ow_writer` or a worker group | `cloud-ledger unsettled`, `cloud-ledger settle` |

An enrichment kind is `document.enrich/GENERATOR_SHA256`. `enrich reconcile
--local-api-manifest FILE` prints the `generator_id` without opening a database, as
long as no unresolved receipt is held. Otherwise it fails with
`LOCAL_API_TERMINATION_EVIDENCE_REQUIRED`, or with `INFERENCE_OWNER_MISMATCH` if
another generator or the native runtime wrote the receipt.
Before polling, `enrich work-once` and `enrich work` require a matching
`worker_kinds` row. A missing or mismatched assignment exits 1 with
`WORKER_REGISTRATION_MISSING` on standard error, even on an empty queue. See
[runtime capabilities](operational-profile.md#runtime-capabilities-and-evidence-allocation).

These commands open no database: `diagnose` without a check option, every
`evaluate` mode, `enrich reconcile`, `staging quarantine`, and `collect` with an empty
source list.

## Evidence store and model variables

| Variable | Used by | Meaning |
| --- | --- | --- |
| `OW_EVIDENCE_ROOT` | Every command in the next section with a store entry | Private content-addressed store. Producers need write access, all others read-only access |
| `OW_EVIDENCE_READ_GID` | `import-text`, `observation record`, `collect`, `collect-api` | Optional numeric group that may read newly created objects. Unset keeps objects private |
| `OW_EVIDENCE_MAX_BYTES` | The same four producers, `restore` for its new store, and `diagnose --check-capacity` to report the budget | Total store budget, default 1 GiB. Use one value for all of them. A store also admits at most 100,000 objects |
| `OW_ENCODER_MANIFEST`, `OW_RERANKER_MANIFEST` | `search`, `status`, `health`, `mcp`, `briefing show` | Optional local model manifests for [hybrid retrieval](local-retrieval.md). Never selected by a client |
| `OW_INFERENCE_LOCK` | Commands that run local inference | Path of the cooperative admission lock. The default is one file per user in `/tmp`, so independent processes of the same user share it |
| `OW_MCP_CALLS_PER_SECOND` | `mcp` | Process-local tool-call token bucket: 1 to 1000, default 60; the same number is the maximum burst |
| `OW_MCP_MAX_INFLIGHT` | `mcp` | Maximum outstanding backend reads, including cancelled work until it exits: 1 to 32, default 4 |

The MCP settings must be ASCII decimal integers of at most four digits. Invalid
values refuse startup with `MCP_CONFIGURATION_INVALID`. See the
[call admission contract](mcp-read-contract.md#call-admission) for refusal and retry.

`diagnose` reports only whether the four read-profile variables are present:
`OW_READER_DSN`, `OW_EVIDENCE_ROOT`, `OW_ENCODER_MANIFEST` and
`OW_RERANKER_MANIFEST`.

## Commands

| Command | Evidence store | Purpose and runbook |
| --- | --- | --- |
| `migrate`, `migrate-retrieval` | None | Apply additive core or [retrieval](local-retrieval.md) SQL |
| `import-text` | Write | [Import one text file](workflows.md#publication-time-on-text-import) as an evidence-bound document |
| `collect` | Write | Collect [RSS/Atom](scheduled-acquisition.md) and [static HTML](static-html-acquisition.md) sources. `--due-only` takes at most 32 due sources unless `--max-sources` (1 to 128) says otherwise |
| `collect-api` | Write | Collect one [JSON API](api-acquisition.md) or [KEV-format](kev-acquisition.md) source. Default one page and 60 s |
| `work`, `work-once` | Read | [Chunk accepted documents](workflows.md). `work` takes 1 to 1000 claims, default 32 |
| `chunk enqueue` | None | Request a [new chunk operation](workflows.md#explicit-chunk-recovery-and-receipts) |
| `job inspect`, `job cancel` | None | Read one job with its events and acknowledgements, or revoke acceptance of its result. Cancelling does not stop running computation or remote cost |
| `job list`, `job requeue`, `job acknowledge` | None | [Repair failed jobs](operational-profile.md#failed-jobs): a bounded listing, a fenced return to the queue, or a record that a failure was handled |
| `index build` | Read | Embed current documents into a new [retrieval generation](local-retrieval.md) |
| `index activate` | None | Make a complete generation current |
| `enrich enqueue` | None | Queue extraction for one document under a [native](local-intelligence.md), [local API](local-inference-api.md) or [cloud](cloud-routes.md) generator |
| `enrich work-once`, `enrich work` | Read | Run queued extraction. `work` accepts only a local API manifest and 1 to 32 claims, default 4. A local worker claims a job only after [its checks](local-inference-api.md#enqueue-and-work) pass |
| `enrich reconcile` | None | Resolve or report an [uncertain local request](inference-marker-safety.md) |
| `review` | None | Accept or reject one [assertion](reviewer-authority.md) |
| `briefing create`, `briefing show` | Read for `show` | Build or read a [cited digest](local-intelligence.md#briefing-coverage) |
| `observation record` | Write | Store one [offline domain observation](domain-observations.md) |
| `observation accept`, `observation history` | Read for `accept` | Accept a reviewed observation or list its history |
| `advisory` | Read | Project one [stored KEV record](kev-advisory-projection.md) |
| `search`, `status`, `mcp` | Read | [Bounded reads](mcp-read-contract.md). `status` prints the same aggregate as the `pipeline_status` tool |
| `health` | Read | [Aggregate readiness](operational-profile.md#aggregate-health) against explicit limits |
| `diagnose` | Names and sizes with `--check-capacity` | [Sanitized runtime report](operational-profile.md#sanitized-runtime-diagnostics) and [capacity report](operational-profile.md#capacity-report) |
| `evaluate replay`, `evaluate compare`, `evaluate local` | None | [Offline ranking diagnostics](local-quality.md). Compare accepts opt-in `--statistics`; its default receipt stays descriptive |
| `lifecycle` | None | [Retention, holds, retirement and policy export](lifecycle.md) |
| `gc plan`, `gc apply` | Read and unlink | Remove [unreferenced objects](garbage-collection.md) from a reviewed plan |
| `staging quarantine` | Unlink staging names | Clear [files left by killed writers](garbage-collection.md#abandoned-staging-files). Needs no database |
| `purge plan`, `purge apply` | None | Delete [retired SQL records](retired-record-purge.md) from a reviewed plan |
| `purge receipt --file PLAN --sha256 DIGEST` | None | [Read one recorded decision](retired-record-purge.md#read-a-purge-receipt) without applying the plan |
| `runs plan`, `runs apply` | None | [Prune old collection runs](lifecycle.md#prune-collection-run-history) after a preview, in bounded steps (`--after`) |
| `checkpoint` | Read | Write a [private checkpoint](recovery.md) with `--file`, or report the use of each [ceiling](recovery.md#ceilings) with `--measure` |
| `restore` | Creates a new root | Restore into an [empty isolated target](recovery.md) |
| `cloud-exposure` | None | Show reserved and settled exposure per [route](cloud-routes.md) |
| `cloud-ledger unsettled`, `cloud-ledger settle` | None | List and [settle](cloud-routes.md#settlement) remote attempts |

Run `osint-workbench --help` for command summaries, then
`osint-workbench COMMAND --help` for its options and nested action summaries.
Every registered subcommand has a one-line description. All help paths exit
without connecting, opening configured application files or running inference.
