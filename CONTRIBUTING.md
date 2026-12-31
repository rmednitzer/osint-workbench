# Contributing

Read [AGENTS.md](AGENTS.md) and [STATUS.md](STATUS.md). Keep changes bounded,
preserve the roadmap and explain behavior, relevant failure paths and recovery.
Use synthetic fixtures; do not commit private source lists, acquisition URLs,
credentials, identifiers, prompts or operational/model/provider responses.

## Development checks

The minimum is CPython 3.12. Required full native CI covers 24.04/3.12 and
26.04/3.14. Optional weekly/manual 3.13 compatibility and manual 3.15 dependency
probes are separate from merge/signing requirements; see
[runtime support](docs/runtime-support.md).
The commands below use 3.12; reproduce the relevant CI profile with its interpreter.
PostgreSQL integration targets PostgreSQL 18 with pgvector. Use the uv version
pinned in the workflows. An older uv can rewrite `uv.lock` in an earlier lock
revision, which changes the hash that both evidence policies record.

```sh
uv sync --locked --extra retrieval --python 3.12
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python scripts/check_repository.py
.venv/bin/python scripts/check_static.py
.venv/bin/python -m pytest -m 'not integration' --import-mode=importlib
uv build --python 3.12 --build-constraints build-constraints.txt --require-hashes
.venv/bin/python scripts/check_publication.py --artifacts dist
```

The checkout suite is a development check, not installed-artifact acceptance.
Existing interpreters are preferable for review. Do not synchronize/install into
another task's active environment; `uv run` can silently replace an installed wheel
with the editable checkout. Record unavailable integration separately from passes.

Two host conditions affect local results:

- `tests/test_address_fallback.py` binds the IPv6 loopback address and fails on a
  host or container without IPv6. Hosted CI provides it.
- Several native tests use the default inference lock, one file per user in `/tmp`.
  Another local inference process of the same user makes them fail with
  `INFERENCE_BUSY`. Set `OW_INFERENCE_LOCK` to a private path for each concurrent run.

## Proportional test design

The resolver deadline cases separate cold startup from an incomplete IPC frame.
The cold-spawn case retains its end-to-end deadline. The partial-frame case gives
a real spawned sender a separate ten-second setup bound, then runs the unchanged
0.5-second timed call against its already-published incomplete frame. Its context
supplies that process and pipe
instead of starting another interpreter. The receive thread, incomplete frame,
deadline, termination and reaping remain real. The test checks that the frame was
published, that elapsed time stays between 0.4 and 1.25 seconds, and that neither
the child nor the receiver survives. This fixture does not change the production
resolver's deadline, which includes process startup.

Choose tests by the independent fault they detect and the consequence of missing
it. There is no required test count, per-change test quota or coverage-percentage
target. A case count is an observation of a revision, not evidence of completeness.
Use the requirements, actual trust boundaries and known defects to select cases.

Keep cheap input partitions in parameterized unit tests. Use native transport,
SQL, process and installed-CLI cases for behavior those unit tests cannot prove:
authorization, framing, transactional acceptance, concurrency, deadlines, crash
recovery and packaging. Similar assertion bodies can be necessary when their
inputs distinguish different hazards; function-count reduction alone is not a
simplification. Avoid Cartesian products of independent options without a named
interaction to detect. Consolidate cases when their failure-detection purpose is
duplicated and remains covered at the appropriate layer.

For a fix, add a regression only when existing coverage does not distinguish the
fault. Documentation, comments and reversible low-impact fixture changes normally
need relevant existing checks rather than new tests. Material architecture changes
need an ADR; ordinary test maintenance does not require a new decision record.
Do not shorten meaningful timeout/crash waits or replace actual integration with
mock success to improve timing. Optimize setup, cleanup and unnecessary imports
before removing useful boundary coverage.

For development, run the affected cases first. Use `--durations=25
--durations-min=0.1` to find expensive calls/setup/teardown; these observations are
not a performance SLO. Full installed/native acceptance on both required LTS
profiles remains the merge/signing contract. PostgreSQL fixtures share database
state: do not enable parallel pytest workers without isolated databases and
independent lifecycle/admission resources. See the bounded
[2026-10-19 cost review](docs/testing/test-cost-review-2026-10-19.md).

## Verify the installed wheel

Use a dedicated environment and actual locked dependencies. These commands do not
download models or call providers, but dependency installation can use registries.

