# Record and review domain snapshots

Use this optional, offline workflow for a normalized snapshot of one target at
one source. A source visit is an **observation**. A separate reviewer can accept
that visit. A later failed or unreviewed visit leaves the last acceptance in
place. Always compare `latest` with `current` before relying on that acceptance.

## Before recording

Use [core 14](adr/0068-domain-observation-history.md) or later; apply pending
migrations with `osint-workbench migrate` and `OW_MIGRATION_DSN`. Reserve a
dedicated source ID. The writer needs the normal private `OW_WRITER_DSN` and a writable
`OW_EVIDENCE_ROOT`. Separately provision the
[reviewer](reviewer-authority.md) with `OW_REVIEWER_DSN` and read-only access
to matching evidence. Never share credentials. Provision any shared filesystem
access explicitly. Read access to a store can expose other evidence on disk.

Use only material permitted in normal source search and processing. The raw
snapshot becomes a document, including when a check reports incomplete input
or a failed marker. The generic document head and its job have **no domain
acceptance authority**. No new MCP tool, remote request or scheduled task runs.

## Input and ordering

Save a UTF-8 snapshot such as this synthetic example in `observation.json`.

```json
{
  "format": "domain-snapshot/1",
  "canary": "fixture-v1",
  "complete": true,
  "member_count": 1,
  "members": {"section-1": "Initial text"},
  "removed": []
}
```

Use a stable source and target ID. IDs, member keys and the source marker use
1–96 ASCII letters, digits, underscores or hyphens, beginning with a letter
or digit. The file limit is 256 KiB. Supply up to 1,024 unique members with
nonblank text up to 16,384 characters each and up to 1,024 distinct removed
keys. Unknown fields, duplicate keys and malformed inputs fail before ingestion.

Use a marker independently known from the source contract. A successful
comparison only checks that marker. Verify source authenticity, coverage,
dates and interpretation separately. The producer owns capture order.
Allocate one fresh operation UUID for each actual observation. Keep it with
the exact bytes, predecessor and expected marker for retries.

```sh
osint-workbench observation record --source-id fixture --target-id file \
  --file observation.json --after first --canary fixture-v1 \
  --operation-id 00000000-0000-4000-8000-000000000001
```

For later visits, supply the last **observed** UUID to `--after`, even if that
visit failed its checks. After a conflict, reconcile the source order before
recording. Do not relabel an old capture as fresh. If the commit outcome is
unknown, retry with the identical operation inputs. A replay returns the
historical receipt without recording another visit or moving either head.

| Outcome | Meaning |
| --- | --- |
| `eligible` | Ready for independent review |
| `canary_failed` | Marker differs from the operator's expectation |
| `incomplete` | Coverage is partial or the declared count differs |
| `removal_mismatch` | Removed keys differ from the exact loss since the last acceptance |

An omitted member never authorizes its removal. Declare every lost key in
`removed`. `record` exits 0 whenever it stores the visit, including
`canary_failed`, `incomplete` and `removal_mismatch`, so automation must check
`outcome`. A genuinely empty replacement requires a complete zero-count map
with every prior key explicitly removed. A failed check still fences older
pending decisions. Record a new observation after correcting the source.

## Decide and inspect

The `observation` commands do not print snapshot content, and the reviewer login
cannot read documents. Inspect the stored snapshot files instead. Each is the exact submitted
JSON at `$OW_EVIDENCE_ROOT/<first two hex characters>/<sha256>`.

