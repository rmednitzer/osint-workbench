# Repository maintenance policy

Scope: the public repository and its disposable synthetic CI. This is not
authorization to modify operational deployments, disclose private configuration,
call model providers or publish a package release.

Re-assess the scope of Regulation (EU) 2024/2847 (Cyber Resilience Act) for this
project before adding paid support, adding paid or donor-gated releases,
monetising personal data, or moving publication to a legal person. This is a
list of triggers for a review, not a determination about the current position.

## Coding assistant entry points

| Client | Entry point | Shared content |
| --- | --- | --- |
| Codex | Root AGENTS.md | Canonical constraints, code map, verification and branch lifecycle |
| Claude Code | Root CLAUDE.md with literal `@AGENTS.md` import | Loads canonical instructions rather than relying on a Markdown link being opened |
| GitHub Copilot | .github/copilot-instructions.md plus AGENTS.md where supported | Brief essential constraints and links to canonical engineering/verification guidance |

Client loading varies by version and settings. These files are guidance, not a
sandbox or a replacement for user authorization. Do not add shared credentials,
MCP endpoints, local account configuration, auto-approval settings or deployment
hooks. Keep local Claude context/settings ignored and outside publication.
Confirm loaded instructions through each client's supported diagnostics when
available; repository-file checks alone do not prove a particular client loaded them.

## Renovate update policy

`renovate.json` is the repository configuration. Review each bot onboarding or
update PR against the current base and head before integration; a generic bot
configuration is not a dependency compatibility assessment. The recurring
dependency dashboard is distinct from a mergeable update PR.

- Enable PEP621/uv.lock, GitHub Actions and Dockerfile management. These cover
  action/service images, the core container base and the pinned validator image.
  The offline extraction check must find both Dockerfiles.
  The custom regex manager also extracts Compose image tags and digests from
  workflow environment variables, the synthetic verifier and the Compose service;
  extraction validation must find all five image references.
- Group routine non-major Python updates and non-major CI action/image updates.
  Use a three-day release-age gate for manifest-level routine Python updates.
  The weekly uv lock maintenance is a separate complete resolution and must be
  reviewed; do not assume that gate independently delays every transitive version.
- Use Europe/Vienna scheduling before 06:00 on Monday, with at most three open
  routine Renovate PRs and one new PR per hour. Security updates may bypass normal
  bot limits. This is an eligibility window, not a
  promise of exact execution time or an embargo on manual security updates.
