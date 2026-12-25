# Staging and capacity CodeQL dispositions, 2026-12-25

Python analysis `2485787670` at `ff31254bb37f27115bd1b61a9af805c9520029b8` reported alerts
66 to 74, `py/path-injection`, in the code of
[ADR-0073](../adr/0073-staging-file-quarantine.md) and
[ADR-0075](../adr/0075-holds-after-retirement-and-capacity-report.md). The review read the
source of every data flow in the analysis and every caller of the reported code.

| Alerts | Source in the analysis | Reviewed input |
| --- | --- | --- |
| 66 | `OW_EVIDENCE_ROOT`, read by `diagnose --check-capacity` | The operator's own evidence root. The command opens it as a directory without following a link, and shard names match a fixed pattern before use. It reads names and sizes, not content |
| 67 to 74 | The `--journal` argument of `staging quarantine` | The operator names a private directory outside the store. The command refuses a parent that is a link, and an existing journal that another account owns or that is not private |

Names also come back from the journal when an interrupted run resumes. Its digest does not
protect them from somebody who can write to the directory, so each name must match a fixed
pattern. Six authored entries with a path separator, a line break, the name of an evidence
object or a wrong digest were refused.

Disposition: false positives relative to the operator boundary, recorded on each alert.
Only the command line calls this code, and no source, model output or MCP argument selects
either path. The review does not show that every ancestor directory is safe: those stay the
operator's, as in the [first triage](codeql-triage-2026-10-18.md). Reassess if a service or
a remote client can choose one of these paths.

Alert 65, `py/path-injection` in `scripts/test_service_credentials.py`, was dismissed as a
false positive on 2026-12-24. The script runs only on a disposable runner. A check before
its first step refuses links and every directory except the fixed one, and the reported
target is a random directory under `/opt` that it owns.

No query, path or gate was excluded.
