# Bounded authenticated API acquisition

Acquisition supports the explicit `bounded-json-pages/1` contract and the
[`cisa-kev/1` catalogue mapping](kev-acquisition.md), not a generic provider SDK
or a Janes integration. The current core schema, retrieval profile and checkpoint
format are listed in [STATUS](../STATUS.md#current-contracts). Run the packaged
migration before acquisition.
There are no bundled endpoints, credentials or enabled sources. An opt-in
[single-source service/timer](deployment.md#scheduled-api-profile) is available.
No operational deployment or provider subscription is implied.

## Admission and authority

The qualified [local network/privacy matrix](../tests/test_network_privacy.py)
checks the shared JSON pool with one authored successful HTTPS GET while a
positively observed proxy trap is armed. It preserves native origin/SNI/Host and
numeric pinning; API redirects remain refused rather than following feed hops.
A separate instrumented normal `collect-api` control uses a valid disabled
`ApiSource` with auth `none`, real collector validation and its source lock. It
must perform no source dispatch, named sentinel read or new run/document/CAS
admission. The expected disable SQL is allowed. `{}` is invalid API configuration,
not an empty source-list contract. The [committed receipt](testing/network-privacy-2026-12-29.md#committed-qualification-successor-2026-12-29)
binds `9408ba7f` and 79 selected matrix/DNS/TLS/API passes on each installed LTS
profile. It preserves the four source-only systemd host failures and separate
hosted gates; no new OAuth/provider qualification follows.

An operator supplies one private `ApiSource` JSON object outside Git. The endpoint
must use HTTPS, contain no configured query string or credentials, and pass the
existing [public-destination and numeric-host validation](scheduled-acquisition.md#transport-trust-and-resolver-limits).
Ambiguous numeric endpoint spellings are refused before dispatch, without a DNS
classification or silent URI conversion. The worker pins validated addresses while
preserving TLS identity. Data acquisition makes GET requests and refuses every redirect. The optional
[OAuth client-credentials mode](oauth-acquisition.md) makes one explicit bounded
token POST before the resource GET; it cannot select a provider search POST.
The provider cannot select another destination through its response: the only
continuation is a bounded opaque value encoded into the configured endpoint's
`cursor` query parameter. Cookies, arbitrary authentication headers and SDK retry
behaviour are outside this profile.

The operator must explicitly declare `rights: all-existing-uses-permitted` and
`request_billing: unmetered`. These are attestations, not independently established
licence clearance or billing guarantees. Narrower or unknown rights and metered
requests fail configuration validation. Existing readers, retrieval, enrichment,
cloud release policies and exports cannot enforce per-source licence isolation.
Do not ingest licensed material whose permitted uses are narrower than this
instance's existing consumers. Separate rights-domain instances/storage remain a
future design, not an implemented restriction on downstream use.

The application does not read `robots.txt` or other reservation signals. Checking
them is part of the operator declaration.

Use distinct source IDs for unrelated collections. A source ID shares the existing
feed/API schedule, acquisition exclusion lock and history. Do not use feed and API
commands concurrently as competing configurations for one source ID.

The continuation identity covers the validated source object except
`poll_seconds` and `freshness_seconds`. Changing these two scheduling controls
preserves the cursor, cycle history, validators, failure count and stored due time,
including a server `Retry-After`. The freshness threshold takes effect on the next
enabled tick; the poll interval is used when reserving subsequent attempts. An
interval edit does not bring an already reserved attempt forward.

Changing another field, other than disabling and re-enabling an otherwise
unchanged source, discards continuation, cycle history, freshness and stored due
time. The source is then due immediately. Endpoint, adapter, credential reference,
authentication context and policy declarations remain part of the identity.
Accepted historical data is not deleted.

### Upgrade an existing API schedule

Older code stored a hash of the entire serialized source. Deploy this change with
the private configuration unchanged, then run one normal tick for each enabled
API source **before editing either interval**. If both stored hash columns match
that exact legacy serialization, the tick replaces only those hashes with the new
continuation identity. An unchanged `not_due` tick also performs this qualification
without credential resolution or HTTP dispatch. A due tick can collect normally.
Disabled ticks leave private continuation state untouched; qualify an unchanged
source after re-enabling it and before editing its intervals.

An old digest cannot recover the earlier configuration. If either stored hash is
missing, mixed, unrecognized or differs from the current legacy serialization,
the collector conservatively resets the cycle and due time. Changing an interval
before the first upgraded tick therefore cannot preserve an old cycle safely.
`--restart` deliberately takes the reset path even for an exact legacy match.
No schema migration, credential rotation or serialization change is involved.

An older binary does not recognize the new continuation identity and will reset
it on its next enabled tick, potentially overriding retained backoff. Stop the
timer/service and reconcile progress and server delay before rolling back; do not
rewrite private hashes to manufacture compatibility. Accepted history remains.

## Configuration and command

The configuration file is limited to 64 KiB and must be a regular file without a
final symlink. File refusals report `API_CONFIGURATION_UNAVAILABLE` (missing,
unreadable or symlink), `API_CONFIGURATION_TOO_LARGE` and
`API_CONFIGURATION_INVALID` (not a regular file or invalid content).

The following endpoint is deliberately non-operational. Replace it only in private
operator configuration with an authorized contract-compatible endpoint.

```json
{
  "source_id": "synthetic-api",
  "endpoint": "https://api.example.invalid/records",
  "enabled": false,
  "adapter": "bounded-json-pages/1",
  "rights": "all-existing-uses-permitted",
  "request_billing": "unmetered",
  "auth": {
    "kind": "bearer",
    "context": "provider-account-v1",
    "credential": {"kind": "systemd", "name": "provider-token"}
  },
  "poll_seconds": 900,
  "freshness_seconds": 86400
}
```

`auth.kind` supports `none`, `bearer`, `api-key` and
[`oauth-client-credentials`](oauth-acquisition.md). Authentication requires a
credential reference and a non-`public` context identifier. The context identifies
the operator's authentication scope/version; it is not a secret. For `api-key`, set
`auth.header` to `X-API-Key` (default) or `apiKey`. Arbitrary destinations, header
names, query credentials, other OAuth flows and interactive sign-in are unsupported.
OAuth additionally requires the private `auth.oauth` object; existing static modes
refuse that object and omit it from serialization. This preserves the exact legacy
encoding used by the upgrade qualification above.

With privately configured `OW_COLLECTOR_DSN` and `OW_EVIDENCE_ROOT`, run:

```sh
osint-workbench collect-api --config private/api-source.json --max-pages 1 --timeout-seconds 60
```

This is one due-aware tick for one source. The page cap is exactly 1; values other than 1 are rejected. The
network/parser/admission deadline is greater than zero and at most 120 s,
default 60 s. Remaining time is checked between documents and before page acceptance,
with SQL statement/lock timeouts. Filesystem durability, database finalization and
failure recording can extend total wall time; this is not a hard process deadline. `--restart` explicitly discards the current private continuation/history, clears
freshness and makes the source due (overriding a server `Retry-After`) before
beginning a new cycle. It preserves accepted historical documents and may refetch
already observed records. Use it only after reconciling an expired or repeated
cursor (`API_CURSOR_LOOP`), cycle limit or changed upstream contract;
it does not establish that the abandoned cycle was complete. Without `--restart`,
the durable schedule and continuation remain authoritative. `poll_seconds` is
60–86400, independently of `freshness_seconds` (60–31536000). Disabled and
not-due configurations dispatch no request. The optional API timer is separately
provisioned; the RSS timer does not automatically discover API configurations.

## Bounded JSON page contract

For `bounded-json-pages/1`, the response must be HTTP 200 with `application/json` and identity/no content
encoding. Compressed responses are rejected. Each body is at most 10 MiB. The
UTF-8 JSON object contains exactly `items` and `next_cursor`:

```json
{
  "items": [
    {"id": "record-1", "title": "Synthetic report", "text": "Synthetic evidence."}
  ],
  "next_cursor": null
}
```

Each item contains exactly `id`, `title`, `text` and optionally `published_at`.
The first three are nonempty strings; timestamps use the parser's UTC datetime
contract. A page has at most 1000 items and no duplicate IDs. Unknown fields, empty
strings, wrong types, duplicate JSON keys, nonfinite numbers, invalid UTF-8, invalid
timestamps and nesting beyond 32 levels reject the entire page. `next_cursor` is null or
at most 1024 printable ASCII characters. An empty items list is valid and does not
imply deletion.

An item is refused on its own if no document can hold its content: an ID above 1024
characters, a title above 2000, a text above 1000000, NUL in the title or text, or an
unpaired surrogate escape in the ID, title or text. The rest of the page is accepted.

The parser runs in a subprocess with an environment stripped of caller secrets,
CPU/address-space/output/file-descriptor limits, an eight-second-or-remaining
wall timeout and a 16 MiB output bound. This is resource containment, not a
filesystem/network sandbox against a compromised process with the same UID. A
parser timeout reports `API_PARSE_TIMEOUT`. An expected child refusal preserves
`API_INVALID_PAGE`, `API_RESULT_LIMIT` or `SOURCE_TOO_LARGE`, only from its exact
fixed error envelope and failure exit. A crash, resource kill, unexpected exit or
unknown, malformed or oversized output reports `API_PARSE_FAILED`.

## Progress, failure and recovery

Each invocation admits at most one page and retains that response digest on its
own durable run, including empty pages and pages reusing existing document heads.
Validated page documents, run counts and continuation state commit together after
the referenced immutable objects are durable. A crash before commit can leave
unreferenced objects; existing reviewed orphan GC applies. Earlier committed
pages remain accepted if a later page fails. Logical retirement and expiry still
suppress acceptance. Changed content uses existing immutable version/current-head
semantics; a page window is not a complete snapshot and absence is not withdrawal.

A tick with another cursor returns `partial`; its run records status `failed`
with `API_PARTIAL`, and the source is not marked newly successful. This uses the
existing run-state vocabulary while preserving the distinct CLI partial outcome.
Normal polling schedules the next page; partial progress is not an automatic
in-process retry. Only an accepted
terminal page updates `last_success`. Private SQL state holds the current cursor,
canonical continuation identity, page count and SHA-256 history of continuation
values. A repeated continuation across ticks fails `API_CURSOR_LOOP`; a cycle is
limited to 128 pages. Terminal acceptance resets page/cursor history for the next
poll. The profile hash includes references/context and policy declarations, never
the resolved credential value. Rotate authentication context when the logical
provider account or authorization scope changes.

Failures retain committed progress and fixed diagnostic codes. Authentication,
entitlement, redirect, media/schema, size, cursor and transport failures remain
explicit. HTTP 5xx other than 503 reports `API_UNAVAILABLE`. HTTP 429/503 can
extend the reserved due time using the same
[bounded retry policy](scheduled-acquisition.md#server-requested-retry-delays)
as feed collection. If a valid delay or HTTP date exceeds seven days from the
database clock at failure handling, the collector caps it at seven days and
reports `SOURCE_RETRY_AFTER_CAPPED` in the error, run and source state. A hint
of exactly seven days still yields `SOURCE_HTTP_ERROR`. A missing or invalid
hint leaves exponential backoff in force. No hint can shorten an existing
later reservation. There is no sleep/retry loop, provider-wide
quota, charging ledger, watermark or deletion reconciliation.

A repeated cursor (`API_CURSOR_LOOP`) or the cycle cap (`API_CYCLE_PAGE_LIMIT`)
leaves the stored continuation in place, so later ticks fail again. Reconcile with
the provider and use `--restart` if a new cycle is intended. No implicit reset
skips the unresolved cycle.

A refused item does not hold back its page: the cursor advances.
`refused_documents` in the result and in the run row counts these items without a
reason for each. The run keeps the raw page, and an earlier version of the item stays
current. A very long text with few repeated words or with long runs without a space is
accepted, but search can miss some of its words. See
[lexical matching](mcp-read-contract.md#lexical-matching).

Checkpoints are private and include this state. Restore clears every API cursor,
profile hash, page counter and cursor history, disables sources and requires
operator reconciliation before collection. Older published core/profile pairs are
adopted only as listed in [recovery](recovery.md). `migrate` and `collect-api` refuse
a database with a newer core history; retain the matching database/evidence
checkpoint when rolling back.

## Credential custody

A reference selects a systemd credential name or an absolute file path. Values
are never read from a token environment variable. Systemd resolution uses the
trusted service-provided `CREDENTIALS_DIRECTORY`; file references use the same
checked descriptor walk. A guarded disposable-runner fixture tests real systemd
delivery and cross-unit isolation on both supported LTS releases; its execution
receipt is required separately from local unit tests. The optional API service
uses the same delivery contract; provision and test the selected host delivery
independently before adoption.

The resolver refuses symlink components, writable/untrusted ancestors, nonregular
files, multiple hard links, unsafe owner/mode and files changing during the read.
The exact root-owned sticky `/tmp` ancestor is a fixture-compatible exception.
The file channel requires root or service-UID ownership and mode 0400 or 0600.
The systemd channel additionally accepts root-owned mode 0440 only when the
opened file's Linux POSIX access ACL grants read permission to exactly the current
service UID, with no group or other access. This mode represents the ACL mask,
not permission granted to the owning group; see the [systemd delivery implementation](https://github.com/systemd/systemd/blob/v255/src/core/exec-credential.c). Missing, malformed or broader ACLs
fail closed. The checked ACL does not authenticate a genuine systemd mount.
The same UID-private ACL requirement applies in shared-evidence deployments;
sharing an evidence group never grants access to a credential through this check.

All token values contain 1–4096 printable non-space ASCII bytes without a trailing
newline. Never put token values in CLI arguments or public manifests; fixtures
use authored/generated synthetic values only.

A credential is resolved for the tick without fallback; failure is reported using
fixed codes. The parser receives no authentication credential channel or inherited service
environment. Exact active-token occurrences in raw bytes and all decoded JSON
strings and keys are rejected before storage as `API_CREDENTIAL_REFLECTED`. This is a
backstop: arbitrary encodings, unknown secrets, sensitive provider content and
compromise of the credentialed worker are not covered. Python secret objects do
not promise zeroization. Same-UID processes and privileged administrators remain outside this custody
boundary.

For rotation, provision the replacement through the selected credential backend,
revoke the old value at the provider, and verify both success and denial paths.
Systemd snapshots loaded credentials at activation: replacing its source file
does not refresh an already running service. Coordinate reactivation and provider
revocation explicitly. Replacing a file alone does not revoke an already disclosed token. Do not assume
host-encrypted credentials remain decryptable after machine replacement; preserve
an independently controlled reprovisioning procedure.

## Evidence and remaining gates

`tests/test_api_parser.py`, `tests/test_credentials.py`,
`tests/test_api_acquisition.py`, collector-role tests and recovery tests exercise
synthetic contracts. Installed native transport/database and both LTS service
credential-delivery evidence must be bound to the candidate artifact before
operational claims. The [scheduled API service receipt](testing/scheduled-api-hardening-2026-10-18.json)
records the passing disconnected two-LTS service path at its named revision. A
parser, unit or synthetic service pass does not establish actual provider operation.

Provider schemas beyond the bounded KEV mapping, other pagination, documented search POSTs, OAuth beyond client credentials, mTLS,
signed requests, compressed responses, HTML/JSON-LD, JavaScript rendering,
webhooks/streaming, paid queries, source qualification, rights-domain enforcement,
query-disclosure policy and broader real-provider acceptance remain outstanding.
