# Bounded collection freshness receipt — 2026-12-30

OPS-12's real-clock and publisher-date matrix passed on installed application
bytes at test commit `1f53dcedb9d21b9b7e763f0aeb2bb7d1999126a8`, parent
`b9c639aa66a4d64dbc1f71f76351e419ac404c0e`. The only code-commit addition is
[`tests/test_collection_freshness.py`](../../tests/test_collection_freshness.py),
SHA-256 `2658980017e51142ffcb7993b207d15621736e033fe7adba5a67c04cafb49b13`.
This is the bounded OPS-12 subset of E05, not full E05 or operational acceptance.

## Exact inputs and selected results

The existing installed wheel is SHA-256
`51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
All 72 installed application source/data files exactly match this test commit.
The lock remains SHA-256
`de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d`.
The change adds tests, with no application, SQL, CI or dependency change. This
receipt binds the code revision above. Its offline, isolated, hash-constrained
build verified all 519 tracked source files plus PKG-INFO against actual Git blobs;
the source archive SHA-256 is
`ad72814410f8f8be0c5cd2111bd61c215d3be5d28dc7c6046914fb9bc2a9b95b`.
The 77-member wheel, its RECORD, METADATA and full licence bytes are unchanged.
A Markdown-only successor still requires exact source/artifact/publication gates
and verified equality of every non-Markdown input before reusing these results.

| Actual installed profile | Selected cases | Fail / error / skip | Pytest | Qualifier capture |
| --- | ---: | --- | ---: | ---: |
| CPython 3.12.14 | 2 passed | 0 / 0 / 0 | 69.81 s | 70.786 s |
| CPython 3.14.4 | 2 passed | 0 / 0 / 0 | 69.68 s | 70.835 s |

Both serial invocations ran exactly these cases, without reported pytest warnings,
xfail/xpass or deselections:

- `test_real_clock_unchanged_collection_stopped_dispatch_failure_and_disabled`
- `test_publisher_dates_preserve_source_policy_and_do_not_supply_collection_time`

A bounded child launcher delegated to the installed, unchanged `pytest.main`
with integration required, importlib import mode, no cache provider and
`--capture=no`. Anonymous stdout/control/JUnit channels and verified no-capture
configuration kept the parent diagnostic filter before private persistence.
Both runs recorded complete control/stream EOF, five fixture-value registrations,
zero credential redactions, exit zero and no process/capture cleanup uncertainty.
Raw-to-sanitized outcome equality is a source-backed RAM-only harness assertion;
unfiltered streams and raw stream hashes are not published as independent proof.

Normal and isolated origin probes selected the expected installed application on
each runtime before and after the cases. Source custody retained the same clean
519-file code revision. Before/after checks retained all 103 locked distributions,
72 application files and 12,758 verified hashed RECORD entries per profile, with
zero record errors. These are exact input checks, not new legal/native-loader
clearance or qualification of another dependency or model.

The profiles used one exclusively owned disposable PostgreSQL 18.7 cluster.
The first session fixture applied the existing core schema; after both profiles,
all 17 published migration digests matched, retrieval remained absent, reader
UPDATE privilege was absent, database/server identity was unchanged and no other
client backend remained. No retrieval model, inference server or provider was used.

## Independent oracles and observed boundaries

| Case | Composed result at the bound test revision |
| --- | --- |
| Unknown and unconfigured | The empty database is unconfigured. An enabled source with no collector attempt remains unknown; aggregate acquisition is manual with zero fresh sources, not a fabricated collector failure. |
| Unchanged collection and stopped dispatch | A real owned HTTP peer supplies an initial nonempty 200 with an ETag. Immediate due-only collection makes no request. No collection is dispatched while independent monotonic and PostgreSQL clocks advance at least 65 seconds, crossing the declared 60-second source policy while staying below the explicit 300-second health limit. No source timestamp, due time or host clock is rewritten. Source state becomes stale and the normal installed health CLI reports HEALTH_SOURCE_STALE/degraded with zero fresh sources. |
| Revalidation and manual reuse | The now-due conditional 304 reuses its ETag and retained raw object, advances actual collection success and restores fresh state. An identical manual full 200 then returns the original IDs/CAS without another job. Manual collection intentionally does not send conditional validators. |
| Failure and disabled state | A real scripted 503 advances last attempt, preserves the latest success and every accepted row/CAS object, and reports SOURCE_HTTP_ERROR/HEALTH_SOURCE_ERROR with retained-success and unmatched-attempt facts, not a fresh flag. Disabling that same source dispatches nothing and preserves clocks; per-source state is disabled and zero enabled sources gives aggregate unconfigured. |
| Publisher dates | RSS with no publication date or an authored malformed date stays null. The declared future Atom date remains exactly 2099-01-01T00:00:00Z; the static HTML adapter ignores its future date metadata and retains null. All four actual collection attempt/success clocks are bracketed by the database clock and are not replaced by article time. |

Raw/text hashes, snapshot/document IDs and job identity follow independently
encoded authored inputs, not collector or reader output. Native document/evidence
reads verify exact title/text, publication value, document/snapshot bindings and raw/text CAS bytes.
The complete owned CAS file/hash and accepted document/head/snapshot/job inventories
remain unchanged across the no-dispatch interval, revalidation/manual reuse,
failed fetch and disablement. There are four temporal HTTP requests and four
publisher-date representations per profile; the immediate due and disabled calls
make no request. This is controlled test dispatch, not a scheduler stop/restart.

The driver-observed minimum free space was 1,878,044,672 bytes, above its
1,610,612,736-byte floor. A later independent pre-cleanup observation was slightly
lower and still above that floor. This is a bounded observation, not a general
capacity, filesystem-quota or operational availability result.

After the selected profiles, root reconciliation found all 81 recorded original
process identities absent, the driver lease released and zero other database
clients. Exact identity-bound cleanup removed only the owned container, volume
and unchanged nonsecret locator; independent checks confirmed their absence.
Logs, JUnit, test outputs, backups and unrelated resources were retained. The
Docker cleanup emitted a deprecated timeout-option warning, which remains in
private evidence; it is separate from the pytest outcomes above.

## Retained bindings and later gates

| Private record | SHA-256 |
| --- | --- |
| Result, CPython 3.12.14 | `341db0d2fe1938d194e0e9619ea9332d1f2eaf4db694ae6f04b52626191e8e0b` |
| Result, CPython 3.14.4 | `0036b12dc0d0ad1e0076d62f3e746251f740afbb8927dbc31e1291a2697cd536` |
| JUnit, CPython 3.12.14 | `5c0ef6e684e55425ea18a55ff9cb17a9c102e167c47c75aa871482f81ca539e7` |
| JUnit, CPython 3.14.4 | `b4536de4751db808c6779e88cdf59b116a59c6cfc469f9f8ecc36d21c1f02d1a` |
| Serial selected completion | `6569cd33fb25e3e6ed4119cb37558011829cdf6483fc3c6fd160a39b62963190` |
| Identity-bound cleanup confirmation | `a276df6e49cd6e51f1626d07032ee91fe6b21087f6430c84feff22b760fc6285` |

These bind private records; unrestricted diagnostics, identifiers, private paths,
credentials and approval records are omitted.

Ruff, formatting, repository and static checks passed at the code revision.
The separate CPython 3.12.14 source command completed with **1,848 passed,
four failed, 31 skipped and 796 deselected** in 168.95 seconds, exit 1.
All four failures are the systemd native-verifier parameter cases: this host's
`systemd-analyze` reports that it cannot create `/run/systemd/` because permission
is denied. A fresh same-host run on unchanged parent `b9c639aa` reproduced all four
case IDs and the same exact error; all 518 parent source inputs were byte-identical.
The source command remains non-green. Its 31 skips explicitly report unavailable
local database integration; the two selected native cases do not replace them.
The dedicated source environment retained all 103 locked distributions and 12,605
hashed RECORD entries before and after the command, with the candidate source
origin verified separately from the installed-wheel profiles.

The first source-check helper attempt failed while saving an inventory report
because its nested output directory was missing; project tests had not started.
That failed attempt is retained. The corrected helper passed both inventory checks
and the static checks above; it did not alter tracked project inputs or installed package bytes.
Earlier harness preparation failures and unavailable first negative-probe streams
also remain recorded privately. No failed trial is relabelled as green.

Source/artifact publication checks and final Markdown revision gates are separate.
Complete hosted suites on both required LTS/Ubuntu profiles, acceptance,
exact-revision build/artifact/privacy/review and fresh main gates remain mandatory
before integration; this dated local receipt is not a hosted-main result.
Credential custody covers the tested driver/child diagnostic path. Unverified:
server diagnostic, crash and swap retention; fixture removal proves no erasure
guarantee.

Full E05 remains open. ACQ-8's empty-after-nonempty/all-refused feed and valid
error/consent HTML behavior is not qualified by these cases. There is no claim of
article recency, factual authority, source independence, semantic success,
deployed scheduler/supervisor acceptance, public DNS/PKI/SSRF/OS confinement,
alert delivery/SLOs or operational recovery. No source/adoption decision or
operating threshold is established by the synthetic source/health policy.
