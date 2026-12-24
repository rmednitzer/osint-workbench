# ADR-0068: Separate domain observations from accepted state

Status: ACCEPTED for bounded offline snapshots. Date: 2026-12-24.

## Context and alternatives

A document identifies retained content. It cannot identify a visit to that
content. A key made from a pair of state hashes also collapses repeated
transitions. Ordering by insertion time can promote an unreviewed partial
capture. Leaving this to individual domain adapters repeats these hazards.
Changing generic import replay would let an old file rewind a document head.

## Decision

Use an explicit [offline snapshot workflow](../domain-observations.md) for
one source and target at a time. Reuse retained document and evidence identity.
Hash the canonical member map separately. Append a new occurrence for each
new operation, even when the state or the entire input repeats. Require the
producer to name the last observed operation, including a failed check.
Serialize record and acceptance on the same target under lifecycle admission.
An operation replay checks its original inputs before any new effects.

Only a separate reviewer can append an acceptance. Bind its receipt to the
exact occurrence, evidence, previous accepted operation, state, checks and
removals. The latest accepted generation for that target is the current
pointer. Derive it from immutable acceptances to avoid a second mutable copy.
An acceptance also identifies a transition by operation, even for repeated
state pairs. A newer observation fences outstanding decisions. It cannot
silently displace accepted state. Partial coverage, failed source markers
and inconsistent removals stay in history. Require explicit review of loss.

Core 14 adds two tables and scoped views. Keep retrieval 5 and checkpoint
format 2. Adopt exact supported older histories with empty domain tables.
Never infer historical occurrences or approvals from document timestamps.
Include the new records in private checkpoints and logical-key purge.

## Consequences and rollback

Raw observations are ordinary source evidence, including incomplete inputs.
Only the domain view conveys acceptance. Existing search, document heads,
jobs and MCP reads keep their raw semantics. Reserve dedicated source IDs and
only admit content suitable for those readers. Operators control input order
and marker selection. A marker match cannot prove completeness, source
authenticity, legal effect or applicability. No live adapter is enabled.

Stop recording and reviewing to disable the profile. Preserve new receipts
and reconcile later decisions before restoring a compatible pre-upgrade
database, evidence and independent current policy. Never edit migrations or
infer that an old binary can read newer history.

## Verification

Exercise exact A/B/A and repeated transitions, replay after later acceptance,
competing records and reviewers, stale receipts, missing or partial members,
explicit removals, failed markers, rollback, credential separation, retirement,
purge and restore. This addresses part of E02, E06, E20 and E33. Structured
regulatory promotion, publication receipts and semantic acceptance remain open.
