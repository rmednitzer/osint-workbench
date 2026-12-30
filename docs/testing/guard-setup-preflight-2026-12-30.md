# Clone-local setup preflight — 2026-12-30

At code commit `17bbcfde8b5529aed2ebea86ecc96848e2a14ed1`, the SEC-10 setup
input checks passed all 48 selected actual Git-entry-point cases on both required
Python runtimes. This receipt binds that code revision; the later Markdown revision
and hosted integration still need their own final gates. The broader local source
run remains non-green, with the reproduced host failures and database gaps below.

## Exact code and targeted checks

The parent is `0096797b2fee3992a4e1403d275da03712485635`. Only
[`scripts/guard_commits.py`](../../scripts/guard_commits.py), SHA-256
`5e57c44196e0f0fefccc13524afcd42596f99809745bca633c6681210bc2e415`,
and [`tests/test_guard_commits.py`](../../tests/test_guard_commits.py), SHA-256
`2342ddf2bf33e4f1605dce4b29181a5380e0e6c17fa35080d7f50944fe0d5fec`,
changed in the code commit. The lock remains SHA-256
`de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d`.
No application, SQL, CI, dependency, policy-file or packaged README change is part
of this fix.

| Actual serial code-commit run | Cases | Pytest | Wrapper |
| --- | ---: | ---: | ---: |
| CPython 3.12.14 / Git 2.56.1 | 48 passed | 9.59 s | 10.927 s |
| CPython 3.14.4 / Git 2.56.1 | 48 passed | 12.53 s | 13.519 s |

Both targeted runs had zero failures, errors, skips or warnings and unchanged
source hashes. Their counts overlap the source run below; they are not added into
a global pass total. The helper is delivered as reviewed checkout scripts, and
these are its real entry points, not a substituted installer or database fixture.

The tests invoke `python -I -B scripts/guard_commits.py install` and `verify`,
actual installed hook subprocesses, ordinary Git commits and pushes to newly
created file-only synthetic remotes. Each fixture supplies a synthetic
`GIT_CONFIG_GLOBAL`, disables system config and confines transport to `file`.
HOME and CODEX_HOME remain inherited, with no operator Git configuration selected
for fixture subprocesses. No operator private denylist or real hook refresh was
used. Only authored synthetic private-policy data was supplied in those cases.

Ruff 0.17.8 check/format, repository, static and separately run local publication
checks passed at the exact code bytes before commit. The completed code-commit
source/artifact/one-commit/message publication scan reported zero findings.
The dedicated source environment's post-test inventory retained all 103 locked
versions and METADATA hashes, with 12,605 verified hashed RECORD entries and no
errors. These facts do not qualify a new dependency or native component.

## Discriminating cases and limits

- Fresh clones with an old unapproved global default or no global identity install
  the intended local automation identity. Repeated install/verify and normal
  commit/file-only push keep their positive checks. An approved command-scoped
  identity remains usable.
- Author/committer name/email environment overrides, including one explicitly
  empty author email, refuse before hook/config writes. Conflicting and explicitly
  empty command/worktree user settings also refuse before their values could be
  hidden by a prospective command-scoped identity probe.
- Invalid synthetic private-policy JSON and a valid policy matching the
  prospective identity refuse before writes. Setup argument canaries are not
  repeated in output; help remains available.
- Competing hooks, alternate paths, local identities, dangling hook links and a
  cyclic hooks-directory link retain fixed safe refusals. The cyclic fixture
  retains its original default hooks by rename within its new disposable repo;
  the absent-hooks positive also retains its sample hooks by rename. The explicit
  non-symlink check preserves support for a genuinely absent hooks directory.
- Negative cases independently compare exact local config bytes, hook node
  types/modes/ownership and file bytes without following links. Worktree config
  is checked separately. Names identify refusal classes, not their data.

Input validation precedes the installation's hook/config writes. The real effective
identities and same optional private policy are checked again after writes. A
concurrent change or I/O failure during installation can still leave partial
setup. Inspect and preserve those effects before retrying; no automatic deletion,
repair or rollback atomicity is claimed.

The old source-ordering defect is established directly in the old guard. Ten new
regressions failed against old guard SHA-256
`5b6cb479b086102b6f9c962234eee6798aa87b97ac516df31826f1056672fb5e`
at their expected-code assertions, before their later no-write assertions ran;
the failure count alone is not a completed before/after state oracle. A separate
poststate observation found ten distinct new synthetic case repositories with
that exact old guard in private snapshots, executable hook wrappers and the
automation identity in local config. This is poststate existence evidence, not a public disclosure or
arbitrary-I/O atomicity claim.

