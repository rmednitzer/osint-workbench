# Publication privacy checks

`scripts/check_publication.py` checks tracked source files and, when requested,
wheel/sdist contents. Its explicit metadata mode also checks every commit newly
reachable from `HEAD` after a reviewed ancestor, including merged side-branch
commits. It reads complete raw author/committer headers and messages rather than
only subjects. Existing public history is excluded, not rewritten or certified.

```sh
python scripts/check_publication.py --base-revision "$REVIEWED_BASE_SHA"
```

Use an existing interpreter for concurrent review; do not synchronize another
task's installed-artifact environment. The base must resolve to a commit and be
an ancestor of the pinned HEAD. Missing/shallow history, an invalid base, malformed
commit encoding or limits fail the metadata check. Fetch the reviewed objects
deliberately before checking; the scanner does not fetch or access a remote.
Without `--base-revision`, `scanned_commits` is `null`: no metadata check occurred.
The base-selection decision is an operator/CI trust input, not something the
scanner can prove from a revision string. Selecting HEAD checks an empty range.

Run from a trusted checkout with trusted absolute directories in `PATH`. The
checker ignores relative program directories, disables Git's filesystem monitor
for its own reads and never requests a missing object from a remote. The default
check reports `source-inventory-refused` if it cannot read the tracked inventory.
This does not validate the Git installation or make arbitrary repository
configuration safe.

## Local source preflight

Before sharing a patch, staging changes or building a distribution, run
`.venv/bin/python scripts/check_publication.py --local`. Repeat it with
`--artifacts dist` against the exact built files. Scan the planned message and
the selected commit range separately or add those options to the same command.
These checks do not publish or stage anything.

| Report scope | Bytes inspected | Locate a finding privately |
| --- | --- | --- |
| `<index>` | Raw stage-zero blobs, regardless of unstaged edits | Entry in `git ls-files --stage -z` |
| `<worktree>` | Current files at the tracked paths | Same index order |
| `<untracked>` | New files Git would list without ignored paths | Entry in `git ls-files --others --exclude-standard -z` |

Positions start at 1 in each NUL-delimited list. Both names and contents are
checked. Never paste the lists into public diagnostics. A clean working file can
hide a staged disclosure and a clean index can omit new files selected by a
build. The default source check continues to inspect tracked working files.

`local-input-refused` means no complete source result. Check unmerged entries,
ignored tracked files, missing files, unselected roots, links, special files,
non-UTF-8 or NUL-containing content and changing inventories. Resolve the cause
in the private checkout and retry. Each inventory is capped at 4 MiB. The
combined path limit is 10,000 files, each at most 8 MiB, with separate 64 MiB
totals for the index and working files.

Choose a trusted, stable output directory for `--artifacts`. A path relative to
the current directory or an absolute path outside the checkout works. Use the
physical path without `..` components or symlinks. The checker opens each
directory in turn and reads the archives through that directory's descriptor.
An empty directory, a marker alone, a nonregular file or a detected replacement
during inspection fails the check. The optional `.gitignore` must contain exactly
one byte, `*`. A refusal reports a category without the artifact path.

Use a stable checkout. Comparing index and untracked listings before and after
the scan cannot lock the tree or rule out every concurrent substitution.
Ignored untracked files, separate repositories, unpublished commits and external
build inputs need separate review if selected for release. Keep private data
outside the build context. Bind a final decision to the exact reviewed revision
and artifact hashes, then repeat the checks if anything changes.

## Email identities and private policy

The allowlist in [the checker](../scripts/check_publication.py) is exact and
case-sensitive. It contains the generic identity used for local commits, the
repository owner's ID-based GitHub no-reply address, and the established
Renovate bot address. GitHub's system address is admitted only as a committer.
The checker evaluates both Git roles, detected addresses in names and messages,
and co-author credits. A familiar domain, a verified personal address or an
identity in the reviewed base cannot add an exception. The legacy
`--allow-base-identities` flag grants no additional access.

The source scan also checks Python literals split at the email separator.
These checks cannot establish identity ownership or detect every encoding or
way of assembling an address. Source fixtures and commit identities have
different requirements. Use synthetic data for tests.

Some Git clients and tools add co-author or attribution trailers, footers or
session links by default. Remove them before committing. In commit messages, the
required check reports an unapproved address as `metadata-email` and a link to an
unlisted host as `unclassified-url`.

## External links and credential patterns

In source scans, an external `http` or `https` link passes only in files under
`docs/` or named `LICENSE`, and only for a host in `DOCUMENTATION_HOSTS` in
[the checker](../scripts/check_publication.py). Commit messages and planned
messages use the same host list. The only other exceptions are a few fixed
entries in the checker (for example the lock file and test fixtures) and hosts
ending in `.invalid`. Root Markdown files and `.github` files therefore cite by
name and link to a page under `docs/`.