Run the reviewer session with `OW_REVIEWER_DSN`, `OW_EVIDENCE_ROOT` and `jq`. It
needs read access to the evidence files. Objects are private to the writer's OS
account unless shared read access was provisioned and `OW_EVIDENCE_READ_GID` was set
for `record` when they were written; see the
[shared worker profile](deployment.md#optional-shared-worker-and-health-profile).
Work in a private directory: the output is untrusted evidence content.

Set `OPERATION` to the UUID under review and run these commands in Bash.

```bash
OPERATION=00000000-0000-4000-8000-000000000001
osint-workbench observation history --source-id fixture --target-id file \
  --limit 100 > history.json
row() { jq -r --arg id "$1" --arg key "$2" \
  '.observations[] | select(.operation_id == $id) | .[$key]' history*.json; }
object() { printf '%s/%s/%s' "$OW_EVIDENCE_ROOT" "${1:0:2}" "$1"; }

jq -r .latest history.json
row "$OPERATION" outcome
row "$OPERATION" removed_count
candidate=$(row "$OPERATION" evidence_sha256)
new=$(object "$candidate")
printf '%s  %s\n' "$candidate" "$new" | sha256sum --check
jq -r .canary "$new"
prior=$(row "$OPERATION" previous_accepted)
if [ "$prior" = null ]; then
  jq -S .members "$new"
else
  previous=$(row "$prior" evidence_sha256)
  old=$(object "$previous")
  printf '%s  %s\n' "$previous" "$old" | sha256sum --check
  diff <(jq -S .members "$old") <(jq -S .members "$new")
  jq .removed "$new"
fi
REVIEWED_RECEIPT_SHA256=$(row "$OPERATION" receipt_sha256)
```

Before accepting, check that:

- `.latest` equals `OPERATION` and the outcome is `eligible`;
- every `sha256sum` check reports `OK` (one for an initial visit, otherwise two),
  and the candidate digest matches the original file that the producer holds;
- the marker matches what you know independently from the source contract;
- the member differences and removed keys are what the source really changed.

`diff` exits 1 when the members differ. If a row is not among the newest 100, its
values print empty, a checksum fails and the comparison is meaningless. Save older
pages as further `history*.json` files (`--before` set to `next_before`, output to
`history-2.json`, for example), then repeat the commands from `jq -r .latest`.
Start each review in a fresh directory. The receipt
digest binds the operation, source, target, generation, predecessors, evidence and
checks. It is an integrity reference. The reviewer credential supplies authority.
Then accept the reviewed receipt.

```sh
osint-workbench observation accept --source-id fixture --target-id file \
  --operation-id "$OPERATION" \
  --canary fixture-v1 --receipt-sha256 "$REVIEWED_RECEIPT_SHA256"
```

Add `--confirm-removals` only after verifying a specific loss. Acceptance
rechecks the stored evidence, latest observation and accepted predecessor
under the target lock. Failure leaves prior decisions intact. Replay confirms
an earlier decision, even if superseded. It never makes it current again.

History lists newest first. Follow `next_before` with `--before` and use
`--limit` from 1 to 100. The current UUID, document and generation are
independent of the requested page. A null current means no visible acceptance.
Accepted visits report `initial`, `changed` or `unchanged` relative to the
previous accepted member map. Repeated A/B/A/B transitions have different
operation IDs. A matching state hash alone cannot identify a visit.

## Error codes

A refused command prints `{"error": CODE}` and exits 1.

| Code | Meaning and response |
| --- | --- |
| `INVALID_DOMAIN_SNAPSHOT` | The file is missing, unreadable, not a regular file, over 256 KiB or not a valid snapshot |
| `STALE_OBSERVATION` | `--after` is not the last observed UUID, or a newer visit or acceptance superseded the candidate. Reconcile source order, then record a new observation |
| `OBSERVATION_CONFLICT` | The operation UUID was already used with other inputs. Replay with the identical inputs |
| `OBSERVATION_NOT_FOUND` | No visible observation with this UUID for this source and target, for example after retirement |
| `OBSERVATION_RECEIPT_MISMATCH` | The receipt digest or `--canary` differs from the recorded visit, or the stored evidence no longer reproduces it |
| `OBSERVATION_NOT_ELIGIBLE` | The recorded outcome is not `eligible` |
| `OBSERVATION_REMOVAL_DECISION_REQUIRED` | Pass `--confirm-removals` if and only if `removed_count` is above 0 |
| `INVALID_OBSERVATION_PAGE` | `--limit` is outside 1 to 100, or `--before` is not a positive generation |
| `DOCUMENT_RETIRED_OR_EXPIRED` | The target is retired or expired |
| `OBSERVATION_ISOLATION_REQUIRED` | The session is not Read Committed |
| `UNSAFE_REVIEWER_IDENTITY` | `accept` or `history` ran with a login that is not a dedicated reviewer |
| `DATABASE_CONFIGURATION_REQUIRED` | The command's DSN variable is unset or empty |
| `EVIDENCE_UNAVAILABLE` | A stored snapshot is missing or unreadable for this OS account. Check `OW_EVIDENCE_ROOT` and the shared read access |
| `EVIDENCE_INTEGRITY_MISMATCH` | A stored snapshot no longer matches its digest. Do not accept; restore matching evidence |
| `INVALID_CONFIGURATION_OR_INPUT` | A UUID or identifier argument is malformed, or `OW_EVIDENCE_ROOT` is unset |

A checkpoint or restore whose observation chain does not verify reports
`RECOVERY_PROVENANCE_MISMATCH`.

## Recovery and limits

Keep the writer and reviewer separate and use Read Committed for mutations.
The database enforces append-only runtime grants and rejects stale or
ineligible acceptance. The application validates source bytes and semantics.
Trusted producers, reviewers and database owners can misrepresent their inputs.
This workflow provides no legal conclusion or upstream freshness guarantee.

[Retirement](lifecycle.md) hides the whole target. [SQL purge](retired-record-purge.md)
includes its observations and acceptances. Preserve [checkpoint and policy
pairs](recovery.md) before upgrading. Stop both commands to disable the workflow.
Reverting code alone cannot downgrade a migrated database.