- Require dependency-dashboard approval for major updates. Renovate configuration
  disables bot-requested automerge; every accepted update requires current checks
  and maintainer review. GitHub auto-merge availability is a separate setting. Do
  not queue a PR with it: accepted updates are
  [fast-forwarded](#integrate-by-fast-forward) like every other PR.
- Do not automatically rewrite Python support bounds, the runner generation or
  the build-system requirement. Those are tested compatibility/closure decisions.
  Revisit exclusions during dependency review; they are not permanent freezes.
- Review major caps against upstream stable releases during a complete refresh,
  including new transitive packages and the separately hashed build closure.
  Distinguish separate distribution names such as `httpcore` and `httpcore2`.
  Record supported-version exceptions and dated primary-source observations;
  lock-file success alone does not establish currency or compatibility.
- Renovate owns dependency PRs, including vulnerability remediation. Retain GitHub
  dependency alerts as detection input; disable Dependabot security-update PRs to
  avoid competing remediation branches. Security updates may run outside routine
  scheduling; findings still require review and successful acceptance checks.
- No private registry credentials, external source catalog, model inventory or
  custom post-upgrade execution is included in bot configuration.

[SEC-11](implementation-backlog.md) tracks the hold observed on 2026-12-24.
`tokenizers>=0.21,<1` excludes 1.0.0, released 2026-12-15. The major waits for
evaluation of the pinned encoder, licence and native evidence and the notice
supplement, which pins 0.23.3. Do not approve it from the dashboard alone.

Use the built-in `docker:pinDigests` and `helpers:pinGitHubActionDigests` presets
for container and action pinning; `:pinDigests` does not exist. The standalone
schema validator does not resolve presets and previously missed that error.
`scripts/check_renovate.sh` now runs both strict repository-mode validation and
actual local-platform preset resolution/extraction with the pinned container.
Its isolated input contains only public package, lock and workflow files. All
validator executions are unprivileged, read-only and network-disabled, with no
credentials passed. Preparing their pinned Docker image can contact the public
registry; the later validation and extraction containers run with `--network none`. Local extract stops before dependency lookup or changes.
`--exit-code-for-errors` is essential because the default CLI may return zero
after a repository configuration error. A negative control must reject the original
unknown preset with configuration-error exit 5 and the expected diagnostic; tool
upgrades must preserve or deliberately revise that tested CLI contract.

These checks establish shape and offline built-in preset resolution/extraction,
not successful hosted scheduling or correctness of proposed updates.
Observe the dependency dashboard and resulting PRs after activation. Hosted
Renovate and GitHub are external control-plane dependencies for this public code;
the JSON config, locked build and test commands remain portable to self-hosted
Renovate/CI. Do not send operational data through these services.

## Hosted Renovate schema compatibility

The validator image is pinned by tag and digest in
`.github/renovate.Dockerfile`. That file is authoritative for the version. The
local validator does not establish hosted compatibility: after a validator or
configuration change, check that the hosted dashboard refreshes and that no
configuration-error issue opens. The rest of this section is the November 2026
record.

On 2026-11-14, the pinned 44.239.1 validator required migration of the
flat dashboard options to an object, while hosted Renovate rejected that object
and stopped processing the repository (issue #73). Passing the local validator
did not establish hosted compatibility.

The compatibility hold used the previously passing immutable 44.222.0 validator
and flat dashboard options. It did not hold application dependencies or establish
the hosted service's exact version.

On 2026-11-16, the hosted service processed the nested dashboard configuration
in [the website migration](https://github.com/rmednitzer/rmednitzer.github.io/pull/126):
its requested rerun was consumed, the migration warning cleared and no open
configuration-error issue remained. Relay-shell's corresponding migration also
passed its required CI and merged. This provides hosted compatibility evidence
separate from the current official JSON schema.

This maintenance change migrates this repository's dashboard options, pins
validator 44.246.3 by its registry digest and removes the exact-version hold.
Strict repository-mode schema validation, offline preset/extraction and the
invalid-preset negative control remain mandatory. Verify this repository's own
dashboard refresh and absence of configuration-error issues after merge; sibling
repository evidence does not establish that postcondition. Rollback restores the
validator, flat dashboard options and compatibility hold together through a PR.

Successor note, 2026-12-24: the validator pin has moved since 44.246.3; read the
Dockerfile. The dashboard was updated on 2026-12-24 and no configuration-error
issue was open.

## Coupled build and runtime updates

`pyproject.toml`, `uv.lock` and `build-constraints.txt` serve different purposes.
The latter pins the complete isolated Hatchling build closure and approved wheel
hashes. Updating only Hatchling's requirement or one constraint breaks that closure.

For a build-tool update, check the upstream releases and wheel provenance.
Regenerate the full set of build pins with hashes from approved metadata.
Update the exact build-system requirement and regenerate `uv.lock` with the
workflow version of uv. Build the wheel and sdist with
`uv build --no-cache --build-constraints build-constraints.txt --require-hashes`.
Verify a successful build, then repeat with a wrong hash and with a missing
transitive pin. Both changes must stop the build. Run installed
core and full native acceptance. Do not replace hashes with unconstrained bounds
or claim that arbitrary build frontends enforce the designated command's policy.

On 2026-12-28, SEC-3 updated Hatchling 1.32.4 to 1.33.0, packaging 26.3 to
26.4 and tomlkit 0.15.2 to 0.15.3. All six universal wheels matched the
SHA-256 digests in their PyPI release metadata. The published PyPI provenance
statements named the same digests for five wheels. For tomlkit, which had no
such statement, the GitHub release asset digest also matched. These checks
compared digests only. The [wheel review](testing/sec-3-build-wheel-2026-12-28.json)
records the resulting archive change. The runtime and development lock stayed
byte-identical.

Runner/Python changes require native TLS, database, process/resource and model
contract acceptance on the new profile. Model archives, native source revisions
and their checksums require coordinated provenance/compatibility review; bots must
not update one identity without the other. No runtime auto-download is authorized.

Renovate updates the `setup-uv` `version` input but not its `checksum`. A uv
update PR therefore fails at tool setup until a maintainer takes the SHA-256 of
the Linux x86_64 archive from that Astral release and replaces all eight
`checksum` values in the same PR. They are in six workflow files: `compose-core`,
`copilot-setup-steps`, `dependency-audit`, `installed-profile` (two),
`public-encoder-diagnostic` (two) and `python-compatibility`.

## CI and advisory auditing

Main/PR/manual foundation CI has bounded timeouts. It cancels only superseded
first-attempt runs for the same PR; reruns and non-PR runs are kept. Branch
pushes without a PR do not run a duplicate native build. Before starting the two
installed builds, `repository-policy` compares the SHA-256 of `uv.lock` with the
recorded hash in both the licence and native-component policies. A stale binding
identifies the policy file that needs review. Review the selected wheels before
updating either hash. Required checks are `repository-policy`, `renovate-policy`
and `installed-artifact`, plus the `acceptance` aggregate for advisory auditing
and disposable Compose execution. The installed-artifact check aggregates all
required Ubuntu/Python native matrix jobs (24.04/3.12 and 26.04/3.14) and fails
on incomplete required work; see [runtime support](runtime-support.md). Both
call one same-commit reusable verifier. The separate weekly/manual 3.13
compatibility workflow has no signing permission or required-check dependency;
its distinct artifacts are not admitted by the LTS signer. A manual 3.15
dependency-only probe does not extend support. Public diagnostics remain
explicit manual activities; concurrency queues them rather than terminating a
running supervised fixture.

The [dependency audit](../.github/workflows/dependency-audit.yml) runs on PRs,
pushes to main, the weekly schedule and manual dispatch. Each Python 3.12,
3.13 and 3.14 job queries PyPI separately for two sets of public package names
and versions. The same package can have different pins in the two environments.

| Input | Report |
| --- | --- |
| Locked core and retrieval runtime export | `dependency-audit.json` |
| [Hashed build requirements](../build-constraints.txt) | `build-dependency-audit.json` |

Both invocations use strict mode and require hashes without resolving,
installing or changing the audited packages. Either a finding or a collection
failure fails the job. The second audit runs even if the first fails.
Each job retains available reports together for 30 days. All three jobs must
pass for `acceptance` on PR and main runs. The audit uses no private inventories
or credentials. Development tools outside these inputs, native libraries and
models still need separate review.

Do not attach untrusted public PR jobs to private/self-hosted fleet runners.
Build, test, diagnostic and advisory jobs use read-only workflow tokens and no
persisted checkout credentials. The isolated main-push attestation job alone has
OIDC and attestation write permissions; it checks same-run evidence bytes without
checking out or executing repository code. Actions and images are pinned to immutable identities. Repository settings should enforce the action allowlist and
full action SHA pins, rather than relying solely on prose.

Note, 2026-12-24: GitHub
[workflow dependency lockfiles](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles)
are generally available and are not adopted here. The five allowed actions are
pinned by full SHA and run on node24 with no nested actions at those SHAs, so the
main gain would be the commit-reachability check. Lockfiles do not pin reusable
workflow calls. Revisit if a composite action is added. Adoption must keep the
full-SHA check in `scripts/check_repository.py` passing.

## Integrate by fast-forward

Move `main` to the reviewed PR head. This is the selected method. It creates no
commit, so `main` receives exactly the identities, messages and files that were
checked on the branch. PRs have been integrated this way since
[PR 90](https://github.com/rmednitzer/osint-workbench/pull/90) (2026-12-23). Almost
all earlier ones used GitHub merge commits.

| Alternative | Why it is not selected |
| --- | --- |
| Merge button or auto-merge | After the checks, GitHub creates a commit with an address from the account and a message that no branch check has read |
| Squash | As above. The commits that receipts name are also missing from the history of `main` |
| Rebase | Disabled. Every commit gets a new ID, so receipts no longer match |
| GitHub's branch update | By default, adds a GitHub merge commit to the branch. CI refuses that commit unless its address is approved |

1. Confirm that the PR targets `main`, that its review conversations are resolved,
   and that the required checks and CodeQL passed on the current head. Set `PR_HEAD`
   to the full ID of that commit.
2. Obtain the owner's approval for that commit. This page does not grant it.
3. Push from a clone with the
   [publication hooks](publication-privacy.md#protect-a-new-clone):

   ```sh
   git fetch origin main "$PR_HEAD" &&
     git merge-base --is-ancestor origin/main "$PR_HEAD" &&
     git push origin "$PR_HEAD:refs/heads/main"
   ```

4. Confirm that `git ls-remote origin refs/heads/main` prints `PR_HEAD` and that the
   `Verify foundation` run on `main` succeeds. Only this run signs builds. The PR run
   does not test the commit itself: it tests GitHub's test merge, which has another ID
   but the same files while the branch contains `main`. To test the commit itself
   before the push, start a manual run on the branch.

GitHub [refuses the push](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks)
while a required check has not passed. It marks the PR as merged as soon as `main`
contains its head,
[even if the PR did not meet its rules](https://docs.github.com/en/pull-requests/reference/pull-request-merges#indirect-merges).
That mark is therefore no evidence of passed checks.

If `main` has moved, the ancestor check fails and nothing is pushed. Merge
`origin/main` into the branch locally, with the approved identity and a reviewed
message, push the branch and wait for new checks. GitHub then creates a new test
merge, which can need a
[new address review](publication-privacy.md#review-a-single-test-merge). To undo an
integrated change, revert it through a new PR. Never move `main` back.

## Repository settings and recovery

The selected policy requires PR integration, current named checks, resolved review
conversations, no force push/deletion of main and enforcement for administrators.
It intentionally requires zero additional approving reviewers for a solo
maintainer; this does not remove the maintainer's review responsibility. Signed
commits and a second reviewer are not claimed. The selected integration method is a
[fast-forward](#integrate-by-fast-forward). The dated settings receipts are
observations, not permanent enforcement claims: the 2026-10-19 read-back found
squash and GitHub auto-merge available, unlike the original 2026-10-17 state. This
repair leaves their availability unchanged; it does not select squash or grant
automatic approval. Rebase remains disabled. Merged branches can be deleted
automatically while main remains protected. Branch updates are enabled but not used.

Allowed actions are checkout, upload-artifact, download-artifact, attest and setup-uv
at full SHAs; no other
third-party action is approved implicitly. Fork PR workflows require maintainer
approval for all external contributors. Workflow tokens cannot approve PR reviews; the isolated attestation permission
exception above does not grant pull-request or repository-content write access. Secret scanning/push protection and dependency alerts
remain enabled; private vulnerability reporting provides a confidential route.

The [2026-10-17 API receipt](testing/repository-settings.json) preserves the before
and read-back after states for this change. Settings are mutable service state.
A checked-in description alone is not proof
of enforcement: read back the actual APIs, inspect required check source app IDs
and record a dated receipt. Keep the before-state snapshot and change manifest
for recovery. Roll back settings only under authorized incident/change scope;
do not disable protection merely to merge blocked code. Reverting bot/CI config
must preserve usable required-check names or update the check policy deliberately.

The [merge-message successor receipt](testing/merge-message-settings-2026-10-19.json)
records a narrowly scoped settings repair after PR #23. Default merge and squash
messages now use the PR title and a blank body. PR titles still require review;
manual bodies and messages already stored when auto-merge was queued can override
these defaults. Review queued messages explicitly. Keep exact-message preflight
and post-merge scans; neither defaults nor a passing PR scan certify future Git
metadata. Rollback values are in the receipt, but restoring automatic PR-body
copying would restore the observed failure mode.

## Evidence retention

Since 2026-10-01 GitHub deletes workflow runs, checks and commit statuses once
they are older than the repository's retention period, at most 90 days for a
public repository (GitHub Changelog, 2026-08-27, "Actions retention will cover
checks, workflow runs, and statuses"). The configured period is a repository
setting; read it there rather than assuming a value. The oldest runs cited in
this repository's records were created on 2026-10-17. With the maximum period they
can disappear from 2027-01-15, and with a shorter one earlier. Run links in older
records may then stop resolving.

The [run export of 2026-12-24](testing/workflow-runs-2026-12-24.json) keeps the
facts of every run cited in tracked files at commit `e9482111`: workflow, event,
commit, jobs, conclusions, runner image, test totals and the digests printed in
the logs. Look up a run there when its link no longer resolves. The export copies
hosted observations. It is not a new test result or a signed statement, and it
holds no complete logs.

| Record | Lifetime |
| --- | --- |
| Workflow runs, job logs, checks, commit statuses | Repository retention, at most 90 days |
| Build, distribution, audit, Compose and signature-bundle artifacts | 30 days |
| Public diagnostic report artifacts | 14 days |
| Receipts committed under `docs/testing/` | With Git history |
| Signed attestations of main builds | Stored apart from runs; can be permanent |

Committed receipts and attestations are the durable evidence. An attestation
covers only successful main-push outputs and is useful only with the exact bytes,
so keep the artifacts and bundle elsewhere if they must be verified later.

A new receipt must contain the facts it relies on, not only a run link: run ID
and attempt, workflow, event, source commit, job names and conclusions, and the
relevant digests or results. A run that passed only after a rerun must say so.
Do not rewrite old receipts. If a claim depended on a page that no longer
resolves, say so in a dated successor note.

## Documentation maintenance

Review all tracked Markdown against current code, tests and STATUS. Check local
links/heading anchors mechanically and inspect commands/claims manually. Keep
historical test counts and ADR introductions bound to their original revisions;
add successor notes instead of rewriting them as current results. Stable S
references resolve in [references](references.md). Full E01-E51 scenario markers
remain distinct from implemented regression subsets.

An initial bounded type/security gate and source-bound build receipts now add to
these controls; see [CONTRIBUTING](../CONTRIBUTING.md) and
[build evidence](build-evidence.md). The [Python-profile SBOM](sbom.md) and
[licence evidence policy](security/dependency-licences.md) add bounded coverage;
full type coverage, native/OS/model supply-chain closure, legal redistribution
clearance, complete release assurance and the wider implementation
backlog remain open. Main-push attestations are separate from PR receipts and do
not establish operational runtime or independent quality.

The earlier runtime-compatibility increment updated SHA-pinned checkout,
artifact upload and setup-uv actions, pinned uv 0.13.1 and reviewed targeted
filelock/platformdirs patches. It retained the 1.x MCP API and native source at
that revision. [ADR-0039](adr/0039-mcp-v2-dependency-refresh.md) supersedes those
two retained selections with the MCP v2 and stable native-source transition.
Explicit compatibility review remains separate from routine bot scheduling and
release-age eligibility.

## Official guidance

- [Renovate PEP621 and uv lock maintenance](https://docs.renovatebot.com/modules/manager/pep621/)
- [Renovate configuration and release-age semantics](https://docs.renovatebot.com/configuration-options/)
- [Renovate repository-mode validation](https://docs.renovatebot.com/config-validation/)
- [Claude Code instruction imports](https://code.claude.com/docs/en/memory)
- [Codex AGENTS.md guidance](https://developers.openai.com/codex/guides/agents-md)
- [Copilot repository instructions](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions)
- [GitHub protected-branch controls](https://docs.github.com/en/rest/branches/branch-protection)

## Hosted security analysis

CodeQL default setup uses the extended query suite for Python and GitHub Actions,
with remote and local input sources. GitHub manages this generated workflow;
it is distinct from the SHA-pinned checked-in foundation workflow. Weekly analysis
and PR scans supplement local gates, and findings require source/authority review.
Do not describe a successful analysis run as proof of zero vulnerabilities.
A separate active main ruleset requires CodeQL with no bypass actors, blocking
qualifying errors and medium-or-higher security findings. This supplements the
existing required CI checks; GitHub documents limitations for diff coverage,
merge queues and Dependabot PRs under default setup. Inspect actual PR results;
this is not an all-history or universal dependency-PR guarantee.

Secret scanning, push protection, dependency alerts and private reporting remain enabled. Dependabot security-update
PRs are disabled; Renovate owns remediation PRs. Generic secret patterns are not available to this
personal public repository: a successful PATCH response still read back disabled.
Validity checks remain disabled because they contact issuing providers. Public
partner secret scanning can notify providers independently of that switch; no
private credential validation is part of this maintenance change. Local exact
private-value checks remain private and hosted scanning cannot replace them.

The [security-settings receipt](testing/security-settings-2026-10-18.json) records
observed controls, unsupported features and the initial CodeQL analysis. The
[publication/evidence ADR](adr/0036-publication-security-evidence.md) records the
trust boundary and rollback. Do not purchase a plan or move ownership merely to
turn an unavailable switch green.

The [initial CodeQL triage](testing/codeql-triage-2026-10-18.md) records actual
operator/test input authority for all 21 initial alerts, the manifest hardening
found during review, and a separate marker-race follow-up. Individual dispositions
do not suppress the query family or certify future callers.

The marker follow-up is implemented by [ADR-0037](adr/0037-inference-custody-python-sbom.md)
and [the custody protocol](inference-marker-safety.md). A successful scan does not
establish same-UID isolation or authorize removing an uncertain reservation.
Dependency PRs must update exact licence evidence through actual reviewed wheel
inspection, preserving unresolved outcomes. The maintained CycloneDX generator is
a locked development tool; its packages do not belong to the runtime inventory.

The [native evidence refinement](adr/0038-native-file-evidence-notices.md) adds an
exact recorded-ELF variant policy and a separate notice supplement, which now
carries only the tokenizers text.
Review actual wheel bytes before updating those variants; preserve unsupported
ABI distinctions and unresolved static/native/OS/model composition. V3 receipts
retain eight fixed files per leg, and the isolated main signer admits exactly
that set. The actual inline admission script is exercised by synthetic positive
and refusal fixtures, including optimization, substitution and wrong identities.

[ADR-0039](adr/0039-mcp-v2-dependency-refresh.md) governs the MCP v2 transition
and complete dependency refresh. The recurring Renovate dashboard stays open;
its pending items are reconciled by the bot after reviewed changes merge.
An updated lock also requires matching installed licence/native evidence,
modern and legacy protocol acceptance and fresh protected CI. Keep dated
currency observations separate from the revision-bound execution receipts.

An earlier documentation audit used the baseline
`d01f80ac88da50c9f826b1a15cb18c75bd1db75f`.
Its [foundation
run](https://github.com/rmednitzer/osint-workbench/actions/runs/39133727926) and
[CodeQL
run](https://github.com/rmednitzer/osint-workbench/actions/runs/39133727466)
completed successfully. (Successor note, 2026-12-24: these run links can stop
resolving; see [evidence retention](#evidence-retention).) Those execution
results supersede earlier pending-job statements for the merged code; dated
receipts and earlier tool inventories retain their original revision and scope.
Neither successful job status alone nor this prose proves zero open alerts,
current mutable settings, an operational deployment or complete programme
acceptance.


## Reproducible Copilot development setup

The checked-in setup workflow prepares the locked Python 3.12 retrieval/development
profile and a disposable PostgreSQL 18/pgvector service. It runs repository, lint
and static checks without downloading models or contacting inference providers.
The database credential is a public synthetic fixture, never an operational secret.
The agent receives its fixture DSN through GITHUB_ENV; this grants no fleet access.

This is an editable development environment. Full installed-wheel/native acceptance
still runs in the existing two-LTS verifier; native test-source preparation remains
explicit. Setup failure must be reported, because Copilot can continue after a
failed setup. A setup pass is not installed-artifact or semantic-quality evidence.

The publication gate rejects the Copilot cloud agent's commit identity, and that
agent's commit messages link session logs, which `AGENTS.md` excludes. Do not
merge an agent-authored branch. Reapply the reviewed change under an approved
identity on a new branch, or first change the identity policy through a reviewed
ADR.

Foundation CI calls the same disposable Compose workflow on PRs and main. The
manual entry still requires its acknowledgement; automatic execution is restricted
to fresh GitHub-hosted runners. No private runners or operational volumes are used.
The stable acceptance aggregate rejects missing, skipped, cancelled or failed jobs.
Main signing waits for this acceptance as well as existing foundation checks.
Revert through a reviewed PR; preserve required-check names during recovery.
