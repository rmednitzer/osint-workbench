# Collector process replay — 2026-12-29

## Scope and inputs

This bounded ACQ-21 receipt uses one authored single-item RSS source and one
logical document key. It exercises separate normal collector CLI processes,
real PostgreSQL, the real parser child and content-addressed store. Only the HTTP
stream is authored inside the test child; this is not network, public-PKI,
provider or operational service acceptance. Full E02 remains NOT RUN.

The retained installed application is from commit
`8941965d9af4ccd26644694dd997c0a49af9983b`, tree
`8f077977cab5558f97dc6c9cc5bfd9732887bd11`. Its wheel SHA-256 is
`51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
All installed package, metadata and licence bytes and all 103 active dependency
versions were rechecked against the saved exact-lock receipt. Application
production files are unchanged by this test/documentation increment. The test
inputs are independently bound below; final committed builds and required LTS
gates remain separate evidence.

| Input | SHA-256 |
| --- | --- |
| `uv.lock` | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |
| `tests/collector_process_fixture.py` | `20a31f169ee1c9865696d8a04e997ce78404db50a9debbfa96c0ad9e00e24ffd` |
| `tests/test_collector_process_replay.py` | `a3bef3b73670724b6868a109e0bb2878fd19993f7ca9c8545985c5865911f626` |

Observed runtime: CPython 3.12.14, PostgreSQL 18.7 and pgvector 1.0.0, core 17,
retrieval profile 6. Normal and isolated imports resolved to the retained wheel;
each child independently reported the same application and parser origin. No
environment was synchronized or installed, and no source path masked the wheel.

## Controlled sequence and independent oracles

Five separate CLI processes use `collect --config` with the existing collector
login and a shared private evidence root:

1. A pauses at the authored transport after the source lock and running row are
   committed. A separate native session cannot acquire that source lock and sees
   exactly one running row with zero accepted documents.
2. A competing A process returns `busy`, performs no transport request and
   produces no invented durable run.
3. Release the first A, then replay A in a new process.
4. Collect changed bytes B for the same key, then replay identical B in another
   process.

The test calculates expected raw/text SHA-256 and snapshot/document IDs from the
declared JSON encoding without calling production identity helpers. Native SQL
checks the entire fixture's source, snapshot, document, head, job and run counts,
then every exact lineage, payload, outcome and raw-body reference. Independent
file reads compare every accepted raw/text object with its authored bytes and
digest. Normal reader calls verify that A remains readable, B is current and the
old-only search term is no longer active.

| Observed result | Count |
| --- | --- |
| Distinct CLI processes, all exited cleanly | 5 |
| Successful accepted runs | 4 |
| Busy rejection, no transport and no durable run | 1 |
| Refused or lost child outcomes | 0 |
| Retained snapshots / documents | 2 / 2 |
| Current head / document-accepted jobs | 1 / 2 |
| Exact raw/text CAS objects | 4 |

| Version | Raw SHA-256 | Normalized text SHA-256 |
| --- | --- | --- |
| A | `61716b9f08bd7c70c848e7cf7c9c73094e2b7ef8b76ef20202080d57bf7f0946` | `8fde53bbf81c631d9dbc973f186e8f62423606b8a54d7113d61e13a161f4f506` |
| B | `59f371eed70235bc8f7ebee78eb9e9273b0b55c23bf948c3a4761e9ff9e72c0c` | `fd6edecde498b4e3a1ac63d6d08636153a4d568f42950d85dafd50e13d6f48af` |

The source lock is available after every child has exited. Pipe barriers and
process waits are bounded, and failure cleanup releases only owned controls and
reaps owned children. Busy is a distinct expected process outcome, not a failed
or successful collection run. Each success is still a recorded run even when its
item is immutable replay; it creates no extra snapshot, document or job.

## Executed checks and limits

The new composed case passed in the retained installed environment. A targeted
run with that case, the source-reconciliation file, the generic replay/version
case and the existing thread-exclusion case passed **8 tests, zero skips or
warnings, in 14.13 seconds**. The first, narrower pre-strengthening case also
passed; these overlapping runs are not additive evidence.

The corpus is deliberately single-item: a multi-item feed container can have
several normalized snapshots for one raw digest. This receipt does not change
that identity contract or qualify every adapter, an unrestricted import race,
crash/acknowledgement-loss boundaries, interrupted index refresh, live source
access or model quality. ACQ-22 and other scenario owners retain those gaps.
The retained wheel result is not a claim that a future test commit has passed
all required build, installed LTS or hosted checks.

No production behavior, SQL, grant, secret, CI, dependency or service changed.
Reverting this increment removes the tests and documentation only. Runtime
collector busy/replay/version behavior and any acquired evidence, runs or jobs
remain; the fixture's temporary data never authorizes operational cleanup.
