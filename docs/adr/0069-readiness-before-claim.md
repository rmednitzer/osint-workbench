# ADR-0069: Check shared readiness before claiming local enrichment

Status: ACCEPTED for the two local enrichment adapters. Date: 2026-12-24.

## Context and alternatives

A claim raises the attempt count of a job, and a database trigger stops a worker
login from lowering it. The enrichment worker claimed a job first. Only then did
it meet the admission lock, an uncertain-work receipt, the credential and the
server. While a receipt was unresolved or the local API server was down, each
tick failed one job that was never sent. Under the shipped timer that is about
100 jobs an hour, and no command requeues a failed job.

| Alternative | Outcome |
| --- | --- |
| No change. The runbook told operators to stop the timer first | Rejected. The failed ticks are often the first sign of an outage, and the jobs are lost by then |
| A migration that lets a worker return an unsent job | Rejected. It widens the SQL authority of the worker, needs a new core schema with recovery evidence, and writes a claim and a release event every 30 s during an outage |
| Read a due job without claiming it and prepare its prompt first | Rejected. One job that can never be prepared would stay at the head and block the queue |
| Before the claim, check only what no single job can change | Selected |

## Decision

What does not depend on a job is checked before the claim and held for the claimed
job. What depends on the job runs after the claim and within its attempt budget.
This holds for the native and the local API adapter and refines
[ADR-0052](0052-local-inference-chat-api.md) and
[ADR-0063](0063-supervised-local-api-enrichment.md). The core schema stays at 14,
and no role gains a right.

1. The worker asks whether a job is due, which changes nothing. If none is due, it
   reports `idle` and needs neither the lock nor the server. An unresolved receipt
   therefore shows up only when work is due.
2. It requires a readable evidence root that is not empty, because an unmounted
   volume leaves an empty directory. It then enters the `ready()` context of the
   adapter: credential, trust, admission, receipt and server probe. If one of them
   fails, the result is `blocked` with the error code. No job is claimed and the
   tick ends.
3. The claimed job uses the same admission, connection and absolute deadline. The
   claim and the evidence reads count against `timeout_seconds`. The lease of that
   time plus 120 s then outlasts every request, and four jobs at the largest
   timeout fit into the ten-minute limit of the unit. A request with no time left is
   not reserved.
4. After the claim, a refusal that belongs to the job is terminal: invalid or
   oversized input, a denied data class, a missing evidence object, a prompt over
   the context, or an invalid answer. A server or custody fault before the request
   is reserved returns the job to the queue as one of its five attempts. So does
   database or evidence store maintenance that starts after the check.
5. A job left `running` by a killed worker is not claimed while the receipt is
   unresolved. Native reconciliation verifies with the server that the computation
   ended, so the job then runs again as its next attempt. A local API resolution
   is an operator attestation for one request. The job is then claimed once and
   fails with `INFERENCE_OUTCOME_UNKNOWN` without being sent. A second uncertain
   outcome under the same operation ID could not be resolved, because its
   resolution record already exists. A new `--operation-id` requests the work again.
6. `enrich work` reports the code in `blocked` and then exits 1. `enrich work-once`
   prints `{"status": "blocked", "error": "CODE"}` and exits 0, as it does for a
   failed job.

The governed cloud route still claims first. Its rule is open as CLD-7 in the
[backlog](../implementation-backlog.md).

## Consequences and rollback

- An outage no longer raises the failed-job count. Its signs are the failed unit,
  the `blocked` code and a growing number of pending jobs.
- The local API worker requests the model list with its credential before it knows
  the data class of the job. That request carries no job data. The native check adds
  four short tokenizer requests per job.
- A fault between the check and the reservation still costs an attempt. One missing
  evidence object still fails its own job. Jobs that failed under the old order stay
  failed.
- The refusal to repeat a request depends on the private resolution record next to
  the lock. If the record is gone, the job of a killed worker is sent again.

The change affects local enrichment only. To roll back, resolve every receipt and
install the previous version. No stored data changes. An older worker claims first
again, so stop its timer before you stop the inference server.

## Verification

`tests/test_enrichment_admission.py` runs both adapters against PostgreSQL 18, real
HTTP and Unix-socket servers and killed worker processes. It requires unchanged
attempts for each shared fault, a terminal result for each refusal of the job, one
used attempt for a late fault and the decided outcome for a reclaimed job.
`scripts/test_reference_deployment.py` repeats the outage and the unresolved receipt
under the installed unit. This addresses part of E25, E26 and E46. Server-side
termination, real inference servers and model quality stay unproved.
