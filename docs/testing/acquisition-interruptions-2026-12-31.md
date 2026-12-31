# Acquisition interruption and replay on 2026-12-31

All six ACQ-22 cases passed on each installed profile at
`8720cd95829af298f99340e85120744ea9350471`, tree `3bd52e22ff87d128c752784c7a2b2b83c9a100b1`.
[Verify foundation 52948316460](https://github.com/rmednitzer/osint-workbench/actions/runs/52948316460)
ran on the test branch, attempt 1. Fourteen jobs succeeded. Signing and
download verification run on `main` only. This record covers a bounded
[subset of E06](verification-plan.md#e06-crash-consistency-and-restart).

| Ubuntu | CPython | PostgreSQL | Verify job | ACQ-22 | Full pytest result | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| 24.04 | 3.12.3 | 18.7 | [163931548408](https://github.com/rmednitzer/osint-workbench/actions/runs/52948316460/job/163931548408) | 6 passed | 2,705 passed | 545.48 |
| 26.04 | 3.14.4 | 18.7 | [163931578785](https://github.com/rmednitzer/osint-workbench/actions/runs/52948316460/job/163931578785) | 6 passed | 2,705 passed | 528.48 |

The runners used the installed wheel, the retrieval extra, the real parser
and PostgreSQL with pgvector. Both ran pytest with `--require-integration`
and `--import-mode=importlib`. Neither suite had skips, deselections, warnings
or expected failures. The tests used synthetic roles and resets in disposable
databases. The collector received authored RSS through an in-process transport.
The index used a generated ONNX encoder. No production service or data was used.

Outside pytest, the logs include a Node Buffer deprecation, CMake warnings
about absent Git build metadata and the disabled UI, and a local trust
authentication warning from the disposable PostgreSQL image. These checks
do not establish production authentication policy.

## What survived an interruption

The [six cases](../../tests/test_acquisition_interruptions.py) use
[child-local test barriers](../../tests/interruption_process_fixture.py).
For each collector case, a seed run accepts A. A new attempt R1 reads B with
the same item key. R2 then replays B through a new collector. The three IDs
must differ. The table gives R1's durable state after replay.

| Boundary | R1 outcome and accepted count | Additional check |
| --- | --- | --- |
| Kill before linking the raw body into the store | `interrupted`, `COLLECTOR_LOST`, 0 | The staging file was the recorded inode and contained B. A fresh quarantine journal preserved the exact bytes with no remaining files or refusals |
| Kill before committing the item and its job | `interrupted`, `COLLECTOR_LOST`, 0 | Both promoted B objects were unreferenced. The one-hour minimum age kept them out of the GC plan. No apply ran. Replay referenced both |
| Raise a driver exception immediately after one real item commit | `failed`, `COLLECT_BACKEND_FAILURE`, 1 | The accepted version and job survived. Source success still referred to A |
| Kill after the final source and run commit | `succeeded`, 1 | B was already the successful source state before the process died |

The assertions check the dedicated backend and lock release, the set of object
hashes and SQL references, the current head and the exact document and snapshot
citations. A stays readable. R2 succeeds with one item, B becomes current, and
the two accepted versions have one ready job each. Existing job IDs stay fixed.
The test records distinct attempts even when replay reuses accepted work.

The **index case** starts with active G1. The test stops G2 after committing
the first member and vector, before encoding the second document. It kills only
the identified builder. G2 stays `building` and activation returns
`INCOMPATIBLE_GENERATION`. G1 keeps serving the same hybrid citations.
A fresh G3 reaches `ready` with both expected vectors before explicit activation.
Only the generation ID changes in the reference response. G2 remains present.
This does not implement reclamation of abandoned generations (RET-8).

The **outage case** checks a positive lexical read and a legitimate empty result,
then refuses new reader connections at a controlled loopback endpoint. The
installed CLI exits 1 with `BACKEND_UNAVAILABLE`. Restoring forwarding at that
endpoint restores both results with the same reader configuration.

## Reproducible inputs

The [workflow](../../.github/workflows/installed-profile.yml) uses uv 0.14.0
and a digest-pinned PostgreSQL 18 image. Both build jobs ran without a shared
uv cache. The two tested distributions matched the original builds and the
offline, hash-constrained local build. Archive inspection checked all 522
tracked files against Git, the wheel RECORD, and all eight uploaded archives
against their run and digest. The source archive includes the tests. The
application wheel is unchanged from `4e4e8c1c`.

| Input | SHA-256 |
| --- | --- |
| `osint_workbench-0.1.0.dev1-py3-none-any.whl` | `fcaf3bbdeef81b8ccfa76c5a08fbe5bda004b7675b8540b718e54c61dd69b043` |
| `osint_workbench-0.1.0.dev1.tar.gz` | `0d2527ddc87972d6d4e42cdad7e1a47f1f66600b96a27016f88d2156255bd220` |
| `tests/test_acquisition_interruptions.py` | `133a32033e605641535db251456e9563be9f792a73d720ccd07508ebd6bd73f9` |
| `tests/interruption_process_fixture.py` | `c8b6cab12b72feb1729fe7ba95fa92d327c246f66acea8f74c2ab41c1022e44a` |
| `tests/collector_process_fixture.py` | `20a31f169ee1c9865696d8a04e997ce78404db50a9debbfa96c0ad9e00e24ffd` |
| `tests/conftest.py` | `27bc2a7e5b2063c70489cc22fa00bedc4b3ffbd4307f4c81613d50f9c30ca488` |
| `tests/test_retrieval_consistency.py` | `c96bf0e0b1ba65a02b66a2d8511607b878480ee67b1cc5a7aaaa78b49befb8ec` |
| `uv.lock` | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |
| `.github/workflows/installed-profile.yml` | `b17ba78a30dc45809eeffee6b1905d371798a5fe1bee5fbc2ad510ff9ca7be9b` |
| `PostgreSQL 18 with pgvector` | `63e9cea029fb69c2afb405eadc3e39e40d0619028d7745d203c04fd3352d3f2d` |
| `RSS A` | `545ace1265a21ba8701ebf9b2a1f5123cde915b81afc579f06e239424b53ae0a` |
| `RSS B` | `8afa30d00c72772877509a804bd16d0ecde84eedf1052b4e3a9bb361970ce06a` |

The child verifies source digests for the installed collection, evidence,
vector index and local encoder modules and the psycopg 3.3.10 commit
implementation. It also checks the actual caller, the selected operation and
the specific item or transaction. Review those boundaries before renewing
digests. Run the module through the [installed native procedure](../../CONTRIBUTING.md#full-native-integration)
with a disposable database, private store and inference lock. Each profile
intentionally terminates three owned collector children and one builder.

## Earlier trial and scope

[Run 52945003879](https://github.com/rmednitzer/osint-workbench/actions/runs/52945003879)
at `fc2fe4dfe02f78a85e331f3eb43b6fd415b90d39` had one failure and
2,704 passes on each profile. The raw-link test incorrectly compared a count
and a refusal map to zero. The [command](../garbage-collection.md#abandoned-staging-files)
returns `remaining: 0` and `refused: {}` on completion. The corrected test
checks them separately, also requiring a fresh journal, the exact byte count
and zero redundant links removed. No product behavior changed.

The passing run establishes the assertions in these cases. Per-test journals,
attempt IDs and temporary databases stayed on the runners. The workflow retains
build evidence and logs. The per-test journals are outside the uploaded
artifacts. The driver exception models a lost acknowledgement at the API
boundary. The reader outage is separate
from the collector and index kills. Neither cuts an established socket in flight.
Power loss, server crash, simultaneous reindex and ingest, operational recovery
and independent verification of runner teardown remain outside this receipt.
Full E06 remains open. PR and `main` checks qualify their own revisions.