The publication scanner reports a fixed `credential-pattern` finding for these
recognizable forms without returning the matching text.

- Unlabelled, RSA, EC, OpenSSH, encrypted and DSA private-key headers, plus the
  PGP private-key block header.
- `sk-` keys, GitHub tokens with `ghp_`, `gho_`, `ghu_`, `ghs_` or `ghr_`
  prefixes, fine-grained `github_pat_` tokens and stateless `ghs_` installation
  tokens with an application ID and a three-part token.
- AWS access key IDs with the `AKIA` prefix.

These patterns do not validate or revoke credentials. A clean scan cannot
establish that a file is secret-free. If a real credential was published,
revoke or rotate it at the issuer. Removing text cannot recall earlier copies.
Existing Git hooks keep the scanner snapshot installed in that clone. See the
[hook refresh procedure](#protect-a-new-clone) before changing that snapshot.

## Protect a new clone

Git does not copy local settings or client hooks from a remote repository.
Start with a full clone. The two clone options below set only this repository's
defaults. Review the two scripts before installing them.

```sh
git clone --config 'user.name=Automated Contributor' \
  --config user.email=automation@example.invalid \
  https://github.com/rmednitzer/osint-workbench.git
cd osint-workbench
git rev-parse --verify 'refs/remotes/origin/main^{commit}'
```

An existing or hosted checkout needs three checks before installation. Setup
refusals now have fixed names; they do not echo the rejected input:

- If `git rev-parse --is-shallow-repository` prints `true`, run
  `git fetch --unshallow origin` first.
- Unset `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME` and
  `GIT_COMMITTER_EMAIL` in the shell that installs and commits. They override the
  clone's identity. `install` and `verify` require `Automated Contributor
  <automation@example.invalid>` for both roles.
- Run `install` and `verify` from the main working tree. Both refuse a linked
  worktree.

Confirm that the displayed commit is already public and trusted. Set
`PUBLIC_BASE` to that full ID. Never use an unpublished tip as the exclusion
boundary. In an existing clone, do the same check from the repository root.

```sh
python3 -I scripts/guard_commits.py install --base "$PUBLIC_BASE"
python3 -I scripts/guard_commits.py verify --base "$PUBLIC_BASE"
```

Installation sets the clone's Git name and email if absent. It refuses competing
local identities, alternate hook paths and conflicting hook files. It installs
private copies of the reviewed scripts and base in `.git/hooks/ow-publication`.
Before writing hooks or local settings, it validates the existing optional private
policy and the prospective effective author and committer. The intended local
identity may replace an absent local setting and an old global default; environment
and surviving command/worktree overrides remain subject to the same exact identity
checks. Invalid setup arguments, including unknown actions, receive a fixed refusal
without reproducing the argument.

The input preflight is not a transaction over configuration and files. An I/O
failure during installation or a concurrent change after preflight can leave a
partial setup; the actual identity and private policy are checked again afterwards.
Inspect and preserve that state before retrying. No automatic rollback or deletion
is performed.

| Fixed setup refusal | What to inspect |
| --- | --- |
| `setup-arguments` | Use `--help`; valid actions are `install` and `verify`, with `--base` |
| `setup-repository`, `setup-hooks-location` | Run at the main worktree root; inspect unexpected hook-directory links, including loops |
| `setup-shallow`, `setup-base` | Use full history and the exact reviewed public ancestor |
| `setup-hooks-path`, `setup-snapshot-link`, `setup-hook-path` | Preserve competing hook paths and links; do not overwrite them |
| `setup-local-identity`, `setup-role-override` | Inspect existing local user settings and explicit author/committer configuration |
| `setup-identity-config`, `setup-identity-override` | Inspect Git's config scopes; conflicting command/worktree user settings survive local writes |
| `setup-effective-identity` | Inspect author/committer environment overrides and the required automation name/email |
| `setup-policy-input`, `setup-private-policy` | Inspect the supplied private policy's readability/format or identity match privately |
| `setup-snapshot-input`, `setup-hook-content`, `setup-hook-mode` | Check the reviewed script inputs and existing snapshot/wrapper bytes or executable mode |
| `setup-write`, `setup-postflight-policy-input`, `setup-postflight-effective-identity`, `setup-postflight-private-policy` | Inspect and preserve possible partial installation and concurrent input changes |
| `setup-input` | An unexpected setup input was refused; inspect privately without copying it into public diagnostics |

The three executable hooks use that snapshot and the installer's Python
interpreter. Checking out a branch cannot replace those copies. No network
access, account update or global Git configuration change is part of setup.

- `prepare-commit-msg` checks the effective author and committer, including
  command-line and environment overrides. `commit-msg` also checks the message.
- `pre-push` checks the actual outgoing branch and tag tips together. It scans
  all commits outside the pinned public history, including merged work and
  intermediate file versions, even when the working tree is clean. It checks
  annotated tags pointing directly at commits. Unsupported objects, shallow
  history, missing data or excessive input stop the push. Deletions carry no
  new object. The hook does not trust a moving tracking branch as a baseline.

The hook allows up to 100 updates per push. The commit and source limits below
also apply. Review a new baseline before replacing a stale snapshot. Run
`verify` with the original ID after changing interpreters or upgrading the
scripts. To recover, preserve unrelated hooks and settings. Move only the
three verified wrappers and their snapshot to a private backup, then reinstall
from the reviewed version. Keep the approved local identity in place.

Verification compares the script bytes. Even a change confined to lint comments
in either reviewed script can cause `setup-hook-content` in an existing clone.
Compare the snapshot with the reviewed revision before using the recovery steps
above. Alternatively, keep the old clone intact and set up and verify a fresh
full clone at the reviewed revision with the approved public baseline.

## Before a GitHub pull request

[GitHub can create a test merge](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request)
when a PR is opened or updated. Its author can differ from the branch author.
A passing CI result arrives too late to prevent that object being created.

Use an approved identity for every commit the operation creates. An explicit
choice for the final merge cannot control a test merge created earlier. Review
[GitHub email privacy](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)
when relying on GitHub to choose an address.

The owner can optionally inspect the last commit identity using GitHub CLI.

```sh
python3 -I scripts/guard_commits.py check-web
```

This read-only diagnostic checks the owner and the repository's
[`viewerDefaultCommitEmail`](https://docs.github.com/en/graphql/reference/repos#repository).
It exits successfully when GitHub reports the owner's approved no-reply address
or the generic identity. It makes no requests for profile contact details,
other available addresses or email visibility settings. It prints no addresses
and changes no settings. Neither Git hooks nor CI require this command.

Client hooks can be bypassed. A separate clone, an API client or a web action
can operate without these checks. The last commit email cannot establish which
address GitHub will use next. Verify the resulting objects.
CI checks new history, including the test merge on PRs, and scans PR title and
body data directly from the event file. PR edits repeat the check. The
workflow does not request the owner's private account data.

The PR text scan checks addresses, credential patterns and private values but
ignores links, so it does not detect session or tool links. Run `--message-file`
on the planned title and body before submitting; see
[preflight](#preflight-planned-public-messages).

### Review a single test merge

Obtain permission for the specific public disclosure **before** opening or
updating the PR. Prefer an approved no-reply address. GitHub can retain a
test object after removing its ref. If you lack permission, stop before
publication. The following review happens after GitHub creates the object.

1. For an owner-authored PR in the same repository, read the current
   `refs/pull/<number>/merge` using GitHub. Privately verify GitHub's signature,
   owner attribution, exact authorized author address, system committer,
   base and head parents, message and head tree. Stop on any mismatch.
2. Compute the lowercase SHA-256 digest of the ASCII string
   `<repository ID>:<PR number>:<test commit ID>` without a newline. Use
   decimal IDs and the full lowercase Git object ID. No address goes into the
   receipt. The owner appends a blank line and the following line to the
   unchanged PR body, replacing `DIGEST` with that value.

   ```text
   Reviewed GitHub test merge `sha256:DIGEST`
   ```

3. Check the new run for that edit. The initial run can fail before review.
   CI checks the owner, event, PR ref, exact object, parents, unchanged tree,
   standard message and system committer. Only the author address field on
   that object has a separate review. Other identities, names, message text,
   private denials and all branch commits retain their normal checks.
   A different object requires a fresh review. Recheck the live ref and all
   required results before integrating the approved branch head.

Add the line with the owner's own GitHub login, in the browser or with GitHub CLI.
It must be the last line of the description, and the edit must change nothing else.
A cloud agent session can be unable to do this. In
[PR 96](https://github.com/rmednitzer/osint-workbench/pull/96) (2026-12-24) the GitHub
access of such a session put its own footer at the end of every description it
wrote, also behind the review line, and the check failed with `metadata-email`. Do
not enter the line from such a session. A line that the description already contains
does not count, so the owner then needs two edits: one that removes it and one that
adds it again. A footer above the line does not affect this check, but the rules keep
it out of PR text: remove it in a separate edit before you add the line.

The digest identifies the object. Authorization depends on the trusted
[Actions event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
and the owner's inspection. Local environment variables cannot establish
GitHub identity. Push checks and Git hooks never consume this receipt.

## External private checks

Maintainers may supply `OW_PRIVATE_DENYLIST` as an external private UTF-8 JSON
array of exact strings. Matching is case-insensitive over the original text and
overrides email admission, including the approved public identities. Keep this file
outside Git and public CI; do not upload it in support logs or artifacts. Public
CI uses generic pattern/email checks, never the private catalogue. The private
check remains a separately required local publication responsibility.
The final path component must be a regular file, opened without following a
symlink and with nonblocking admission. FIFOs, devices, directories and oversized
files fail before content reading. The opened descriptor is closed on rejection
and success; parent-directory custody remains the operator's responsibility.

Findings contain categories and commit object IDs, not matched names, addresses,
messages, Git stderr or the private-policy path/content. Git failures and invalid
private-policy files produce fixed failure categories. Existing source/archive
findings retain their ordinary relative-path diagnostics. Successful output is
not evidence that arbitrary text is anonymous or that every secret format is
recognized.

## Bounds and evidence

Metadata scanning admits at most 1000 new commits, 256 KiB per commit and 16 MiB
of total new raw metadata. Each native Git invocation has a ten-second timeout;
this is not a ten-second whole-command guarantee. Object size is checked before
reading raw content. Commit objects must decode as UTF-8 and contain no NUL byte;
unsupported objects fail instead of silently hiding message suffixes. The
external policy is bounded to 1 MiB, 10000 strings and 4096 characters per string.

Synthetic native-Git tests exercise new versus excluded historical metadata,
merged side commits, author/committer names and emails, full messages/trailers,
base-identity rejection and exact matching, denylist precedence, malformed commits,
invalid/nonancestor revisions, limits and redacted CLI failures. Those tests do
not establish a review of this repository's actual private identifiers.

The default source scan excludes Git notes, remote settings and prior history.
The optional hooks and PR workflow have the additional coverage described above.
Changing historical identities requires separate review and authorization.

Foundation PR CI explicitly selects the PR base SHA and fetches complete history.
Push CI uses the event's previous SHA; manual runs select `HEAD^`. A manual check
therefore covers only that selected range, not all unpublished branch history,
and cannot trigger the main-push signing job.

## Preflight planned public messages

Agent session/conversation links belong outside public Git metadata and PR
descriptions. A PR head can pass while a later merge message introduces new
metadata, as recorded in [the integration incident](testing/audit-remediation-2026-10-18.md).
Before creating a commit, PR or merge, scan its exact planned public text:

```sh
python scripts/check_publication.py --message-file "$PLANNED_MESSAGE_FILE"
```

The selected file must be a regular UTF-8 file of at most 256 KiB without NUL.
It is opened without following the final symlink and without blocking on special
files. Parent-directory custody and stability through publication remain the
operator's responsibility; the reader does not lock the selected file against
edits. Findings contain a fixed label and categories, never its path or content.
The external private denylist applies. Optional email trailers must use the
approved author identities. Base identities grant no exceptions. Public documentation URLs still
follow the existing host policy; this is not a ban on all reference links.

[Fast-forward integration](repository-maintenance.md#integrate-by-fast-forward)
creates no merge message. If you create a merge commit, for example to bring `main`
into a branch, pass an explicit reviewed subject and body. Scan the title and body
together, then use those exact bytes for publication; scanner success does not
bind a later file edit or a server-generated message. Preserve custody of the
file through use. Recheck the resulting merge metadata and main-push CI.
Preflight does not replace the full commit-range scan or automatically intercept
GitHub UI edits. Existing public history remains unchanged, and a passing new
range does not clear an earlier finding.

PR #23 also introduced public upstream release-note URLs in merge `02685c13`
when GitHub copied its PR body. The [settings receipt](testing/merge-message-settings-2026-10-19.json)
records their host categories and the exact message digest without reproducing
the body. Main-push repository policy failed as intended. Merge and squash
defaults now select a blank body; explicit overrides and already queued
auto-merge messages still need review. This does not clear that historical
finding, permit new URL hosts or change the scanner.

## Generated assurance files

After producer verification, scan the exact supplementary and final receipt sets:

```sh
.venv/bin/python scripts/check_publication.py --evidence assurance --evidence build-evidence
```

Each selected directory must contain exactly its four supplementary files or its
two final receipt files. Reads are bounded, no-follow and nonblocking; unknown,
missing, oversized, nonregular or invalid UTF-8 inputs fail. This scan checks
public-content policy; producer verifiers still own SBOM, native and receipt
semantics. Trusted operator-selected parent directories remain required.

The two literal Apache URLs in the notice supplement receive a generated-file
allowance only after the entire bundle matches independently rebuilt content
from the pinned source texts and current reviewed policy. Matching a filename
alone grants no allowance. Substituted content fails provenance and is still
scanned for private identifiers. No private-value file is uploaded to public CI.