```sh
ow_verify_dir=$(mktemp -d /tmp/ow-verify.XXXXXX)
uv venv "$ow_verify_dir" --python 3.12
uv export --locked --extra retrieval --no-emit-project --output-file "$ow_verify_dir/requirements.txt" > /dev/null
uv pip sync --python "$ow_verify_dir/bin/python" --require-hashes "$ow_verify_dir/requirements.txt"
uv pip install --python "$ow_verify_dir/bin/python" --no-deps dist/*.whl
"$ow_verify_dir/bin/python" -c 'import osint_workbench; assert "site-packages" in osint_workbench.__file__'
"$ow_verify_dir/bin/python" -m pytest -m 'not integration' --import-mode=importlib
```

Keep this environment unchanged until verification ends. Identify wheel/sdist and
uv.lock with SHA-256.

## Full native integration

The required gate is orchestrated by [.github/workflows/ci.yml](.github/workflows/ci.yml)
and executes the same-commit [installed-profile workflow](.github/workflows/installed-profile.yml).
It explicitly prepares source with `scripts/prepare_native.py`, verifies its
archive digest, and builds the native CPU server with the exact flags in the
workflow step `Prepare pinned native CPU test dependency`. Copy the commands from
there. This separate preparation requires network access; package imports and tests
do not fetch it implicitly. Reuse a verified owned build by setting
`OW_TEST_LLAMA_BIN` to its `llama-server` executable.

The current pin and [dated advisory review](docs/testing/native-fixture-security-2026-12-29.md)
are a synthetic fixture qualification, not a production recommendation. Retain the
explicit RPC/OpenMP/TLS/UI/prebuilt-UI disablement. `LLAMA_CURL` is obsolete in both
pins; bundled plain HTTP support remains, so the build flags are not an egress
sandbox. Use only locally generated fixture weights and the test-selected local
socket; no model URL, pretrained download or provider is part of this gate. The
test server's minimal `PATH`-only environment also omits upstream proxy settings.

Set `OW_TEST_ADMIN_DSN` to an isolated disposable database named `ow_test`; the
fixtures refuse any other name. The administrator must be able to create/drop the
randomly named `ow_test_restore_` databases owned by the recovery harness. Never use
an operational database, data volume or fleet runner. With Docker, start the same
image as CI on the loopback interface:

```sh
ow_image=$(grep -o 'pgvector/pgvector:[^ ]*' .github/workflows/installed-profile.yml)
docker run --rm --detach --name ow-test-db --publish 127.0.0.1:5432:5432 \
  --env POSTGRES_DB=ow_test --env POSTGRES_PASSWORD=ci-fixture-only "$ow_image"
export OW_TEST_ADMIN_DSN=postgresql://postgres:ci-fixture-only@127.0.0.1:5432/ow_test
```

```sh
# OW_TEST_LLAMA_BIN must already name the verified llama-server build.
OW_TEST_RETRIEVAL=1 "$ow_verify_dir/bin/python" -m pytest --require-integration --import-mode=importlib
```

`--require-integration` enforces only `OW_TEST_ADMIN_DSN`. Without
`OW_TEST_LLAMA_BIN` or `OW_TEST_RETRIEVAL=1` the native generation or vector tests
are skipped and the run still succeeds. Check the skip summary; a run with such
skips is not full integration. Remove the fixture with `docker stop ow-test-db`.

Missing mandatory native dependencies are not passes. ONNX/GGUF fixtures establish
execution contracts, not pretrained quality. GPU, real provider, operational
recovery and independent semantic acceptance need separate explicit evidence.
Do not run the privileged reference-service harness on an ordinary host: its
guarded manual workflow requires an explicitly selected disposable GitHub runner.

## Repository and dependency checks

`scripts/check_repository.py` checks tracked and new nonignored local Markdown links/headings, agent
bridges and immutable action/image references. It also compares STATUS's explicit
current schema/profile/checkpoint versions with source declarations, and its
ADR/requirement/scenario counts with the actual numbered registers. Both evidence
policies must record the SHA-256 of the current `uv.lock`; review the selected wheels
before updating either value. The checks use
standard-library AST parsing without importing application dependencies; historical
receipt counts remain independent. It does not validate external link
availability, prose truth, every Markdown construct or full workflow semantics.
The [maintenance policy](docs/repository-maintenance.md) defines Renovate,
advisory auditing, coupled build updates and observed-setting verification.

