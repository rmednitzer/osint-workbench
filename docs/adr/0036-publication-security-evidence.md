# ADR-0036: Bind publication checks and build evidence to reviewed source

Status: ACCEPTED; runtime qualification partly superseded by ADR-0050. Date: 2026-10-18.

## Context and drivers

File and archive scans did not inspect new Git messages or identities. CI printed
artifact hashes without retaining the distributions. Formatting and tests did not
provide a type or static security gate. Hosted code scanning was not configured.
The threat is accidental disclosure, undetected unsafe changes, or evidence that
cannot be related to the actual tested source. These additions implement part of
the existing build/publication threat boundary; they do not close full release
assurance, independent quality evaluation or operational safety acceptance.

## Alternatives

| Option | Consequences |
| --- | --- |
| No change | Preserves the observed publication and evidence gaps |
| Strict typing of all modules and a complete release system immediately | Larger unrelated refactoring and difficult-to-review trust changes |
| Blanket scanner exclusions or unsigned hashes called provenance | Obscures meaningful findings and overstates evidence |
| Incremental enforced checks, retained artifacts and isolated main signing | Bounded coverage with explicit residual gaps; selected |

## Decision and verification

Scan explicit ancestor-to-HEAD commit metadata, with sanitized findings and
narrow, explicit reuse of identities already present in the reviewed base commit.
Private exact-value policy stays outside the repository and public CI. Scan source
and packages independently. Existing public history is not rewritten.

Apply the initial type gate to four named boundary modules and security lint to
application source. Review three exact heuristic exceptions at their enforcement
code. Prove that both tools reject actual negative controls. Existing native,
installed-wheel and database tests remain required on all three runtime profiles.

After those tests and archive scans succeed, retain wheel/sdist and an offline
source/runtime/hash/dependency-inventory receipt for 30 days. Verify the receipt by
recomputation. Declared licence metadata is not a legal disposition or a complete
SBOM. Do not call its ordinary checksum a signature.

Only a successful push to protected main can start the separate attestation job.
It downloads artifacts from that same workflow run and executes no repository
code. Only this job receives OIDC and attestation write permissions. PR and manual
runs retain unsigned evidence without signing authority. Retain the portable
signature bundle and verify it against the expected repository/workflow and
source revision. Pin the two artifact actions and expand the existing allowlist
only for them. GitHub's generated default CodeQL workflow is a separately managed
service, not a checked-in action-pin guarantee.

Enable CodeQL's extended Python/Actions queries with local and remote inputs;
triage findings against actual authority and callers. Never dismiss a finding
merely to merge. Keep hosted configuration/read-back evidence separate from test
results. Unsupported paid/organization features remain explicit limitations.

## Impact, residual risk and rollback

Blast radius is public repository metadata policy, development tooling and public
synthetic CI. Model-manifest input admission also rejects blocking/nonregular files with bounded,
sanitized errors; actual CLI and growth tests cover this review finding.
There are no schema changes, operational deployment, collection,
provider requests or pretrained model downloads. Hosted analysis/signatures depend
on GitHub and, for public provenance, Sigstore's public infrastructure. Retention
expires; this is not a package release or durable archival service.

Existing STPA publication constraints remain applicable: no private operational
inputs, no expansion of MCP authority and no inference that green tests establish
all programme requirements. Tool false negatives, runner compromise, undeclared
native components, licensing decisions and independent quality remain open.

Roll back through a protected PR while preserving required check names. Restore
settings from the dated sanitized before-state only under the applicable change
scope. Do not disable protections to merge. Previously public metadata and public
attestations cannot be made private by reverting a workflow.

## Successor context (2026-10-18)

[ADR-0037](0037-inference-custody-python-sbom.md) and
[ADR-0038](0038-native-file-evidence-notices.md) add maintained Python SBOM,
licence/native review and notices to the retained and signed evidence set.
[ADR-0044](0044-ledger-integration-boundaries.md) adds planned-message preflight.
The original plain-inventory and publication scope here is a baseline, not a
claim that it is the whole current evidence set or that historical disclosure
findings have been cleared.

## Runtime qualification successor (2026-10-19)

[ADR-0050](0050-required-lts-and-optional-python-profiles.md) supersedes the
three-profile merge/signing requirement with two native LTS profiles and separate
optional interpreter diagnostics. Earlier runtime fixes and source-bound evidence
remain valid for their named revisions. Package bounds remain `>=3.12,<3.15`.


## Consumer verification successor (2026-10-20)

Add a standard-library consumer for the existing v3 signed build set and run it
in a separate read-only job after signing. The no-change alternative leaves the
manual consumer procedure unexercised; checking only job status does not establish
consumer-side identity validation. The chosen command binds caller-supplied source
and run identities to verified manifests and artifact bytes, with bounded input
reads and exact set admission. It never executes artifact code. This extends the
existing publication boundary without granting signing, deployment or MCP authority.
Synthetic source/run/file/signature refusals and actual signed-main consumption
provide scoped evidence. Reverting the consumer must not merge signing and code
execution into one privileged job. Operational safety acceptance remains separate.

## Review of GitHub test merges (2026-12-24)

GitHub creates a temporary commit independently of the final merge. Treating
every address in earlier history as trusted would grant lasting exceptions.
Omitting the test commit would miss changes to its metadata. The
[single-object review](../publication-privacy.md#review-a-single-test-merge)
records the owner's decision for one public test author field through
an authenticated PR body edit. It supersedes the earlier base-identity reuse
rule. No address or credential enters the review receipt.

The owner must authorize disclosure before publication and check the actual
object privately. CI binds the receipt to that object using the existing
read-only event and checkout. It trusts GitHub's runner context. A compromised
owner or workflow can invalidate this assurance. A copied receipt, changed
tree, side commit or unsafe credit must fail the
[Git history tests](../../tests/test_commit_publication.py). Removing receipt
support restores exact list checks on all test commits. Reversion cannot
recall an object GitHub has already published.

## Static analysis scope (2026-12-31)

The four-module list left new modules outside the gate by default. Checking all
existing modules immediately would block unrelated work on unresolved typing
of parser bindings, optional dependencies, ledger rows and other inputs.
Mypy now discovers `src/` recursively. Each exact exclusion in
[pyproject.toml](../../pyproject.toml) records the remaining issue. Review it
by passing that file explicitly. Keep the existing type options and both
negative controls. A directory-wide exclusion would also hide new modules.

Extend Ruff security checks to the scripts that build, publish and exercise
the product. Reject unused and blanket suppressions. Review specific operations
in context, including trust in PATH and the scope of synthetic values. A
[discovery test](../../tests/test_repository_policy.py) checks that the gate
finds new files. The [maintainer procedure](../../CONTRIBUTING.md#bounded-static-analysis)
explains how to audit exclusions. Neither check establishes runtime safety.

A revert PR can restore the earlier scope. Previously installed hook snapshots
remain in their clones. Follow the [snapshot procedure](../publication-privacy.md#protect-a-new-clone)
if a byte comparison fails, including after a comment change.
