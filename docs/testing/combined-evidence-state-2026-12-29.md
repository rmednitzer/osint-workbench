# Bounded combined evidence-state receipt — 2026-12-29

This closes RET-14's authored combination, not the full E11 target. The
[structured receipt](combined-evidence-state-2026-12-29.json) names installed
application source `8941965d`, its exact wheel/lock and the SHA-256 of the new
[test](../../tests/test_combined_evidence_state.py). The application package
bytes match that base; the new test input is separately identified by its bytes.

Four tests passed without skips or warnings on CPython 3.12.14, PostgreSQL 18.7
and pgvector 1.0.0. One composed fixture and three existing intelligence
regressions ran against the actual installed application. The same four-document
corpus was read natively and through 13 successful real stdio MCP calls.

| Authored case | Independently checked state |
| --- | --- |
| Stale report | Exact short body, snapshot/raw/text IDs and quotation context; document/evidence integrity verified; source success two days before the database clock with a one-hour threshold; accepted assertion but snapshot review remains unreviewed |
| Opposing report | Null publisher time and a fresh source; separately accepted and attributed statement opposing the stale report |
| Reprint | Same normalized text as the stale report but a different source/raw container, snapshot, document and assertion context |
| Pending report | Usable intact short evidence and a pending proposal; absent from the combined accepted items, and a pending-only briefing is empty/degraded |

The combined briefing has three cited source IDs, two distinct text hashes and
one uncited selected document, yet `diversity=not_assessed`. Exact assertion,
document/snapshot and existing quotation-context label-binding hashes are
computed without the application's ID helpers. Rank, hash, text length and
counts do not promote review or factual authority. Source timestamps are
correlated through the existing source view; no document freshness is invented.

The existing `FixtureGenerator` supplies authored workflow proposals only.
Acceptance uses the actual separate reviewer fixture credential. This does not
show that a model understands or resolves opposition, that a quotation entails
its labels, or that different source IDs/hashes are independent corroboration.
ENR-2, BRF-2/3/6, INF-4 and full E11 remain open. No new tool, field, ontology,
model, grant, service or operational deployment follows from this receipt.

The JSON contains checked independent oracles, not an unrestricted wire/log
capture. Raw JUnit and command/environment logs remain private. Current-commit
build/full-suite and required hosted LTS gates remain separate qualifications;
this dated receipt is not silently rebound to later inputs.
