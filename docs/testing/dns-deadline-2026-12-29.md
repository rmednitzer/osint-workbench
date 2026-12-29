# Resolver partial-frame deadline, 2026-12-29

SEC-21 concerns the timing of a test fixture. The production resolver is unchanged.
Its deadline still includes process startup. This local record extends the
[2026-12-24 audit](repository-audit-2026-12-24.md) without rewriting its results.

## Source and environment

The baseline is `e378b535ba069c5f90d16a3bcd320cb39bd98836`. These candidate file
hashes bind the tested fixture and assertions before the documentation commit.

| File | SHA-256 |
| --- | --- |
| [Resolver tests](../../tests/test_dns_policy.py) | `251728738bfcf38eb0fc8dca447980377d63eb7d3ac4b32e8ee08365ee1f77e8` |
| [Spawned fixtures](../../tests/dns_fixture.py) | `e7e08ebaebf33ca886f983f24e761c98522192139bfd79e47c314819134db74b` |

The host was Debian 13, Linux x86-64, with a CPU quota of 400,000 microseconds per
100,000-microsecond period. Load runs used CPython 3.12.14 and affinity to CPUs 0–3.
Each busy worker repeatedly applied a bounded integer recurrence in batches of
10,000 operations. Each worker had a 240-second lifetime bound. The driver allowed
180 seconds for 20 separate pytest invocations and 20 seconds for each invocation.
It stopped and joined every worker, including on failure. No live DNS was used.

## Fixture and checks

The old case started its 0.5-second clock before spawning Python, then required a
marker proving the child had entered. A slow startup could therefore fail that
marker assertion after a valid deadline refusal, without testing a partial frame.

The candidate starts a real child and waits at most ten seconds for a readiness
byte on a separate control pipe. The child writes a length-100 frame header with
only one payload byte before signaling readiness, then remains alive. During the
timed `resolve` call, the test context supplies that already-running process and
data pipe instead of starting another interpreter. The real receiver must time out,
terminate and reap that child, and stop its receive thread.

The required error remains `FETCH_DEADLINE`, the timed budget remains 0.5 seconds,
and the elapsed-time check remains 0.4 to less than 1.25 seconds. The distinct
cold-spawn test still exercises the unmodified end-to-end startup deadline.

## Observed results

All repetitions selected
`tests/test_dns_policy.py::test_partial_ipc_frame_obeys_deadline_and_reaps_child_and_receiver`
with `python -m pytest --import-mode=importlib` and separate temporary directories.

| Input and condition | Observed outcome |
| --- | --- |
| Unchanged baseline, four busy workers on four CPUs | 20 passed, 0 failed |
| Unchanged baseline, eight busy workers on four CPUs | 20 passed, 0 failed |
| Candidate, the same eight-worker load and CPU affinity | 20 consecutive passes, 0 failed |
| Baseline with an injected 0.75-second child-entry delay | Failed because the child-entry marker was absent |
| Candidate with the same child-entry delay | Passed with the separate readiness phase |
| Candidate with `_remaining` forced to return two seconds | Rejected by the unchanged elapsed-time assertion, after about 2.01 seconds |
| Entire DNS-policy module, CPython 3.12.14 | 38 passed, 0 skipped |
| Entire DNS-policy module, CPython 3.14.11 | 38 passed, 0 skipped |

The artificial startup delay was applied before the spawned target entered.
The deadline fault was confined to a separate test process. Neither control was
included in application source or the candidate fixture. They check that startup
and IPC timing are distinguished and that an overrun can still fail the test.

## Limits

The original audit failure was not reproduced in either unchanged local load run.
The delayed-entry control demonstrates the scheduling condition explicitly.
The audit VM and its exact workload were not reproduced. These finite runs do not
prove timing on every host, under every scheduler load or with a real resolver.
Full installed/native CI remains a separate requirement for publication review.
