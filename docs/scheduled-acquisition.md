# Scheduled feed and static HTML acquisition

`collect --config` accepts a regular file of at most 8 MiB and refuses final
symlinks, FIFOs, devices and directories before reading. It also bounds a file
that grows after its initial size check. Parent-directory custody remains an
operator responsibility; ordinary regular-file I/O has no physical deadline.

RSS/Atom is the default. The opt-in [static HTML adapter](static-html-acquisition.md)
uses the same scheduling path with an explicitly versioned extraction contract.

Core schema v5 introduced the private durable schedule. Core v11 adds private
API progress alongside this feed state. See [API acquisition](api-acquisition.md)
and the [supported schema pair](../STATUS.md#current-contracts). Run the explicit
migrations before using the current code. No sources, URLs, network
calls, host timers or model downloads are supplied or enabled by package import.

Provide one canonical private source configuration outside Git. Removing an entry
does not delete or automatically disable its historical source row; explicitly
set `enabled` false when that is the intended operator disposition. Each enabled source may
set `poll_seconds` (60–86400, default 900) independently of its freshness threshold.
A changed interval affects the next completed attempt; it does not override an
already stored due time. URI/profile changes invalidate prior validators and
freshness, and make the resource immediately eligible. Use distinct source IDs
for unrelated logical collections; changing a URI does not delete historical data.

With a scoped `OW_COLLECTOR_DSN` and `OW_EVIDENCE_ROOT` configured privately, invoke:

```sh
osint-workbench collect --config private/sources.json --due-only --max-sources 32
```

This is one tick, suitable for a separately managed external timer. It does not
install or run that timer. It selects unknown/changed resources before already
known due resources and then orders known work by due time/source ID. The cap is
1–128 dispatches per tick, default 32; excess due sources are reported as deferred.
Disabled entries are synchronized without dispatch. Source-level failures produce
bounded per-source results, do not prevent independent attempts, and cause CLI
exit status 1. No URL or raw response header is returned. Empty configuration
remains an unconfigured, zero-dispatch outcome without database access.

An entry is refused on its own if its title or text contains NUL, its text has more
than 1,000,000 characters or its identity more than 4,096. The other entries are
accepted and the run succeeds. `refused_documents` in the result and in
`ow.collection_runs` counts these entries without a reason for each. The run keeps the
raw feed, so their content can be examined. An earlier version of the entry stays
current. A run that fails at a later entry keeps the count. A 304 response counts 0.

An entry without a title is stored with the title `[no title]`. An entry without a
text, or whose description holds only an image, is stored with its title as the text.
An entry with neither, or without an `id` and a link, is refused on its own and counted
in `refused_documents`. A later run stores a new version if the publisher adds the
missing field.

The whole feed fails with `FEED_INVALID_ENTRY` if all its entries lack a title, all
lack a text, all lack an identity, or none of them can be stored. A feed that never
has titles, or that only has headlines, therefore fails, and so does a feed with a
single incomplete entry. See [ADR-0071](adr/0071-feed-entries-and-block-breaks.md).

A very long text with few repeated words or with long runs without a space is accepted,
but its full-text index can be partial. Search then misses some of its words. See
[lexical matching](mcp-read-contract.md#lexical-matching).

A feed that parses but has no entries counts as a success with zero documents. It
clears the last error, and earlier versions stay current. Compare the document
count over time if a source should never be empty. Tracked as ACQ-8 in the
[backlog](implementation-backlog.md).

The configuration is capped at 8 MiB and 1000 unique sources. Each HTTP request
uses the existing 30 s total network deadline and 10 MiB limit; parsing retains
its separate subprocess limits. A tick processes sources sequentially and has
no whole-tick wall-clock deadline. An external supervisor must bound runtime;
killing it can leave partial accepted items and an interrupted attempt. Per-source
session locks prevent overlapping acceptance across current collectors, but they
are not a global per-host quota or a distributed execution-termination guarantee.

A competing collector reports `busy` before a request or collection-run row is
created. It is not a recorded successful or failed run; the caller must retain
that returned outcome if it needs an invocation audit. An admitted successful
replay does record a run, while retaining the same item, snapshot and job. The
[bounded process receipt](testing/collector-process-replay-2026-12-29.md) checks
these outcomes with independent CLI processes and native SQL/CAS oracles for one
synthetic source. It does not establish a global scheduler, crash recovery or
network/provider acceptance. No automatic retry follows from `busy`; select a
later bounded tick without bypassing a stored publisher wait.

After an interrupted write, distinguish an
[abandoned staging file](garbage-collection.md#abandoned-staging-files) from
an object already promoted to its hash name. Preserve the staging journal.
A promoted object can remain unreferenced until a later replay. Leave it to
the normal age and reachability checks in a fresh GC plan. The
[interruption tests](testing/acquisition-interruptions-2026-12-31.md)
check both states, the original run outcome and the new replay ID.

A due attempt durably reserves its next eligible time before dispatch. Consecutive
failed or unconfirmed attempts use `min(86400, poll_seconds * 2^n)` seconds, where
`n` is the previous failure count; success resets the counter and schedules the
next poll after completion. Restart does not reset a committed delay. The next admitted
collector marks abandoned running receipts interrupted. There is no automatic
sleep/retry loop. `collect` without `--due-only` explicitly bypasses due times and
makes an unconditional request, while retaining the same source exclusion lock.
A successful manual refresh resets scheduling to the configured poll interval.
A failed manual refresh preserves any later previously stored due time.
`--max-sources` applies only to `--due-only`; an explicit cap supplied to manual
collection is rejected rather than silently ignored.

## Server-requested retry delays

Final HTTP 429/503 failures may extend the per-source schedule using one
`Retry-After` field. ASCII nonnegative delay-seconds and the three HTTP-date
formats (IMF-fixdate, RFC850, asctime) are supported. The input is bounded at
128 bytes, and duplicate, combined or malformed fields produce
`INVALID_RETRY_AFTER` with ordinary local backoff. Error bodies and raw retry
fields are not retained, returned or logged. Hints on other status codes and
redirect responses are outside this profile; existing redirect handling remains.

The failure transaction uses the database UTC clock and stores the greatest of
its existing reservation, local backoff and the validated hint. Delta seconds
start at failure persistence, conservatively later than response receipt.
HTTP-date remains absolute UTC; the untrusted origin `Date` header is not a clock.
The rolling RFC850 two-digit century interpretation uses application UTC,
including the full instant at the 50-year boundary; clock correctness remains
an assumption.
Workers do not sleep or retry within the tick. Independent due sources can proceed.

A hint can extend eligibility by at most 604800 s (seven days) from persistence.
A longer valid request is capped and reported as `SOURCE_RETRY_AFTER_CAPPED`.
This protects source availability against unbounded remote deferral and **does
not fully honour a larger requested minimum**. It is an explicit local policy,
not a claim of complete HTTP conformance. Zero, past or shorter hints cannot
shorten ordinary backoff or an existing later reservation.

The failed run, source error and deadline commit together. A persistence failure
reports `COLLECTION_STATE_PERSIST_FAILED`; only the earlier local reservation can
then be relied on. A kill between response receipt and that commit can also lose
uncommitted server advice. The next collector reconciles the running receipt as
interrupted; it cannot reconstruct a lost header. Committed advice survives a
collector restart, but restore deliberately clears schedules and disables sources.
Manual refresh, resource identity changes and explicit restore/re-enablement are
operator overrides; this is not a host-wide rate limit or provider quota.
See [ADR-0029](adr/0029-bounded-retry-after-scheduling.md).

Validators are restricted to bounded printable entity tags and canonical IMF-fixdate
Last-Modified values. Unsupported or ambiguous fields fail closed. Entity tags take
precedence. Redirects never receive the configured URI's validators; redirected
responses cannot populate its validator cache. A 304 requires a conditional request
and verified prior raw evidence. It records a successful HTTP-304 run with that
same raw hash and zero new documents. This confirms representation validation,
not correctness of the source or a new acquisition timestamp for historical items.

A partial run never advances validators. It may retain already accepted items.
After any failed or unconfirmed attempt, the next admitted request omits both
validators and requires a full response; an unsolicited 304 fails. This prevents
an origin returning to the previous representation from validating its cached raw
body while leaving partially accepted newer item heads unreconciled. Successful
full acceptance resets this dirty state; prior validators remain private retained
metadata until then, not permission to skip reconciliation.

Under the per-source collector lock, accepting a full representation explicitly
updates the head of each present, non-suppressed item, even when its immutable
document version already exists. A source observed as A, then B, then exactly A
therefore serves A again without duplicating its document or outbox event. Generic
`ingest` replay retains its separate non-rewinding contract. Items absent from a
feed are not deleted or retired: RSS/Atom feeds can be sliding windows. Partial
acceptance remains visible and is recorded as partial/failure until a later full
attempt completes; this is not an atomic feed replacement or proof of source
truth. See [ADR-0024](adr/0024-observed-source-reconciliation.md).

A feed body is a container. When it changes, an item whose identity recomputed
inside its current head's container equals that head is unchanged: the head is
kept and no snapshot, document or outbox job is created. A successfully accepted
representation remains referenced by its run even if every item is reused or
suppressed. A failure before an item or final run commit can leave no run-level
body reference; parse failures happen before raw-object publication. This is not
an archive of every HTTP response. Returning to older item content inside a
new container is a change from the current head and is recorded as a new
version. Core v8 grants the collector only the digests needed for this
comparison; see [ADR-0040](adr/0040-feed-item-version-reuse.md).

Within one response, the parser uses the entry `id` or, if absent, its link.
It counts identical admitted copies once, in first occurrence order. Individually
refused entries still count separately and do not claim an identity. If two
admitted entries share an identity but differ in title, text or publication time,
the whole run fails with `FEED_CONFLICTING_IDENTITY` before storing the response
or any item. The previous heads and validators remain in place. Check the source
for reused identifiers. The next due tick requests a full response and can
accept it once the conflict is gone. See the
[decision on repeated entries](adr/0071-feed-entries-and-block-breaks.md#repeated-identities-2026-12-27).

Feed text extraction ends a line at `br` and at the start and end of every block
element of the HTML standard, including table rows and cells. Inline and unknown
elements do not split a word. The obsolete `xmp` and `plaintext` are the exception:
their tags are removed and the words around them stay joined. Extracted text is stored under the label
`feedparser-html/4`.

Feed title, first content and summary fallback omit properly nested, matched
`template`, `iframe` and `object` regions. Self-closed targets are empty. Complete
unmatched target tags are stripped while their contents remain: an unclosed
opener cannot suppress the field's visible tail. A crossed target end cancels
the currently open candidates; already completed inner regions remain omitted.
Comments and attribute values do not create regions; escaped markup remains
literal. Retained original spans go through the ordinary normalizer once, so
reference spellings, inline joining and block breaks stay unchanged. This is a
bounded fragment rule, not browser rendering or a trust assessment; incomplete
tokens retain the existing normalizer behavior. See [ADR-0089](adr/0089-feed-hidden-regions.md).

## Upgrade to new extractor labels

The feed label `feedparser-html/4` replaces `/3` and can reuse unchanged heads
from `/3` and `/2`. The static label remains `static-html/2`, with its existing
`static-html/1` compatibility. No migration or source configuration change is
needed. This feed-only upgrade does not reset a source already using the current
static profile.

1. Stop the collector timer and install the new version.
2. Expect every enabled feed source whose label changes to be due at once. Its
   resource reset clears validators, the raw pointer and any continuation fields;
   the next run requires a full response. `health` and source status show no last
   success until that run succeeds. A 304 after this reset is unsolicited and fails.
3. Run `collect --config private/sources.json --due-only`, with `--max-sources` to
   spread the requests over several ticks. A stored `Retry-After` time is dropped by
   the reset, so wait first if a source asked for a long pause.
4. Items whose text, title and publication date are unchanged keep their document,
   assertions and jobs.
   Items that change get a new version that becomes the head, and one new job each.
   Plan worker time, and remote budget if enrichment is remote. A job that was queued
   for an old version stays queued.
5. The old versions stay stored with their assertions and reviews. Those assertions are
   no longer current, so they leave `list_assertions` and new briefings. Enqueue
   enrichment for the new versions and review the proposals again where needed. Build
   a new retrieval generation if you use semantic search.
6. Start the collector timer again.

Items that a source no longer publishes are not extracted again.

A later valid 304 verifies and references the raw representation already admitted
under the current resource; it does not reparse cached bytes or create new
versions. Changed text, title or publication date creates a version once, while
unchanged heads keep their old evidence labels. Rolling back the binary selects
the old feed label and resets resource state again; changed items may be
re-versioned back to the older extraction. It cannot remove retained raw objects,
snapshots, runs, jobs, assertions or later effects. Respect outstanding publisher
waits on either transition and reconcile derived work explicitly.

Missing local cached evidence causes an unconditional fetch. Corrupt immutable files require explicit investigation;
network re-fetch does not silently overwrite them. A missing prior object must
be recovered with its exact hash before either scheduled or manual refresh can
report success. A different new body does not clear that observed archive gap;
the prior validator/pointer and failure remain for operator recovery.

The state contains potentially sensitive validators, URI/profile fingerprints
and raw-body references. Readers/MCP cannot select it; reader identity validation
also rejects accidental column grants. Checkpoints remain private and include
those references. Restore clears the cache/schedule and disables sources. Exact
core-v4 format-2 checkpoints can adopt the current layout with an empty schedule
and unknown historical HTTP status, subject to the supported core/profile pair
and all policy/hash/target checks in [recovery](recovery.md).
Core-v3/format-1 adoption remains unavailable.

Remaining acquisition work includes redirect-response retry advice, shared-host rate limits,
jitter, provider-specific cursors and watermarks, compressed responses, article
selection beyond [bounded static HTML](static-html-acquisition.md) and additional formats. Real
public-DNS/public-PKI interoperability, production timer cadence and larger-corpus operation
need separate evidence. Synthetic installed-service/timer results are recorded
separately in the collector deployment receipt. See ADR-0023 and the implementation backlog.

The native acceptance suite also routes a disposable local HTTP server through
the real socket/framing/parser/database path. Fixture routing does not establish
public DNS, TLS or address-policy interoperability.

CLI acquisition requires the dedicated collector identity after core migration 6.
The startup check rejects broadened or missing application privileges before
creating an evidence store or dispatching HTTP. `OW_WRITER_DSN` remains for trusted
import/worker code; it is not a collection fallback. An empty source list still
returns `unconfigured` without connecting. See [ADR-0027](adr/0027-collector-database-authority.md).

## Transport trust and resolver limits

Transport failures use the installed HTTP library's documented exception families
and return bounded `SOURCE_UNAVAILABLE`/deadline errors. An explicit URL port zero
is invalid; only configured/default ports 80 and 443 are admitted. HTTPS retains
the original origin for hostname verification, SNI and HTTP Host while TCP uses
a validated numeric DNS answer. Certificate verification remains enabled. Requests
ask for identity encoding; a compressed response is refused
(`UNSUPPORTED_CONTENT_ENCODING`).

URL admission refuses ambiguous numeric host spellings with `INVALID_SOURCE_URL`
before resolution or request dispatch, including on redirect targets. Standard
IPv4 and bracketed IPv6 literals remain subject to the same resolved-address
exclusions. Other hosts made entirely of decimal or `0x`-prefixed hexadecimal
labels are reserved: integer, short, octal, mixed-base and leading-zero IPv4 forms
are refused. This includes zero-digit `0x` labels, numeric names with a trailing
dot, out-of-range components and more than four numeric labels. Bare `0x` forms
are an explicit conservative reservation, irrespective of local parser acceptance.
A DNS name
consisting entirely of these labels is therefore refused without asking DNS or
libc how to interpret it. This is a conservative naming rule, not evidence that
the earlier accepted spellings bypassed destination filtering.

Named DNS authorities such as `123.fixture.invalid`, `0x.fixture.invalid` and
`named.123`, including their trailing-dot forms, retain existing IDNA handling.
The validator does not rewrite a host or URI; original HTTP authority and TLS
verification remain separate from the validated numeric TCP pin. The same URL
policy applies to API and OAuth endpoint declarations. No private-address or
numeric-spelling override is offered.

Existing private configurations using a refused spelling must explicitly select
a reviewed canonical literal or DNS name. They fail closed before dispatch; no
URI is silently converted. Changing a resource/endpoint follows the existing
[identity and continuation reset contract](api-acquisition.md#upgrade-an-existing-api-schedule).
Reconcile progress and any outstanding server delay before enabling a corrected
endpoint: its identity change can clear stored due time, so respect the publisher's
wait operationally. Accepted history is preserved without an evidence rewrite.
A code revert reallows the old syntax but does not remove recorded failed runs or
backoff, and resolved-address checks still apply. No text
extractor label or schema changes with this URL-admission correction.

Resolver IPC uses bounded JSON rather than received pickle data. A result may
contain at most 64 addresses, 64 ASCII characters per address and 4096 packet
bytes. The entire answer must be valid/public; excessive sets fail rather than
being truncated. An owned receiver thread lets the same absolute deadline cover
a complete message, including partial frames. Cleanup terminates/joins the owned
resolver and receiver and reports unconfirmed cleanup explicitly. Startup and up
to three one-second cleanup joins are additional overhead; libc/NSS allocations
before the returned Python result are outside these message limits.

The transport checks every answer before connecting, including on each redirect.
It checks IPv4-mapped IPv6 addresses as IPv4. In addition to Python's address
checks it explicitly blocks shared space (`100.64.0.0/10`), the Azure platform
address `168.63.129.16`, 6to4 relay anycast (`192.88.99.0/24`) and the IPv6
documentation prefix `3fff::/20`.

It also blocks NAT64 (`64:ff9b::/96` and `64:ff9b:1::/48`), 6to4 (`2002::/16`)
and Teredo (`2001::/32`) even when the embedded IPv4 address is public. One
blocked answer rejects the whole set with `DESTINATION_BLOCKED`. This excludes
IPv4-only destinations reached through those DNS64 prefixes on IPv6-only networks.
Keep host egress controls for site-specific routes and translation prefixes.

Native TLS fixtures use ephemeral authored certificates, add their CA only to a
test context, and route TCP only to loopback. They exercise real TLS, framing,
parser and scoped collector state without changing system trust or claiming live
public DNS/CA compatibility, revocation or deployed TLS acceptance. The separate
supervised service fixture uses synthetic HTTP; it must not be relabelled as a
TLS deployment. See [ADR-0030](adr/0030-native-transport-trust-verification.md).

## Bounded local network and configuration checks

The qualified [ACQ-23 matrix](../tests/test_network_privacy.py) keeps URL admission,
spawned resolver IPC, whole-answer public-address policy, numeric lower-backend
pins, redirect checks and native TLS intact. Authored OS/NSS answers and routing
of already validated numeric pins to owned loopback peers are fixture substitutions,
not real DNS/provider or public-PKI qualification. Proxy variables point only to
an owned trap; a successful explicit proxy request is its positive control.

For a valid empty `SourceConfig`, both normal and due-only commands return
`{"status":"unconfigured","sources":0}` before opening a database. The test's
separate configured collection control must establish real collector/store
usability. The CLI helper installs a CPython audit hook around the unchanged
module entry, observing or refusing one exact authored regular-file path. Selecting
that same file must read and dispatch it; it has no special application meaning
when unselected. This does not establish OS confinement or exclude every possible
inventory-discovery path. The [committed qualification](testing/network-privacy-2026-12-29.md#committed-qualification-successor-2026-12-29)
binds `9408ba7f`, including all five matrix cases first in a 79-case selection on
each installed LTS profile. The source command retains four baseline systemd
host-permission failures, and hosted gates remain separate before integration.
Full E09, ACQ-11 Internet/provider and SEC-22 OS/client obligations stay open.
