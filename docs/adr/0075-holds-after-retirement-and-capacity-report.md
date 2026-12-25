# ADR-0075: Hold retired records and report usage against the dataset ceilings

Status: ACCEPTED for the reference lifecycle and diagnostics. Date: 2026-12-25.

## Context and alternatives

`lifecycle hold` returned `DOCUMENT_RETIRED` for a retired record, and policy
validation rejected a history with such a hold. There is no unretire. A preservation need
that appeared after retirement therefore had no effect on `purge apply`: the only
protection was that no operator ran it, and an existing plan could still be applied.

`purge`, `checkpoint`, policy export, orphan collection and the evidence store stop at
fixed ceilings. No command reported how close a dataset was to any of them.

| Alternative | Outcome |
| --- | --- |
| No change to holds: tell operators to hold before retirement | Rejected. The need can appear later, and nothing enforces the advice |
| Add an unretire command | Rejected. It would let suppressed content return to readers |
| A second kind of hold in a new table or event action | Rejected. It needs a migration and changes checkpoint and purge inventories, and older releases would still not read the history |
| Accept the existing `hold` event for a retired item that is not purged | Selected. No schema or format change |
| Report usage in `health` | Rejected for now. A ceiling is not a readiness state without an operator threshold |
| Give the diagnostic a login that can count every table | Rejected. It would widen read authority for a report |
| Report what the reader login and the evidence store show, as exact values or bounds | Selected |

## Decision

1. `hold` and `release` work on a retired item. `retention` and `retire` still return
   `DOCUMENT_RETIRED`. A hold changes no visibility: the tombstone stays, so reads,
   search, retrieval, briefings and ingestion behave as before.
2. Policy validation accepts a hold after a retirement. It rejects a hold after a purge of
   the same item. Purge already refused an active hold with `DOCUMENT_HELD`; the refusal is
   now reachable, also for a plan made before the hold. Both commands take the exclusive
   lifecycle lock, so one of them finishes first.
3. A lifecycle command for a document that a purge removed returns `DOCUMENT_PURGED` if a
   lifecycle receipt named that document version. Purge deletes every version and keeps no
   list of them, so another version returns `DOCUMENT_NOT_FOUND`.
4. `diagnose --check-capacity` reports one entry for each ceiling with `limit`, `used`,
   `at_least` and `at_most`. It takes the limits from the constants of the commands. It
   counts with the reader login what that login may read, and reads the names and sizes in
   the evidence store. A value that neither source shows is `unknown`. It sets no
   threshold and no status.
5. Each database count runs in its own session with a statement timeout of 1 s, and no
   count starts after 3 s. A count holds the shared lifecycle lock, so one long session
   made a hold fail with `LIFECYCLE_BUSY`. A missing count lowers a bound, loses no other
   value and is named in `missing_counts`. Briefings are not counted: their view reads
   every document once for each briefing. Object names are read from at most 10,001
   visible snapshots.
6. The store scan accepts the names that a new object accepts, and staging names. It
   reports staging files in their own entry with limit 0.

## Consequences and rollback

- A held record stays in the database and in its evidence objects until the hold is
  released. Releasing it makes a new purge plan necessary.
- A policy file must be exported after a late hold, and the trusted minimum revision
  raised to it. A restore with an earlier policy does not know the hold.
- **Rollback is restricted.** Releases before this change reject any history that holds a
  `hold` event after the retirement of its item, also after the hold is released. Their
  `lifecycle export-policy`, `checkpoint`, `restore` and both purge commands then fail with
  `LIFECYCLE_POLICY_HISTORY_MISMATCH`, for every item. The history is append-only. A
  dataset without such an event works with the earlier release. After the first one,
  repair forward. Removing the report has no effect on stored data.
- Purge still reads the whole dataset, so a record that cannot be purged because of a
  ceiling stays that way (REC-1).
- The row and byte bounds omit what the reader cannot see, collection runs among them. A
  dataset can pass a ceiling while its lower bound is far below it. On a large or busy
  database a count can be missing, so two reports are comparable only if `missing_counts`
  is empty in both.

## Verification and limits

Native PostgreSQL 18 tests retire, hold and then refuse plan and apply, including a plan
made before the hold. Two sessions race a hold against a purge in both orders. Restores of
a checkpoint taken before retirement, after it and reduced to core 11 apply a newer policy
with a late hold. The unchanged validator of the preceding revision rejected an exported
history with a late hold, before and after its release, and accepted the history before the
hold. The capacity tests compare the bounds with a checkpoint of the same data, block and
fail single counts, and place a hold while a report counts.

Measured on synthetic data with one-chunk documents of 1,000 characters on a four-core
test machine that ran other work: the report took 1.5 s at 30,000 documents with 600
briefings and 1.1 to 1.3 s at 120,000 documents, and a hold placed 1 s after its start
succeeded. The retrieval profile was not installed for these runs. [STATUS](../../STATUS.md)
names the hosted runs and the commit that they cover.
