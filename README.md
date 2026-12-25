# OSINT Workbench

A self-hostable integration workbench for collecting, preserving and searching
open-source information, with a read-only MCP interface for AI assistants.
It combines a Python application, PostgreSQL, immutable evidence storage and
optional local inference or explicitly governed cloud enrichment.

**Development status:** collection, evidence reads, local retrieval, enrichment,
recovery and supervised services work within documented limits. The complete
reference platform is not finished, and there is no release yet.
[STATUS.md](STATUS.md) says what is implemented, which evidence covers it and which
[defects are known](STATUS.md#known-defects). The [roadmap](ROADMAP.md) and the
[backlog](docs/implementation-backlog.md) hold the remaining scope.

## What works today

| Capability | Implemented scope | Important boundary |
| --- | --- | --- |
| Acquisition | Scheduled RSS/Atom, [opt-in static HTML](docs/static-html-acquisition.md), bounded JSON-page APIs, a KEV-format catalogue adapter, and bearer, API-key or OAuth client-credentials authentication | You supply endpoints and credentials, and you declare the rights to use a source. Restricted licensed content, paid queries, article or PDF extraction and JavaScript rendering are open. |
| Evidence and jobs | Immutable raw and normalized versions, current document heads, content-addressed objects, integrity checks, leased and fenced work | The generic worker processes `document.accepted`. Unknown job kinds stay queued. |
| Search | PostgreSQL lexical search. Optional local ONNX embeddings, token-aware retrieval chunks, exact pgvector/RRF hybrid search and pair reranking | Lexical search has no stemming or German compound handling. Models need explicit manifests and local files. Useful pretrained quality, abstention, approximate indexes and large corpora are open. |
| Enrichment and cited products | Native local generation, an opt-in [local chat API](docs/local-inference-api.md) or an explicit cloud extraction route. Typed assertion proposals, original-text quotations, append-only operator review and cited digests | A matching quote does not prove the statement. Reviews need a separate database credential, but a credential does not prove human independence. Entity resolution and analytical briefings are open. |
| Domain records | An offline advisory envelope, an operator projection of KEV evidence, and [domain observations](docs/domain-observations.md) with history and reviewed acceptance | There is no upstream vulnerability store, applicability or prioritization, and no regulatory record model. A source claim, catalogue entry or model output does not show that a system is exposed or that a law applies. |
| Cloud governance | Deny-by-default route and data policy, reservations per currency, tracking of uncertain outcomes, separately authorized operator settlement | Provider facts are declarations. Native vendor adapters, streaming, batches, invoice reconciliation and tests with a live provider are open. |
| Lifecycle and recovery | Retention, holds, logical retirement, private checkpoint with isolated restore, reviewed orphan collection and scoped SQL purge | Purge and checkpoint stop at fixed dataset sizes. Full-host and point-in-time recovery, backup expiry and erasure of all copies are open. |
| Services and health | Non-root systemd templates for feed and API collection, chunking, local API enrichment and aggregate health. An [opt-in disposable Compose core test](docs/compose-core.md) | You provide accounts, storage, secrets and thresholds. Complete provisioning, monitoring, alert delivery and acceptance on an operational host are open. |
| Assistant access | Seven bounded read-only MCP tools over local stdio, including configured local search inference | No tool acquires, generates, controls jobs, or accepts SQL, paths or URLs. Authenticated remote MCP and tests with independent assistant clients are open. |

## Start with the core

Native Ubuntu installation uses the distro Python in a virtual environment:
Ubuntu 24.04 with Python 3.12 or Ubuntu 26.04 with Python 3.14. See
[runtime support](docs/runtime-support.md#native-ubuntu-installation) for package
prerequisites. You also need uv, in the version that the workflows in
`.github/workflows/` pin. From a checkout, this core smoke check needs no database,
model, cloud account or configured source:

```sh
uv sync --locked --no-dev --python /usr/bin/python3
.venv/bin/osint-workbench collect --config config/sources.example.json
```

Expected output: `{"status": "unconfigured", "sources": 0}`. The installation uses
your configured package registry. The command itself contacts no source, because the
bundled source list is empty. Keep real source URLs, credentials, prompts, private
inventories and deployment configuration outside Git and public CI.

For a working installation with a database, follow [deployment](docs/deployment.md)
and the [supervised profile](docs/operational-profile.md). You need PostgreSQL 18,
persistent evidence storage and one database login per component: migration, writer,
collector, chunk worker, reader, and for enrichment a worker and a reviewer. The
[command and credential reference](docs/command-reference.md) lists the role and
environment of every command. Hybrid retrieval also needs pgvector, the `retrieval`
extra, model files that you select, their manifests and an activated index
generation.

No model or provider is selected or downloaded automatically. Remote enrichment
requires an explicit route, data class, private policy and credential. There is no
silent cloud fallback. An MCP client can disclose returned content to its own
provider, even when this application runs locally. A verified hash shows that bytes
are intact. The content stays untrusted.

## Operator workflows

The examples below assume that `osint-workbench` is on your `PATH`. In a checkout,
run `.venv/bin/osint-workbench`.

`osint-workbench diagnose` reports sanitized runtime facts and which of the four
reader configuration variables are set, without opening a database. Add
`--check-reader` for an explicit check of reader authority and schema. This is not a
readiness check. See
[runtime diagnostics](docs/operational-profile.md#sanitized-runtime-diagnostics).

With the reader and evidence store provisioned, start a search with a narrow
scope. This example returns document and snapshot IDs for one synthetic source
and one UTC day. Documents without a publication time are excluded. To set a known
publication time on a text file, use
[`import-text --published-at`](docs/workflows.md#publication-time-on-text-import)
with the separate writer role.

```sh
osint-workbench search 'storage' --source-id bulletin \
  --published-since 2026-01-01T00:00:00Z --published-until 2026-01-02T00:00:00Z \
  --view references --limit 10
```

The default `excerpts` view includes titles, source IDs, publication times, ranking
details and text prefixes. Use `get_document` to check the full text hash and follow
the returned offsets. Both views use the same reader authority. Unquoted words must
all match, unless `or` separates alternatives or a leading `-` excludes a word. See
[search scope and results](docs/mcp-read-contract.md#search-scope-and-results) and
[lexical matching](docs/mcp-read-contract.md#lexical-matching).

| Task | Procedure |
| --- | --- |
| Find a command, its credential and its environment | [Command and credential reference](docs/command-reference.md) |
| Schedule feeds or authenticated APIs | [Feed acquisition](docs/scheduled-acquisition.md), [API acquisition and secret custody](docs/api-acquisition.md), [OAuth](docs/oauth-acquisition.md), [KEV format](docs/kev-acquisition.md) |
| Process supported jobs and inspect failures | [Workflow contracts](docs/workflows.md) and [supervised processing and health](docs/operational-profile.md) |
| Configure embeddings, hybrid retrieval or reranking | [Local retrieval](docs/local-retrieval.md) and [quality diagnostics](docs/local-quality.md) |
| Check a claim against multiple reports | [Evidence review example](docs/local-intelligence.md#reviewing-one-claim) |
| Generate, review and read cited products | [Local intelligence](docs/local-intelligence.md), [local API](docs/local-inference-api.md), [reviewer authority](docs/reviewer-authority.md) and [cloud routes and accounting](docs/cloud-routes.md) |
| Record and accept domain observations | [Domain observations](docs/domain-observations.md) |
| Retire data, recover, or remove retained objects and rows | [Lifecycle](docs/lifecycle.md), [private recovery](docs/recovery.md), [orphan collection](docs/garbage-collection.md), [SQL purge](docs/retired-record-purge.md) |
| Connect an assistant | [MCP read contract](docs/mcp-read-contract.md#start-and-connect) |

Give each process only the credentials it needs. Collection never falls back to
writer credentials, and the MCP server refuses a login with more than reader
authority. Enforce read-only evidence access in the operating system or mount as
well. Recovery, lifecycle, purge and accounting have their own credentials and
effects. Private checkpoints are not consumer exports.

Configuration and import paths must name regular files, and the last component must
not be a symbolic link. A feed configuration may have 8 MiB. A text import may have
4,000,000 UTF-8 bytes and 1,000,000 Unicode code points, but no NUL character. The
full-text index of one document holds at most 1,048,575 bytes. Word search therefore
covers only the first part of a very long text with few repeated words. CVE and GHSA
identifiers are found in the whole text, up to 30,000 per document. See the
[file-admission boundary](docs/security/secure-development.md#threat-boundary-review).

## Development and verification

CPython 3.12 to 3.14 is permitted. Required installed and native CI qualifies
Ubuntu 24.04 with Python 3.12 and Ubuntu 26.04 with Python 3.14. Python 3.13 has
separate optional weekly and manual tests. Python 3.15 has a manual dependency-only
probe and is outside the package bound. Neither optional profile gates merges or the
signing of main builds.

```sh
uv sync --locked --extra retrieval --python /usr/bin/python3
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python scripts/check_repository.py
.venv/bin/python scripts/check_static.py
.venv/bin/python scripts/check_publication.py --local
.venv/bin/python -m pytest -m 'not integration' --import-mode=importlib
uv build --python /usr/bin/python3 --build-constraints build-constraints.txt --require-hashes
.venv/bin/python scripts/check_publication.py --artifacts dist
```

These checkout checks are development feedback. CI installs the built wheel into a
separate environment and requires the full native suite against disposable
PostgreSQL with pgvector, HTTP, TLS and Unix transports, and synthetic ONNX and GGUF
fixtures. [CONTRIBUTING.md](CONTRIBUTING.md) documents the exact procedure, the
pinned native dependency and the `--require-integration` gate. Its database fixture
must be named `ow_test`. Recovery tests create and drop their own `ow_test_restore_`
databases. Never use operational storage, and never synchronize an environment that
tests an installed wheel. Separate disposable service tests check systemd and
credential isolation.

Synthetic tests establish bounded contracts. They do not establish useful model
quality, representative capacity, GPU support, the behaviour of a real provider,
full-host recovery or complete acceptance of all 51 scenarios. Current results name
their tested source and artifact. See [STATUS.md](STATUS.md),
[the verification plan](docs/testing/verification-plan.md) and
[the latest audit](docs/testing/repository-audit-2026-12-24.md).

## Engineering and attribution

This is AI-assisted integration work. Human responsibility includes requirements,
design decisions, review, validation and operations. Existing libraries supply
database, parsing, model-runtime and protocol capabilities; this project does not
claim original model research or production assurance.

The engineering baseline uses ADRs, STPA-derived constraints, explicit trust
boundaries, least privilege, bounded work, failure and recovery tests, locked builds
and publication review. NIST SSDF and selected OWASP ASVS controls are engineering
references. [The control evidence](docs/security/control-evidence.md) records the
assessed controls and gaps. It claims no certification or regulatory conformance.
Signed main-build evidence binds the tested bytes and the workflow identity. It does
not show freedom from vulnerabilities or complete redistribution clearance.

Read [AGENTS.md](AGENTS.md), [architecture](docs/architecture.md), the
[decision index](docs/adr/README.md), [the security policy](SECURITY.md) and
[secure development](docs/security/secure-development.md) for the governing
contracts. [The documentation map](docs/documentation-map.md) says what each document
can establish.
