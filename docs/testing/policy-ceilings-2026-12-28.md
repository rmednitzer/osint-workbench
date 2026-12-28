# Lifecycle policy ceilings, 2026-12-28

The installed core 17 wheel at `86e114516efd5e330d439b2b20654721f0cfa935`
captured and restored a policy of exactly 100,000 rows and, separately, a
policy of exactly 33,554,432 encoded bytes. One additional row or byte was
refused. These two limits protect the [policy export](../lifecycle.md#policy-capacity).
Other [checkpoint ceilings](../recovery.md#ceilings) still apply.

## Profile

The runs used CPython 3.12.14 and 3.14.11 on Linux x86-64, Debian 13,
an overlay filesystem, four CPU equivalents and a 16 GiB memory ceiling.
Each used a disposable PostgreSQL 18.7 database with pgvector 1.0.0,
retrieval profile 5, a private evidence store and synthetic inputs. Both
builds produced the same wheel and source archive.

| Input | SHA-256 |
| --- | --- |
| Wheel | `3d0b00b37097163cbce2dd3604efeaa5ceb81f435fd3592e45a31dfd67642400` |
| Source archive | `2d771966955b48b595a47ce75f3d2a91af66037a1253f8ec8a3b007dde41b814` |
| `uv.lock` | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |

## Row boundary

Start with a retired document and a second, retained document. Add 99,995
distinct manual policy items directly in the disposable fixture, without
document bodies. This gives 99,999 policy rows. Apply the reviewed SQL purge
of the retired document. Its receipt uses the final row. Check the receipt,
replay and a fresh recount. Verify refusal of a new logical key and acceptance
of another version of the retained key. Capture the checkpoint, export the
policy, restore into an empty database and absent evidence root, then verify
two retained versions, the original receipt and a new export. The counter,
recount, checkpoint measurement and actual export size agreed.

| Python | Policy bytes | Checkpoint bytes | Capture, s | Policy export, s | Restore, s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.12.14 | 16,102,054 | 16,108,924 | 5.405 | 5.064 | 14.678 |
| 3.14.11 | 16,102,053 | 16,108,926 | 5.939 | 6.337 | 13.551 |

With 100,000 rows **before** a purge, the extra event failed. The document,
job, snapshot, tombstone, revision and existing events were unchanged. A
two-item API page with one slot left committed neither document and kept its
previous cursor. A restore combining one checkpoint item with 100,000
different items from the same dataset at revision zero also failed. It left
the target empty and the evidence directory absent.

## Encoded byte boundary

Keep a purge receipt and a live hold. Add retention events with 2,000
supplementary Unicode characters in each rationale. Adjust the lengths of
new manual item source identifiers to leave exactly 200 encoded bytes.
A 201-byte addition failed. Refused hold, release and retention changes left
the existing hold active. A 200-byte addition succeeded. On both interpreters
the result contained 1,446 policy rows at revision 1,364. Export and restore
succeeded. A fresh export after restore used exactly 33,554,432 bytes.

A separate policy used a shorter UTC timestamp spelling and one additional
source character. Its file was 33,554,428 bytes. Rendering the stored time
in UTC would have taken the policy one byte over the ceiling. The database
refused it before the restore created the evidence directory.

## Limits of the evidence

These were individual boundary checks under concurrent local test load.
Timing used elapsed time around each operation. The row fixture deliberately
has few documents. The runs establish no performance guarantee, memory
budget for the whole restore, power-loss behaviour or operator acceptance.
REC-12 remains open for a representative dataset, target host and agreed
bounds. See [capacity tests](../../tests/test_lifecycle_capacity.py) and
[streamed restore tests](../../tests/test_checkpoint_stream.py) for the
automated regression cases. The full-size probes ran separately.
