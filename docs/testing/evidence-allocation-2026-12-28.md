# Evidence allocation on a local Linux overlay, 2026-12-28

The measured object limit for this synthetic profile was **100,000 objects**.
Two writers started with 99,999 objects and one free slot. Exactly one
distinct write succeeded. The store held 100,000 files and 102,400,000
content bytes. Another new object failed with `EVIDENCE_BUDGET_UNAVAILABLE`.
Reuse of the winner still succeeded. With an empty store and a 1,024-byte
budget, two 1,024-byte writes also admitted exactly one winner. The next
distinct write failed with `EVIDENCE_BUDGET_EXHAUSTED` and reuse succeeded.

This is the measured-profile option for EVD-4. Every new object still takes a
lock and scans the store. A deployment needs a separate operating limit based
on its storage, writer mix, collection window and required headroom.

## Profile and observations

The installed core wheel came from `dc56d69405de83203230848226078d0a014f2c0f`.
It ran on Linux x86-64, Debian 13, an overlay filesystem, four CPU equivalents,
16 GiB memory ceiling and CPython 3.12.14. The operation was
[`EvidenceStore.put`](../../src/osint_workbench/evidence.py) on a private
local store. No database or service participated.

| Existing objects | New median, ms | New range, ms | Reuse median, ms | Reuse range, ms |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 8.90 | 7.74–17.73 | 0.69 | 0.56–1.41 |
| 10,000 | 47.79 | 46.09–63.99 | 0.56 | 0.34–0.89 |
| 50,000 | 239.27 | 214.46–414.59 | 0.77 | 0.39–1.01 |
| 99,999 | 450.23 | 430.68–994.99 | 0.40 | 0.32–0.77 |

All 64 timed calls returned the correct digest and bytes. Each cell covers
eight calls to one store on one machine. Ranges give observed minima and
maxima. The shared host and warm filesystem caches limit generalization.
The data establish neither a latency bound nor a throughput guarantee for
one acquisition page. The earlier audit used a different setup.

## Repeat the measurement

1. Install the exact core wheel in an isolated environment. Create four empty
   stores on private disposable storage with the default 1 GiB budget. For
   each size, write files directly before timing. Use the ASCII string
   `synthetic-N`, starting at zero, padded on the right with dots to 1,024
   bytes. Store under the SHA-256 filename in the first two hex digits'
   directory. Count files and bytes independently.
2. Exclude one warmup pair per store from the summary. Run eight blocks from zero to
   seven. Start at the table row indexed by the block number modulo four,
   wrapping once through all four rows. In even blocks call `put` with the
   new value first. Reverse the order in odd blocks. Reuse `synthetic-0`
   and use `measurement-BLOCK-SIZE` for the distinct value with the same
   padding. Use `perf_counter_ns` around the call, including synchronization.
   Verify the digest and readback after timing. Remove only the new test
   file outside timing to restore that sample's starting count.
3. Compute medians and extrema for each operation and size. Keep failures
   and outliers. Then run the two final-slot races with independent store
   instances, a thread barrier, and distinct 1,024-byte inputs. Verify the
   final inventory, the winner bytes and both refusal codes. Also run the
   [budget and concurrency tests](../../tests/test_store_admission.py).

| Input | SHA-256 |
| --- | --- |
| Wheel | `6bb7e97323cd690ae685298d7e454e13b2288d5d5bc4f7e6ffe57ffaeaac694a` |
| `uv.lock` | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |
| `evidence.py` | `86e4d1d432274115d5087c1c9743e7faf2d0edc7bad12452b4b316494cd44076` |
| Private measurement script | `548854dd71ae085f97c806088c2aaf56e359d8c5f1750df77360b61f852b7518` |
| Private raw record | `f417db8941f283b3a319b7117c61a97af3a04c0350576246d8fd05d66c5f6239` |
