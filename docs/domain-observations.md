# Record and review domain snapshots

Use this optional, offline workflow for a normalized snapshot of one target at
one source. A source visit is an **observation**. A separate reviewer can accept
that visit. A later failed or unreviewed visit leaves the last acceptance in
place. Always compare `latest` with `current` before relying on that acceptance.

## Before recording

Use [core 14](adr/0068-domain-observation-history.md). Reserve a dedicated
source ID. The writer needs the normal private `OW_WRITER_DSN` and a writable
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
`removed`. A genuinely empty replacement requires a complete zero-count map
with every prior key explicitly removed. A failed check still fences older
pending decisions. Record a new observation after correcting the source.

## Decide and inspect

In the reviewer session, inspect the target, original document, receipt,
prior acceptance and exact changes. Compare the original file digest with
`evidence_sha256` and verify the marker independently. The
receipt digest binds the operation, source, target, generation, predecessors,
evidence and checks. It is an integrity reference. The reviewer credential
supplies authority.

```sh
osint-workbench observation history --source-id fixture --target-id file
osint-workbench observation accept --source-id fixture --target-id file \
  --operation-id 00000000-0000-4000-8000-000000000001 \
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