The standalone Renovate validator must run in repository mode:
`renovate-config-validator --strict --no-global renovate.json`. This checks shape
and migrations but does not establish that presets resolve. Run
`bash scripts/check_renovate.sh` from the repository root to reproduce CI's pinned
container checks: schema validation, actual offline preset resolution/dependency
extraction, and a known invalid-preset negative control. Docker image preparation
requires registry access; all three validation runs have no network or credentials.
Local Node/npm installations are separate from the Python environment and are
not runtime dependencies.

Run `.venv/bin/python scripts/check_publication.py --local` before sharing
changes. This also scans staged blobs, filenames and nonignored new files
with redacted locations. Repeat with `--artifacts dist` after the build.
See [local preflight](docs/publication-privacy.md#local-source-preflight).
The scan admits only the top-level paths and files it lists. A new root file or a
nonignored file under `.claude/` therefore fails with `local-input-refused`.
Maintainers may set
`OW_PRIVATE_DENYLIST` to an external private JSON array for additional exact-value
checks; never commit or upload that file. Scan new Git metadata with an explicit
reviewed ancestor; see [publication privacy](docs/publication-privacy.md).
Scans are backstops, not permission to disclose arbitrary material.

## Bounded static analysis

Run `.venv/bin/python scripts/check_static.py` after the locked development
installation. Mypy discovers Python modules under `src/`, including new modules.
The [configuration](pyproject.toml) names each exact exclusion and its unresolved
type issue. Imported modules outside the gate are followed silently. Mypy checks
untyped function bodies, targets Python 3.12 and still permits `Any`. Strict mode
is off.

To review a deferred module, pass its file to mypy explicitly. For example, run
`.venv/bin/python -m mypy --config-file pyproject.toml src/osint_workbench/evidence.py`.
Fix the reported issue and remove its exclusion together. Recheck the normal
gate on both supported LTS profiles. Keep unresolved files visible during review
with `.venv/bin/python -m mypy --config-file pyproject.toml src/osint_workbench/*.py`.

The same gate extends the normal Ruff rules with all `S` rules on `src/` and
`scripts/`. It also rejects unqualified and unused suppressions. Each exception
names a rule on the affected operation and explains the reason nearby. Recheck
it when changing the boundary.

| Rule | Reviewed use | Recheck when changing |
| --- | --- | --- |
| S603, S607 | Parsers use a fixed interpreter and module. Build tools and test harnesses construct argument lists without a shell. Some commands trust the operator's or runner's PATH | Executable selection, PATH, argument sources and which bytes reach a child |
| S105, S106 | Public synthetic markers or deliberately wrong credentials in disposable tests | Fixture isolation and absence of real credentials |
| S108 | The inference lock checks sticky, root-owned `/tmp`. Test harnesses check specific staging or interpreter paths | Ownership, parent traversal, links and file identity |
| S310 | The optional encoder preparation command checks HTTPS destinations and redirects | Host list, redirect handler, limits and pinned bytes |
| S608 | Retrieval, failed-job handling and cloud accounting use fixed SQL fragments or allowlisted column names | Projections, predicates, column selection and bound parameters |
| S311 | Offline ranking statistics use a seeded generator to reproduce sign draws | Sampling policy or reuse outside statistical evaluation |

Use `.venv/bin/ruff check --select S --ignore-noqa src scripts` to inventory
suppressed diagnostics. This review command intentionally reports them as errors.
The normal gate must pass. Changes to the publication scripts can also affect
[installed hook snapshots](docs/publication-privacy.md#protect-a-new-clone).

Two disposable negative controls require an assignment error in an untyped
function and a security finding for dynamic evaluation. The
[discovery regression](tests/test_repository_policy.py) plants a new module
and a new script in a temporary project and checks both refusals through the
normal command. The fixtures are analyzed without executing their contents.
No check downloads packages or contacts providers.

Tests, SQL and external native code fall outside the `S` gate. Static checks
cannot establish trusted accounts, filesystem isolation, safe command inputs
or SQL authority. Installed tests, publication scans, dependency auditing and
independent review have separate scopes.

After successful installed tests and package scans, reproduce the dedicated
runtime-inventory environment, CycloneDX generation and exact licence evidence
verification in [build evidence](docs/build-evidence.md). Review dependency updates
against [the licence policy](docs/security/dependency-licences.md); changed versions
or evidence hashes must fail until their actual wheel texts are reviewed.
The [native policy](docs/security/native-components.md) also requires review of
the complete recorded ELF file set and bytes for supported standard ABIs.
Verify [supplementary notices](docs/security/supplementary-notices.md) independently;
the supplement carries one missing upstream text and does not establish complete
native notices or source compliance. Do not copy new hashes merely to obtain green CI. CI retains the tested
distributions, receipts and four supplementary files for 30 days. Main-push signing
runs separately with no repository code execution; PR artifacts remain unsigned.

## Documentation changes

Change the affected document together with the behavior it describes.

| Information | Where it belongs |
| --- | --- |
| Implemented and tested scope | [STATUS](STATUS.md) |
| Unfinished work, its priority and closure evidence | [Backlog](docs/implementation-backlog.md) |
| Procedures, limits and errors of current behavior | The runbook in the [documentation map](docs/documentation-map.md) |
| Commands, credentials and exit status | [Command reference](docs/command-reference.md) |
| A design decision with alternatives | A new [ADR](docs/adr/README.md), plus its index row |
| A dated observation or test result | A new file in `docs/testing/` with the tested revision |

- Do not rewrite historical receipts, dated reviews or original ADR text. Append a
  dated successor note. Published SQL files are immutable including their comments.
- A receipt must contain the facts it relies on. A link to a hosted run is not
  durable evidence; see [evidence retention](docs/repository-maintenance.md#evidence-retention).
- External URLs are allowed only in files under `docs/` and in LICENSE, to hosts in
  `DOCUMENTATION_HOSTS` of `scripts/check_publication.py`. Cite other sources by title
  or identifier. Hosts ending in `.invalid` pass in any file, so use them in code and
  fixtures. Names ending in `.internal`, `.lan` or `.local` are reported as internal
  domains.
- README.md is packaged as wheel metadata, so an edit changes reviewed evidence.
  Follow the [wheel review](docs/security/dependency-licences.md#review-a-changed-application-wheel):
  it updates the licence policy and the native policy with a dated receipt.

## Commit identity

Each new clone needs the
[local identity and hook setup](docs/publication-privacy.md#protect-a-new-clone)
before the first commit. Use only the approved identities in branch history and leave
existing history intact. CI rejects commits and co-author trailers with any other
address, including the defaults that coding assistants add. Omit tool attribution
and session links from commits, PR text and merge messages.

## Review and merge

Check the identity GitHub will publish before opening a PR. A separate
[owner review of one test merge](docs/publication-privacy.md#review-a-single-test-merge)
never authorizes an address in branch history or the final merge.
Use the [PR template](.github/pull_request_template.md). Require current
`repository-policy`, `renovate-policy`, `installed-artifact` and `acceptance` checks before merge.
The `installed-artifact` aggregate requires every native matrix leg to succeed.
A separate ruleset on `main` also requires
[CodeQL results](docs/repository-maintenance.md#hosted-security-analysis).
Integrate by [fast-forward](docs/repository-maintenance.md#integrate-by-fast-forward),
not with GitHub's merge button: `main` moves to the checked PR head. This retains
tested source SHAs and their evidence ancestry and creates no new commit or message.
A solo maintainer does not need a fictitious second-person approval, but remains
responsible for reviewing code, dependencies and failure evidence. Do not bypass
protection or weaken checks when they fail.

Update current runbooks and STATUS for behavior changes. Preserve historical ADR
scope and receipts, adding explicit successor notes. Requirements and full target
acceptance scenarios remain open until their complete evidence exists. Follow
the branch lifecycle in AGENTS.md and verify remote merge/post-merge outcomes.

## CI run ownership

First attempts of the PR-validation workflows coalesce per PR: a new commit cancels
the first attempt that still runs for the previous one. Manual reruns and non-PR runs
use separate run-ID/attempt groups, so rerunning an old revision cannot cancel or
replace current-head validation and every revision keeps its own evidence.
GitHub does not guarantee chronological ordering of initial attempts: a late event
can still interrupt another initial attempt. Required checks bind to the current
head; a cancelled current-head check needs a successful rerun before merge.
Cancelling an obsolete PR run is not a successful check.

Reusable workflows have distinct group prefixes, so they do not cancel their caller
or a sibling. The manual service/encoder diagnostic runs one at a time per ref and
profile. A new optional Python compatibility run replaces an older one for the same
ref and profile. Revision identity and signing gates are separate from this scheduling.
