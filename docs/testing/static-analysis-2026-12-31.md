# Static analysis scope on 2026-12-31

SEC-14 concerns the files selected for analysis and the reasons for exceptions.
The [gate](../../scripts/check_static.py) at
`004d5ed31a115b30e20189ea4f5cbf7d2b7b4de2` passed locally on Linux with
CPython 3.12.14 and 3.14.4, mypy 2.5.0, Ruff 0.17.8 and pytest 9.2.0.
The two runs used the same application, scripts, tests and configuration.
The checks preceded the commit. The reviewed source bytes matched the commit.
The backlog draft and this evidence sit outside the analyzed files.

| Input | SHA-256 |
| --- | --- |
| [Project configuration](../../pyproject.toml) | `ad42507494f9b112ca81c2f46c3ed664879bf845f38f95dd02b8601cf95181dc` |
| [Lock](../../uv.lock) | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |
| [Static gate](../../scripts/check_static.py) | `981686094e043c1cc8b6a12f82b418a6b5aeee6d91bb5665ef36d57caf3f05fe` |
| [Discovery regression](../../tests/test_repository_policy.py) | `4cd060414a55c72f4973350edd7db6b47cd7b555e536948e8cf0ad206a497a8e` |

## Coverage and limits

- Mypy checked 33 of 49 application modules, including all four previously
  selected modules. Discovery starts at `src/`. Each of the 16 exact exclusions
  in `tool.mypy.exclude` names the pending issue. The
  [explicit all-file command](../../CONTRIBUTING.md#bounded-static-analysis)
  failed with 55 diagnostics in those 16 files on each interpreter. This check
  inventories remaining work. The passing gate still allows dynamic types and
  follows imports silently.
- Ruff checked the 49 modules and 17 scripts with the regular rules plus
  `S`, `PGH004` and `RUF100`. The initial script security review reported 27
  diagnostics. Each reviewed operation now has a specific code and an adjacent
  explanation. The 12 edited helper scripts outside the gate itself had the
  same Python syntax trees as at `4e4e8c1c`. Changed comments can still affect
  [byte-pinned hooks](../publication-privacy.md#protect-a-new-clone).
- In a disposable copy on each interpreter, the normal gate succeeded before
  and after five independent refusals. It rejected a wrong assignment in a new
  module, dynamic evaluation in a new script and in a new module, a blanket
  suppression and an unused suppression. These probes ran static analysis
  without executing the sample code. The regression keeps both discovery
  cases in the test suite. Both original negative controls remain required.

## Behavioral checks

Against `4e4e8c1cae0fb76689b526238cf255cb1f6ece8c`, 129 synthetic scorer
inputs in each of two modes gave 258 byte-identical before/after comparisons
on each interpreter. Across interpreters the inputs matched. Only the recorded
Python version and corresponding checksum differed in opt-in receipts.

The targeted source selections passed 758 tests on 3.12.14 and 224 on 3.14.4.
A separate 3.12.14 run of the full non-integration selection in an isolated
Linux filesystem passed 1,873 tests. It skipped 31 reader checks without
PostgreSQL and deselected 796 integration cases. No installed, database or
service acceptance follows from this source run. The two installed LTS profiles,
build and publication checks still qualify each proposed revision separately.
