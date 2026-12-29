# ADR-0087: Bounded evidence readiness before stdio

- Status: ACCEPTED for the bounded stdio server
- Date: 2026-12-29
- Scope: MCP-3; the seven read tools and their existing authority

## Context

The reader login is checked before stdio starts, but an absent or unrelated
evidence root previously appeared usable until an evidence read. MCP also
reported an empty application version, represented unknown tool names as tool
failures, and used Python's space-separated string form for typed database
datetimes outside search. These are protocol and operator-readiness gaps, not
authority for a remote transport, broader reader grants or a full corpus scan.

The current reader can select visible snapshot hashes and the store already
supports bounded, no-follow, read-only object verification. The database lifecycle
lock must precede store admission, as it does for existing evidence reads. A
directory check alone cannot establish that the configured store contains any
object referenced by a populated database. Conversely, no finite sample establishes
complete corpus identity or availability.

## Decision

The actual `serve` entry path calls an explicit `ReadService.require_evidence_ready`
before opening the stdio transport. The low-level `make_server` factory remains
free of startup I/O; test interfaces declare readiness explicitly rather than
being exempted by their type.

In one caller-owned database session, revalidate reader authority and select the
first `ow.visible_snapshots` row ordered by snapshot ID. Retain the database
lifecycle admission while verifying its raw/text pair through the existing
read-only store. Refuse a missing or invalid selected pair; do not skip it to find
a passing alternative. At most two objects are read, each accepting at most
20 MiB. Each read permits one guard byte to detect growth, for a conservative
read bound of 40 MiB plus two bytes. A duplicate raw/text hash may be read twice.
The query can still examine more rows and retains the normal statement timeout.

If no visible snapshot exists, check only admission to the existing store
directory. Open its final component without following a symbolic link. Never
create a root, change permissions, repair data or add a database marker. Parent
directory custody remains the operator's responsibility. The two cases have
deliberately different guarantees:

- A visible selected pair establishes that pair's availability and integrity at
  startup. A partial store containing only it can pass while another read fails.
- No visible pair establishes only directory readiness. It cannot bind an empty
  or wholly hidden corpus to a particular directory.

Every later read retains its existing database visibility, evidence type, size
and digest checks. Startup is not an authorization cache or a certificate of
root identity, corpus completeness or continuing availability. Database connect,
statement and lock waits retain 5 s, 10 s and 5 s bounds; store admission retains
its 5 s wait bound. Filesystem reads and the whole startup sequence have no hard
deadline. MCP-8's whole-call deadline and backend cancellation remain separate.

Startup failures propagate fixed application errors to the existing CLI catch
boundary, which writes one sanitized JSON diagnostic to stderr and exits 1.
The transport has not opened, so stdout contains no protocol frame. Unexpected
database failures become `BACKEND_UNAVAILABLE`, without exception text or bytes.

The server version is the installed application's `__version__`, supplied to the
locked SDK's server constructor. Unknown tool names, after rate admission,
raise its fixed `MCPError(-32602, "Unknown tool")` without data or the supplied
name. Known-tool backend exceptions, including SDK exceptions, remain fixed
`BACKEND_UNAVAILABLE` tool failures. This preserves MCP-2 accounting and recovery.

One shared encoder converts actual aware `datetime` objects to UTC RFC 3339 with
`T` and `Z`, including fractional seconds. It refuses naive datetimes rather than
inventing a timezone. It never interprets or rewrites content strings. Existing
UUID/date fallback strings and already formatted search timestamps are preserved.
Paging uses the same encoder as the final result's byte check.

## Alternatives and consequences

| Alternative | Assessment |
| --- | --- |
| No change | Refused: a missing root can still look ready, and protocol inconsistencies remain |
| Directory check only | Insufficient when visible evidence exists: an unrelated empty directory passes |
| One deterministic pair | Selected: bounded object bytes, existing reader grants and integrity path, reproducible failure without scanning for a passing pair |
| A fixed larger sample | Adds reads but still cannot certify corpus identity; no acceptance requirement justifies a sample size |
| Verify every visible object | Deferred: corpus-dependent startup work and memory/time policy need a separate contract |
| Persist a database/store identity marker | Deferred: requires new schema, provisioning, restore and operator authority; not needed for this bounded readiness claim |

This changes startup behavior for partial stores that lack the selected pair:
they now refuse even when some later pair would be readable. Correct the configured
root or recover the missing evidence rather than bypassing startup. No schema,
grant, dependency, CI, transport or evidence-format change occurs. The seven reads,
SDK tracing opt-out and local call admission remain intact.

## Verification and rollback

[Real stdio regressions](../../tests/test_mcp_protocol.py) cover both supported
protocol modes, version metadata, fixed unknown-tool errors, backend SDK-error
sanitization and recovery. [Serialization boundaries](../../tests/test_mcp_serialization.py)
cover aware and naive datetimes, offset conversion, unmodified quotation strings,
UUIDs and byte-bounded complete-record pagination.

[Startup regressions](../../tests/test_mcp_startup.py) cover the normal CLI with
the actual reader login, typed PostgreSQL timestamps, no-follow roots, missing,
file, FIFO and unrelated roots, corrupt selected bytes and empty visible state.
The partial-store counterexample verifies the narrow positive guarantee. Unit
boundaries assert authority before store access, database-before-store admission,
fixed unexpected failures and unopened transport on refusal.

Rollback is a code revert and process restart. There is no persisted state,
permission or data conversion to undo. A reverted server loses the startup
readiness check, so a successful launch must still not be treated as proof of
evidence availability. Historical receipts remain historical evidence.
