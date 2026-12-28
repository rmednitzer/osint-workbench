# Collection run retention, 2026-12-28

A synthetic check of [REC-10](../adr/0084-retain-run-references.md) at
`7f53a624c39dc25f96e750b11a1a1ff9b51f06e4` used the installed core 17 wheel
on Linux x86-64 with CPython 3.12.14 and 3.14.11. Each run used disposable
PostgreSQL 18.7 with pgvector 1.0.0, retrieval profile 5 and a private store.

| Input | SHA-256 |
| --- | --- |
| Wheel | `88c163e04ddf2e9b9787ffac63b9b47087604f3c857b0cd376a9ca7c4e8fe090` |
| Source archive | `c52901200b729ba4dbd3ef02c9f5155ff97d26d7f8754046e7bd1bbde89581dc` |
| `uv.lock` | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |

## Procedure and results

The local probe inserted 32 completed runs per source, 109 to 140 days old.
Each body occupied 1,024 bytes. Only the runs named the bodies. One extra
file of the same size had no references. All files were 150 days old.

The installed `runs plan --older-than-days 90` command selected 31 rows.
Applying the reviewed cutoff and digest gave the same results on both
interpreters. A second preview selected zero rows.

| Source | Runs before | Runs after | Distinct bodies retained |
| --- | ---: | ---: | ---: |
| New bytes on every run | 32 | 32 | 32 |
| Same bytes on every run | 32 | 1 | 1 |

Pruning removed no files. The reviewed `gc plan --batch` selected only
the extra file. Applying it removed that file and left 33 objects totalling
33,792 bytes. A checkpoint restored into an empty target preserved the exact
33 run identifiers and all 33 bodies byte for byte.

This probes the consequence of the retention rule on a small fixture.
It gives no collection rate, retention period or recovery time guarantee.
