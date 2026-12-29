# ADR-0085: Bound stdio tool-call rate and actual outstanding backend work

Status: ACCEPTED for the bounded stdio server. Date: 2026-12-29.

## Decision

MCP-2 adds one token bucket and one outstanding-read limit to each server.
The seven read tools, strict input contracts, result-byte limits and SQL/model
deadlines are unchanged. No new transport, principal, credential or permission is
introduced. The existing MCP SDK 2.4.0 remains locked.

Default admission permits 60 tool invocations per second with a burst of 60 and
four outstanding backend reads. The operator can choose 1 to 1000 calls per
second and 1 to 32 outstanding reads through the fixed environment variables in
the [read contract](../mcp-read-contract.md#call-admission). These are software
bounds, not a measured operating target. An expensive profile should use lower
values. Multiple server processes do not share their budgets.

The rate budget covers each invocation reaching the tool handler, including an
unknown tool, invalid arguments or a capacity refusal. Monotonic time refills the
bucket continuously to its burst ceiling. Protocol discovery and malformed frames
cannot submit reads. Exhaustion returns the fixed `MCP_RATE_LIMITED` tool error.
Full outstanding capacity returns `MCP_BUSY` before submitting work. There is no
application wait queue and no automatic retry.

An admitted read may still wait in Python's shared executor. A shielded task
retains that read when its caller cancels; the slot is released in the backend
thread's `finally` block, after actual success or failure. The server retains the
task until completion and retrieves abandoned exceptions without logging their
values. A failed submission returns an unused reservation and fences its wrapper
against starting later. Caller cancellation revokes the response, not the
backend's resource use.

## Alternatives and consequences

| Choice | Consequence |
| --- | --- |
| Keep no local admission limit | Rejected: the default executor bounds running threads but can accumulate queued reads, and does not limit call rate |
| Wait on a semaphore | Rejected: creates another wait queue, and releasing on caller cancellation can admit replacement work while the original thread is still running |
| Rate limit only | Rejected: slow reads can accumulate even at an allowed call rate |
| Token bucket plus outstanding-work cap | Selected: permits a finite burst and refuses excess work with fixed, recoverable errors |
| Add a dedicated executor or persistent per-principal scheduler | Deferred: local stdio has no authenticated client principal or cross-process scheduling contract; neither is needed for this bounded admission rule |

These limits do not terminate cancelled work, guarantee fairness, bound an entire
call's duration or protect against an operator starting more processes. MCP-8
remains open. A slow or stuck admitted read continues to occupy capacity until its
existing backend limits stop it or the operator stops the process. No inference
resource is reclaimed by pretending that its caller has gone away.

## Verification and rollback

[Actual stdio cases](../../tests/test_mcp_protocol.py) exercise rate exhaustion,
refill and refusal before backend dispatch. Cancellation with a single slot is
exercised in both supported protocol modes. [Deterministic boundaries](../../tests/test_mcp_admission.py)
cover exact refill, capped bursts, invalid settings, backend and submission failures, and caller
cancellation while work is still queued in an occupied executor. Existing tests
keep the seven-tool inventory, protocol errors, middleware opt-out and result
contracts.

Rollback requires reverting the code and removing the two operator settings.
There is no persisted state, schema change or data conversion. Restart resets the
budget; stopping a client is not proof that its backend work has ended. Keep the
existing backend timeout and process-ownership procedures for uncertain inference.
