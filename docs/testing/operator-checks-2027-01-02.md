# Job recovery and service checks, 2027-01-02

**A refusal can leave earlier effects unchecked.** At the attempt
limit, [requeue](../../src/osint_workbench/jobs.py) stopped before
checking a provider attempt. A separate [template comparison](../deployment.md#offline-template-comparison)
caught a changed command argument but ignored an extra local drop-in.
Both observations matter before restarting work.

## Tested inputs

| Input | Value |
| --- | --- |
| Commit | `ac36031f903e07d383712549993a3186a386c9a4` |
| Git tree | `ecc2234818d9181f73aef1cc7f3ba6469bf171f8` |
| Application wheel SHA-256 | `fcaf3bbdeef81b8ccfa76c5a08fbe5bda004b7675b8540b718e54c61dd69b043` |
| Template tree at `config/systemd` | `7f7d54feecb88c27ffda5af2e9a78ccd36d1b042` |
| Local tools | CPython 3.12.14 and 3.14.4, pytest 9.2.0, systemd 257.13 |

The local wheel matched both distribution archives and both build
evidence archives from the main build. The checks used read-only
wheel contents and package metadata with existing locked dependencies
in isolated processes. Each interpreter produced the results below.

## What did a requeue check?

The installed CLI ran against a recording connection with synthetic
rows. Of 22 requeues, 20 refused without requesting a write. Two
requested a return to `ready` and a `requeued` event at the existing
attempt. In seven cases the final attempt was five of five. Each
requested only the job row lock and reported `JOB_ATTEMPTS_EXHAUSTED`.

With one attempt left, those same cases distinguished an unknown
local outcome, interruption by restore, open remote exposure, a
chunk conflict, a hidden document and a superseded enrichment.
A restored chunk job on a visible older version could return to
`ready`. The [failed-job procedure](../operational-profile.md#failed-jobs)
keeps the original effect and authority checks separate.

A worker handling an expired lease could claim attempt five after
attempt four. After attempt five it recorded `ATTEMPTS_EXHAUSTED`
without a new claim. Three chunk CLI calls and five Python enrichment
enqueues preserved terminal jobs on an exact repeat. Changing only
the data class or only the generator changed the enrichment key.

The recorder exercised the decision order. It did not execute SQL
or test concurrent transactions, provider charges, process termination
or receipt custody. The CLI parser accepted 13 command examples and a
filtered job list and refused four invalid inputs. Parsing examples
dispatched no work.

## Which service checks detected a change?

All 30 tests in [the template policy](../../tests/test_systemd_policy.py),
[deployment diagnostics and parsing](../../tests/test_deployment.py) and
[offline comparison](../../tests/test_deployment_templates.py) passed.
The first Python 3.12 run lacked a private `/run`. Four native parser
cases failed before checking the units. Providing an empty in-memory
`/run` inside the isolated environment resolved all four.

For each control, start with fresh copies of the ten units and both
drop-ins. Compare the policy against the altered templates. Stage the
shared drop-in for both collectors and the credential drop-in for the
API collector. Run `systemd-analyze verify` with an isolated root,
target stubs and an empty executable marker. Compare the staged files
against unchanged references with all six offline profiles.

| Change to the disposable copy | Template policy | Native parser | Offline comparison |
| --- | --- | --- | --- |
| No change | Passed | Passed | 13 matches |
| Repeat `PrivateTmp=yes` in the feed collector | Refused | Passed | One change |
| Reduce worker `TasksMax` from 16 to 15 | Refused | Passed | One change |
| Reduce the feed timer jitter from 15 to 14 seconds | Refused | Passed | One change |
| Repeat `StateDirectoryMode=2750` in the sharing drop-in | Refused | Passed | Two changes |
| Reduce `collect --max-sources` from 32 to 31 | Passed | Passed | One change |
| Add a local drop-in with `TasksMax=31` to the staged feed service | Unchanged references | Passed | 13 matches |

The sharing drop-in has two installed copies. The extra local drop-in
has no entry in the six profiles. Inspect the complete loaded unit
and all overrides before relying on [confinement](../deployment.md#confinement-limits).
No unit was loaded or started. The checks used no live provider,
database, service credential or privileged deployment fixture.