An earlier cyclic-path candidate passed on 3.12 but failed its actual 3.14 control
because non-strict resolution returned the unresolved loop and reached
`setup-write`. That trial remains failed and retained. The explicit hook-root
symlink check fixes this without strict resolution or a weakened assertion; both
runtime selections above passed after the change.

## Broader source run and retained failures

The first full nonintegration source trial at this code commit used `/var/tmp`
staging and reported 1,818 passes, 34 failures, 31 skips and 794 deselections
(148.00 s pytest; 149.928 s wrapper). That location was a qualification-harness
mistake: the existing credential custody rule accepts the exact root-owned sticky
`/tmp` exception, not the alternate writable ancestor. It caused 30
credential-dependent failures: 28 explicit `CREDENTIAL_UNSAFE` failures and two
policy assertions. No credential guard or source code was changed to correct it.

One actual credential positive then passed under a newly owned private child of
`/tmp` (0.06 s pytest; 1.167 s wrapper). The complete corrected source invocation,
`pytest -m 'not integration' --import-mode=importlib` with its other recorded
bounded options, reported **1,848 passed, four failed, 31 skipped and 794
deselected** (145.31 s pytest; 147.26 s wrapper). All 30 earlier credential-dependent
case IDs actually passed in that corrected full run.

The four remaining failures are the four parameter variants of
`test_systemd_reference_units_native_verifier`. A separate current-host control
at the unchanged parent commit, with application/config/selected-test bytes proven
identical to this code commit, reproduced all four failures (0.12 s pytest;
1.068 s wrapper). The actual systemd verifier could not create `/run/systemd/`
because permission was denied, so this host did not qualify the unit-verifier
cases. The 31 reader-authority cases skipped because no isolated PostgreSQL was
configured. Integration is not verified by those skips. The full source run
remains non-green; no source failure or skip is erased by the targeted passes.

An earlier precommit publication invocation returned `local-input-refused`.
Unverified: parallel static-cache creation may have changed the local inventory;
no captured trace establishes the cause. The unchanged checker subsequently passed
when run separately at the final code bytes, and the committed source/artifact
publication scan also passed. All original/superseded trials, logs, JUnit, source
snapshots and synthetic temporary outputs remain private and retained.

## Build and evidence bindings

An offline, hash-constrained isolated uv 0.14.0 build of this exact code commit
completed successfully. Its safely checked source archive contains all 517 tracked
files plus PKG-INFO, including the exact guard/test bytes above, and is SHA-256
`2a160b18bcee3546e27ef9df0762cc77d059b0b4a9c0caba6f50a975e0d85d7f`.
The fresh 77-member wheel is byte-identical to the existing application wheel,
SHA-256 `51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
Both wheel RECORDs verify, full METADATA/Apache-2.0 licence bytes remain unchanged,
and the wheel has no ELF member. This is no new legal or native clearance claim.
The later Markdown revision still requires its own rebuilt/scanned artifacts.

| Private record | SHA-256 |
| --- | --- |
| Guard result, CPython 3.12.14 | `d030de7be55da69c7ddf9826d21165c20ad205e76ad7fe95d681be4dda8ca5e3` |
| Guard result, CPython 3.14.4 | `e5975e29234134f0a30feefc782dfca2f5532ebb1f9196c1d74d57afd42a9eee` |
| Corrected full source result | `160937b64b798c0d00424c9afc399de0d0a4bce9617eac699b4530efec14607d` |
| Current-host parent control | `681ac13dc5a30df190d755bf9384d05ee01696d4fb46e7909e86ae9108b75570` |
| Source-trial disposition | `9dcab48192ca1fcabe32428eef47735237eae02e07fb3642ca41d77f14206160` |
| Code-commit build verification | `f2f24694bfeeff175ac896d3aa8d9981ca8de325164d7ede9dcbcb7cea20c20e` |
| Committed source/artifact publication output | `78c1b52190bbe42c884109e72a84a3360df210d29fc9404800eeb6a2c1b01574` |

These bind private records; unrestricted diagnostics, fixture paths and
configuration values are not published here.

Existing clones keep their installed script/scanner snapshots. Updating or
reverting repository files does not refresh them. Follow the reviewed
[hook recovery procedure](../publication-privacy.md#protect-a-new-clone), preserving
unrelated hooks/settings and backing up only the verified selected wrappers and
snapshot. This change performs no real refresh as a side effect.

The historical [2026-12-24 audit](repository-audit-2026-12-24.md) stays unchanged.
This dated successor addresses its SEC-10 setup observation only. Optional web
checks, publication allowlists, metadata checks, outgoing-history scans and GitHub
exact-object disclosure review keep their existing contracts. Complete required
hosted LTS/native and acceptance gates, final-revision source/build/artifact/privacy
checks and the new exact test-merge owner receipt remain required before
integration; main needs its own fresh gates afterwards. No future PR/main result
is claimed here.
