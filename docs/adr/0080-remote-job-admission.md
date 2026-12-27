# ADR-0080: Commit a remote job claim before the first request write

Status: PROPOSED for the governed compatible route. Date: 2026-12-27.

## Decision

CLD-7 refines [ADR-0042](0042-governed-compatible-cloud-route.md) and the remote
exceptions in [ADR-0069](0069-readiness-before-claim.md) and
[ADR-0074](0074-job-repair.md). A dispatcher may discover an unusable credential,
insufficient budget or an unreachable service after selecting a job. None of
these faults proves a defect in the job. A possible send must retain its
reservation and must never be treated as a connection refusal.

Use the existing claim transaction to hold the selected row and its fence through
admission and TLS. Competing claims skip the locked row. The ledger commits
separately, including the dispatch transition. The first HTTP write checks the
lease and commits the claim before passing any bytes to the TLS stream.
The transaction timeout is bounded by the lease or a tighter server setting.
A cancellation may wait for the row or hit the lock timeout during setup.
The response does not hold the provisional row lock.

| Recorded result | Queue decision |
| --- | --- |
| Denied for `CREDENTIAL_MISSING`, `CREDENTIAL_INVALID`, `CREDENTIAL_UNSAFE`, `CREDENTIAL_UNAVAILABLE` or `BUDGET_EXHAUSTED` | Return `blocked` with the reason prefixed by `REMOTE_` |
| Released after a proven refusal before writing, including DNS, destination policy, TCP, TLS or a deadline before dispatch to the transport | Return `blocked` with `REMOTE_UNAVAILABLE` |
| Other denials, including missing or disallowed classification, sovereignty, disabled route and unresolved earlier attempts | Fail the job terminally |
| A write may have begun, even if a later error looks like a connection refusal | Keep the claim and exposure. Apply the existing response and uncertainty rules |

A blocked result rolls back the claim and its event. A ready job keeps its
attempt count. An expired lease remains expired. A crash before claim commit can
leave a reservation or dispatch row. The independent ledger still prevents replay
until reconciliation. Repair the same route to resume. A changed route definition
has a different job kind. Resolve the old job explicitly before enqueueing work
under new terms. A denied or released ledger row is retained on every invocation.

## Alternatives and limits

Keeping terminal failures spends attempts during outages. A separate probe can
succeed while the real connection fails and cannot reserve a packet-specific
budget. Returning a committed attempt would require changing SQL authority and
recovery. Keeping the lock through the response would delay cancellation further.

The provisional transaction takes an extra connection and can temporarily hold
also the exhausted rows reaped in the same poll. A blocked job can delay later
work indefinitely, including when a single packet exceeds its route cap. Stop
polling, inspect the ledger and repair or cancel that job. No automatic fallback,
retry timer, new endpoint, migration or grant is introduced. To roll back, stop
dispatch, reconcile outstanding exposure and restore the previous worker. It
spends an attempt on these refusals again.

## Verification

`tests/test_cloud.py` checks the actual dispatcher login, an independent observer
at the socket write, contention during connection setup, a real TLS exchange,
route edits and an error after the response starts. `tests/test_cloud_credentials.py`
covers missing managed credentials. These are synthetic endpoints. No external
provider, invoice or operational capacity is qualified.
