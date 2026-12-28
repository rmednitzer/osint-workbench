# Dependency licence evidence and outstanding dispositions

This review accounts for the 47 installed Python distributions in the locked
runtime plus retrieval profile on 2026-12-28. It includes the Apache-2.0
application. It is an engineering inventory of declarations, shipped texts and
remaining work, **not legal approval or a redistribution clearance**.

[The machine-readable policy](dependency-licences.json) records exact versions,
publisher `License-Expression` separately from text summaries, wheel-relative
METADATA/licence paths and SHA-256 hashes. Twelve distributions have no
`License-Expression`; that does not mean they have no licence. Eleven ship relevant texts.
On 2026-12-14, review of 22 replacement wheels for 14 packages verified archive
hashes, RECORD entries, licence files and ELF inventories. Flatbuffers 26.12.11
now includes the Apache-2.0 text. Its SHA-256 matches the retained upstream copy.
Tokenizers 0.23.3 still requires the separate upstream notice.

## Evidence and verification

The [SEC-3 wheel review](../testing/sec-3-build-wheel-2026-12-28.json)
compares all 73 members with the wheel from main run `52229010094`.
Only the Hatchling generator version in WHEEL and its RECORD entry changed.
The installed METADATA and licence text retain their previous hashes.

The [review for numbers in the quotation](../testing/quoted-numbers-wheel-2026-12-25.json)
covers the application wheel of [ADR-0079](../adr/0079-numbers-in-the-quotation.md). It
compares all 73 members with the signed main build of `592b7ab3`. Two application modules
and their RECORD entries changed. METADATA, licence text and the empty ELF set are
unchanged.

The
[review for streamed checkpoints](../testing/streamed-checkpoints-wheel-2026-12-25.json)
covers the application wheel of [ADR-0078](../adr/0078-streamed-checkpoints.md). It
compares all 73 members with the signed main build of `ff31254b`. Nine application modules
and their RECORD entries changed. METADATA, licence text and the empty ELF set are
unchanged.

The [review for core schema 16](../testing/core-16-wheel-2026-12-25.json) covers the
application wheel of [ADR-0071](../adr/0071-feed-entries-and-block-breaks.md) to
[ADR-0075](../adr/0075-holds-after-retirement-and-capacity-report.md) and
[ADR-0077](../adr/0077-closure-purge-and-run-history-pruning.md). It compares the 71
members of the signed main build of `0a73d756` with 73 candidate members. Core migration
16 and the module `collection_history.py` were added. Fourteen application modules, the
README inside METADATA and the RECORD entries changed. Putting the baseline README back
reproduces the baseline METADATA. The metadata headers, dependency ranges, licence text
and empty ELF set are unchanged.

The [text storage review](../testing/text-storage-limits-wheel-2026-12-25.json) covers the
application wheel of [ADR-0070](../adr/0070-text-storage-limits.md). It compares the 70
members of the signed main build of `bac6dafb` with 71 candidate members. Core migration
15 was added. Eight application modules, the README inside METADATA and the RECORD
entries changed. Putting the baseline README back reproduces the baseline METADATA. The
metadata headers, dependency ranges, licence text and empty ELF set are unchanged.

The [readiness review](../testing/readiness-before-claim-wheel-2026-12-24.json)
covers the application wheel of [ADR-0069](../adr/0069-readiness-before-claim.md). It
compares all 70 members with the signed main build of `0dd3fa53`. Eight application
modules and their RECORD entries changed. METADATA, licence text and the empty ELF set
are unchanged.

The [2026-12-24 documentation review](../testing/audit-documentation-wheel-2026-12-24.json)
covers the next application wheel. It compares all 70 members with the signed main
build of `e9482111`. Only the README inside METADATA and its RECORD entry changed.
Putting the baseline README back reproduces the baseline METADATA. The metadata
headers, dependency ranges, licence text and empty ELF set are unchanged. The two
members added since the review below are the domain observation module and its
migration.

The [statement-time read review](../testing/statement-time-wheel-2026-12-23.json)
covers the subsequent application wheel. The briefing and vector index modules
and their RECORD entries changed. All 68 members were checked in both wheels.
The licence and METADATA bytes match the preceding review.

The [2026-12-23 application review](../testing/scoped-reads-wheel-2026-12-23.json)
compares all 67 baseline and 68 candidate wheel members. It verifies both RECORD
inventories. Substituting the baseline README exactly reproduces the previous
METADATA. The metadata headers, dependency ranges, shipped Apache-2.0 text and
empty application ELF set are unchanged. Registry evidence and outstanding
licence and notice obligations retain their previous dispositions.

The [2026-11-16 lock-maintenance review](../testing/lock-maintenance-2026-11-16.json)
inspects 19 changed locked wheels across 13 packages, including nine runtime or
retrieval packages. Every old/new archive digest was checked against its lock.
The supported CPython 3.12–3.14 manylinux x86_64 variants were inspected for
complete shipped licence evidence and ELF file sets. Python minima remain
compatible with 3.12; installed/native CI must independently establish behavior.

NumPy 2.5.5 changes its aggregate notice to describe libgfortran as statically
linked into OpenBLAS and removes the separate libquadmath notice. ONNX Runtime
1.32.0 replaces its Intel MKL notice with a ggml MIT notice; its main MIT text is
unchanged. These are observations of shipped publisher notices, not proof of
complete static composition or redistribution clearance. Psycopg-binary 3.3.9
also changes its bundled ELF set; the exact complete variants are refreshed.
All existing unresolved legal, native-closure and notice obligations remain.

The runtime-diagnostics change adds operator guidance to the README embedded in
the application's wheel METADATA. Replacing only that new README payload with
the preceding README reproduces the recorded baseline METADATA hash exactly;
the metadata headers, declared Apache-2.0 expression and complete shipped licence
text are unchanged. The application-only metadata evidence and reviewed local
wheel identity are refreshed after that byte comparison. Registry dependencies,
licence dispositions and unresolved native/notice obligations are unchanged.

The MCP 2.3.0 refresh uses a newly built application wheel and frozen,
no-development runtime plus retrieval installation on CPython 3.12/Linux x86_64.
It reviews 67 archives: 30 standard-ABI/compatible-ABI3 manylinux x86_64 native
registry wheels, 36 universal registry wheels and the application wheel. Every
registry archive was rechecked against the current lock's SHA-256 before
inspection. All supported archive METADATA/licence evidence sets agree with the
installed proofs; the policy records 116 referenced files and exact reviewed
archive identities.

Compared with the prior 49-distribution review at source `331d597`, MCP changes
from 1.30.0 to 2.3.0 and filelock from 4.2.1 to 4.2.2. New dependencies are
mcp-types 2.3.0 (shipped MIT text, no `License-Expression`) and opentelemetry-api
1.45.1 (declared and shipped Apache-2.0). MCP and filelock licence-text bytes are
unchanged. HTTPX 0.28.1, httpx-sse, pydantic-settings and python-dotenv leave this
closure; the distinct HTTPX2 distribution remains. Their old review is retained
in Git history, not represented as a current installed dependency. The exact two
upstream-only notice supplements and unresolved native obligations remain.

The subsequent scheduled lock refresh replaces Starlette 1.8.0 with 1.9.0.
The selected universal wheel's locked SHA-256 was verified before inspecting its
METADATA and complete shipped BSD-3-Clause licence. Its declared expression,
Python minimum (3.11), dependency requirements and licence-text bytes are unchanged;
the version-bearing METADATA bytes change. The exact archive and evidence records
are updated; the distribution and archive counts above remain unchanged. The
[upstream release](https://github.com/Kludex/starlette/releases/tag/1.9.0)
changes TestClient streaming/cancellation and URL, header and host handling.
Compatibility remains subject to the required installed/native CI profiles.
This review does not close any existing notice or native-closure disposition.

The subsequent certifi 2026.10.18 refresh reviews its selected universal wheel's
METADATA and unchanged shipped MPL-2.0 notice after verifying the lock hash. It
still has no `License-Expression` and requires Python 3.7 or newer. Its CA bundle
matches [upstream commit 5cb238c](https://github.com/certifi/python-certifi/commit/5cb238caeeb6c30ec1a7309ad3e16a5aa7b10ce8)
byte-for-byte (SHA-256
`d87887200c9a705dccc937b9b83b5e67e47024c4a4b7f9dd15700c72e0f55453`).
Certificate-fingerprint comparison finds 117 roots versus the prior 121: four
emSign roots removed, none added. Connections relying solely on those roots can
fail verification; no custom trust exception or TLS bypass is introduced. Existing
notice/source obligations remain unresolved as stated below. This comparison
establishes the selected bundle change, not independent certification of CA trust.

The [2026-10-19 lock-maintenance review](../testing/lock-maintenance-2026-10-19.json)
checks filelock 4.2.3, httpcore2/httpx2 2.14.0, jsonpointer 3.3 and
platformdirs 4.13.5 against their exact locked universal wheels. Complete shipped
licence texts are byte-identical to the preceding versions. Version-bearing
METADATA and archive identities change. Only filelock, httpcore2 and httpx2
belong to the 47-distribution runtime/retrieval policy; jsonpointer and platformdirs
are development dependencies and have separate archive review records in the
receipt. Jsonpointer has no declared expression; its shipped BSD-3-Clause text
was inspected rather than inferred from that absence. Runtime archive counts,
native variants and unresolved notice obligations remain unchanged. None of
these updates requires Python newer than the application's 3.12 minimum.

Historically, the initial review inspected 31 manylinux archives: 30 supported
standard/ABI3 archives and one additional unsupported free-threaded CPython 3.13
ONNX Runtime archive. The current review admits only the 30 supported native
archives. No free-threaded, musl, Windows, macOS, other architecture or source-build
support follows from those inspections. Hashes establish byte identity, not
publisher truth, completeness of notices or legal compatibility.

`locked_wheel_sha256` lists registry candidates present in the lock, including
platforms outside this review; it is not a list of inspected artifacts. The
separate `reviewed_native_wheels` list identifies current inspected native wheels;
`reviewed_archives` also accounts for universal and application archives.
The application's recorded wheel hash identifies the baseline used for review;
future builds can change application code while preserving its licence evidence.
The build receipt separately binds each actual build artifact.
The locally built application has no registry-wheel candidate in `uv.lock`;
its review identity belongs only in `reviewed_archives`. The alignment successor
removes a stale application-only `locked_wheel_sha256` field rather than implying
that the old local wheel was locked from a registry.

Run with the dedicated runtime interpreter, not an environment containing test
or SBOM-generation tools:

```sh
/tmp/ow-evidence/bin/python scripts/check_licences.py --policy docs/security/dependency-licences.json --output assurance/licence-review.json
```

The output parent must already exist and the file must not exist. The verifier
requires the exact distribution set and versions, publisher expressions, and a
complete matching reviewed set of METADATA/licence hashes. An upgrade, missing
file, changed text or additional distribution fails. A deliberate policy update
requires reinspection. If future platform evidence differs, add a complete
reviewed variant rather than combining individual matching files across wheels.
The report emits only fixed scope/status fields, package names/versions and policy
hash; it does not copy contacts, full licence texts, paths or arbitrary metadata.
A zero exit means the exact installed evidence is accounted for, including its
explicit unresolved outcomes. It never means every distribution is cleared. Input
reads refuse final-component symlinks and nonregular files and are byte bounded;
the operator must protect parent directories and the environment throughout the
check. The output uses exclusive creation but does not establish parent-directory
custody or an atomic snapshot of every inspected file.

### Review a changed application wheel

An edit to README.md, to LICENSE or to a bound in `project.dependencies` or
`project.optional-dependencies` changes the METADATA or licence file of the
application wheel. This verifier then fails until the change is reviewed:

1. Build the baseline wheel from a clean checkout of the exact base commit and the
   candidate wheel from the finished change. Use the same uv version and
   `build-constraints.txt` with `--require-hashes` for both.
2. Compare every member and verify both RECORD inventories. Explain each changed
   member. After a README edit only METADATA and RECORD may differ, and the baseline
   README put back into the candidate must reproduce the baseline METADATA.
3. Add a dated receipt `docs/testing/SUBJECT-wheel-DATE.json` with both wheel
   digests, the changed members and the limits of the comparison.
4. In `dependency-licences.json` update the METADATA digest and size, after a LICENSE
   edit also the digest and size of the application's licence text, the application
   digest in `reviewed_archives` (the candidate wheel), `review_date` and
   `review_history`. In `native-components.json` update the application archive digest
   (the candidate wheel), `review_date` and `review_history`. A changed dependency
   bound also changes `uv.lock`: record its new SHA-256 as `lock_sha256` in both files.
5. Add a short paragraph here and in [native components](native-components.md).
6. Commit the change. Then run `check_licences.py` and `check_native.py` against a
   runtime plus retrieval environment without development dependencies that holds the
   candidate wheel. Follow
   [generate and verify](../build-evidence.md#generate-and-verify). Outside GitHub
   Actions, set `OW_EVIDENCE_RUN_ID` and `OW_EVIDENCE_RUN_ATTEMPT` to positive
   integers.

Any later README edit repeats all steps, so finish the text first.

The 2026-10-19 filelock 4.2.4 lock refresh verifies the selected universal wheel
against its lock SHA-256, then inspects its complete METADATA and shipped MIT
licence. The licence text is unchanged from 4.2.3; the version-bearing METADATA
and archive identity change. Its Python minimum remains 3.11. Exact evidence is
updated without closing any unresolved notice or native-closure disposition.

## Conditions requiring action

The [2026-10-20 lock-maintenance review](../testing/lock-maintenance-2026-10-20.json)
inspects httpcore2/httpx2 2.15.1 and development-only jsonpointer 3.4 against
their exact old/new locked wheels. Complete shipped BSD licence/attribution
texts are unchanged. HTTP package Python minima rise to 3.11, below the project's
unchanged 3.12 minimum; their only dependency change is the matching httpcore2
version. The reviewed HTTP code initializes Linux system trust once per SSL
context; jsonpointer adds opt-in missing-path creation. Changed source members
match their upstream release commits. Runtime metadata/archive evidence is
updated without closing existing notice, native or legal dispositions.

| Evidence family | Engineering disposition before redistribution or modification |
| --- | --- |
| MIT, MIT-0, BSD variants, ISC-like or zlib notices within included texts | Preserve the applicable notices and disclaimers; inspect each actual text for endorsement, attribution and modification conditions. Do not replace them with the application's Apache licence. |
| Apache-2.0 application and dependencies; dual Apache/BSD packages | Retain the licence and applicable notices, record modifications where required, and carry any applicable NOTICE material. Review patent and chosen dual-licence terms. A top-level expression does not establish the terms of embedded components. |
| PSF-2.0 declarations in feedparser-sgmllib and typing-extensions | Preserve their shipped licence terms and notices; review modification/redistribution conditions from those texts. |
| certifi 2026.11.20 | The shipped notice identifies Mozilla-derived CA data under MPL-2.0. Preserve its notice and review covered-file/source-availability obligations, especially for modified bundles. This review does not authenticate the certificate data. |
| tqdm 4.70.2 | Its shipped LICENCE distinguishes MPL-2.0 and MIT contributions. Preserve that distinction and review covered-file/source-availability obligations; do not flatten it to MIT. |
| psycopg and psycopg-binary 3.3.10 | Both declare LGPL-3.0-only and ship LGPLv3 text. Review incorporated GPLv3 terms, corresponding source, replacement/relinking and reverse-engineering conditions for the actual distribution method. Do not infer that a binary wheel has satisfied these obligations merely because it contains this text. |
| Tokenizers 0.23.3 | Missing shipped licence text remains an explicit notice gap. Exact-release upstream Apache-2.0 evidence is recorded; arrange appropriate notices before redistributing those wheel contents. Upstream evidence alone cannot make a missing wheel file present. |

## Native bundles remain a separate unresolved boundary

NumPy's main shipped licence identifies OpenBLAS (BSD-3-Clause), LAPACK
(BSD-3-Clause-Open-MPI) and the GCC runtime library libgfortran
(GPL-3.0-or-later WITH GCC-exception-3.1), which it describes as statically
linked into files compiled with gcc. These are additional to the package
metadata's composite expression. Its component licence files and main notice are
hashed, but the precise bundled versions, corresponding source and all
applicable distribution conditions are not resolved by this review.

ONNX Runtime ships an MIT licence and a substantial `ThirdPartyNotices.txt`;
both are hashed. That notice is not a verified component/version graph or proof
that every native component is covered. Psycopg's binary wheel can include libpq,
OpenSSL and other native dependencies whose exact closure and notices need a
separate audit. Tokenizers and hf-xet include native Rust code; cryptography,
cffi, protobuf, pydantic-core, rpds-py and PyYAML likewise require inspection of
their native/bundled dependency boundary. The JSON marks these explicitly
`unresolved-transitive-native-closure`, even when a top-level licence is clear.

Before distributing a combined binary/container, identify its actual native
libraries and versions, collect applicable source/notice material, and obtain a
review of the concrete distribution/modification method. This policy does not
review operating-system/container packages, PostgreSQL, development/build tools,
model weights, datasets or acquisition content. Nor does `not-assessed-as-native-bundle`
prove a distribution contains only Python or has no transitive obligations.

The SBOM, build inventory and this review answer different questions. Preserve
all three and their unresolved outcomes. Removing this additive gate and receipt
rolls back its enforcement; it changes no application runtime or stored data and
does not remove obligations associated with software already distributed.

The successor [native policy](native-components.md) pins supported recorded ELF
file sets and exposes declared dynamic names; it does not close the transitive
native obligations above. The [supplementary notice](supplementary-notices.md)
bundle carries the tokenizers upstream text; the Flatbuffers copy is retained in
the repository only as history. These files supplement this
project's source and retained evidence; they do not modify the publisher wheels
or establish that all applicable NOTICE/source material has been collected.

The [runtime CI policy successor](../testing/runtime-ci-policy-2026-10-19.json)
updates the reviewed application wheel identity after README changes. Comparison
with the prior wheel finds only METADATA and RECORD changed; all application
source and shipped licence bytes match. Every ZIP member was inspected for ELF
magic; the application's explicit empty set and all 147 native proof entries
remain unchanged. Dependency versions, lock identity and existing unresolved
notice/native obligations are unchanged.

The [README/input-admission successor](../testing/readme-alignment-wheel-2026-10-19.json)
compares the actual application wheels. Only `cli.py`, METADATA and RECORD
change; metadata headers and the shipped Apache-2.0 text match. The own-project
metadata and reviewed archive identity are updated after inspection. Third-party
evidence/dispositions and the lock remain unchanged relative to this successor's
named baseline; this is not new legal or native-closure approval.

The [credential-output successor](../testing/readme-alignment-secret-successor-2026-10-19.json)
compares the next actual wheel with that first candidate: only `cloud.py` and
RECORD change. METADATA and shipped licence bytes match exactly. The reviewed
application archive identity advances; its metadata evidence and every
third-party evidence/disposition remain unchanged. The earlier receipt retains
its original wheel identity.

The [local API successor](../testing/local-api-wheel-2026-10-19.json) adds the
client module and changes the declared application source members plus README
metadata. Every archive member was compared: metadata headers and shipped licence
bytes match, and the application still has no ELF members. Only the inspected
application metadata/archive identities change; third-party policy and recorded
native variants retain their prior dispositions. This adds no legal or native
closure approval.

The [local API custody successor](../testing/local-api-custody-wheel-2026-10-19.json)
compares the next candidate with that initial API wheel. Only inference-state
custody and RECORD change; metadata, licence and every third-party entry remain
unchanged. The initial comparison remains historical evidence for its own bytes.

The [bounded audit-name successor](../testing/local-api-resolution-name-wheel-2026-10-19.json)
changes only inference-state custody and RECORD again; metadata, licence and all
third-party/native evidence remain unchanged. It binds the current archive after
UUID audit-name validation and retains both earlier comparison receipts.

The [reviewer-authority archive successor](../testing/reviewer-authority-wheel-2026-10-19.json)
compares the actual core-12/profile-5 application wheel with the exact rebuilt
core-11 baseline. It inspects unchanged metadata headers and complete unchanged
Apache-2.0 licence bytes; the README-bearing metadata body changes. Three new
packaged files add two migrations and the reviewer connection validator. The
archive contains no ELF members. Registry and native dependency dispositions
remain unchanged, with no legal approval implied.

The [Compose core metadata successor](../testing/compose-core-wheel-2026-10-20.json)
compares both actual application wheels member by member. Only METADATA and RECORD
change; headers, dependency/Python bounds, application source and the complete
shipped Apache-2.0 text match. The README adds the bounded Compose test link.
The own-project metadata and reviewed archive identities advance; the empty ELF
set, all third-party policy rows and existing unresolved obligations remain
unchanged. This adds no legal or native-closure approval.


## Certifi advisory refresh, 2026-10-21

The locked certifi wheel is now 2026.10.19. The PyPI release JSON and downloaded
wheel digest agree. Its complete shipped licence text is unchanged (MPL-2.0);
METADATA still declares the legacy License field without License-Expression.
The exact METADATA and wheel hashes are updated in the machine-readable policy.
The wheel contains no native ELF files; this does not establish an external
native or certificate trust closure. Existing notice obligations remain.

The advisory audit rejected 2026.10.18 and recommends 2026.10.19, while the
upstream advisory lists 2026.10.18 as patched. This update follows the newer
published release rather than suppressing the inconsistent advisory result.

## 2026-11-05 scheduled lock refresh

The [exact wheel review](../testing/lock-maintenance-2026-11-05.json) accounts for
13 changed runtime/retrieval distributions across 17 locked archives, including
all seven affected supported native variants. Complete shipped licence-text bytes
and publisher licence expressions are unchanged. The policies record the new
metadata, archive identities and complete ELF file sets; Python minima remain
within the 3.12 baseline. Compatibility requires both installed/native CI profiles.
Existing notice, native-closure and redistribution dispositions remain unresolved.

## 2026-11-05 lock refresh successor

The [exact wheel review](../testing/lock-maintenance-2026-11-05-successor.json) accounts for
4 changed runtime/retrieval distributions across 6 locked archives, including
all three affected supported native variants. Complete shipped licence-text bytes
and publisher licence expressions are unchanged. The policies record the new
metadata, archive identities and complete ELF file sets; Python minima remain
within the 3.12 baseline. Compatibility requires both installed/native CI profiles.
Existing notice, native-closure and redistribution dispositions remain unresolved.


## 2026-11-05 Pydantic lock refresh

The [exact wheel review](../testing/lock-maintenance-2026-11-05-pydantic.json) accounts for
Pydantic 2.14.3 and pydantic-core 2.50.4 across four locked archives, including
all three supported CPython 3.12-3.14 Linux x86_64 native variants. Complete shipped
licence texts, publisher expressions and parsed ELF metadata are unchanged.
Exact metadata, archive and native file identities are refreshed. Ruff 0.17.4 is
development-only and its selected Linux wheel is reviewed separately in the same
receipt. Required installed/native CI remains separate compatibility evidence.
Existing notice, native-closure and redistribution dispositions remain unresolved.

The [2026-11-07 lock-maintenance review](../testing/lock-maintenance-2026-11-07.json)
verifies the exact old/new Click 8.5.1, jsonpointer 3.10 and py-serializable 2.2.0
universal wheels against PyPI and the current lock. Complete shipped licence
texts, Python minima and dependency requirements are unchanged. Only Click is
in the runtime/retrieval licence policy; its version-bearing metadata and archive
evidence are refreshed. The other two remain development/SBOM tools. All native
package records are unchanged; the three inspected wheels contain no ELF members.
Required installed/native CI remains separate from this evidence review. Existing
notice, native-closure and legal dispositions remain unresolved.

## 2026-11-21 CycloneDX generator wheel review

The development group moves `cyclonedx-bom` from 8.0.1 to 9.0.0. Both universal
Python wheels matched their respective `uv.lock` archive hashes. The new wheel
requires `cyclonedx-python-lib[validation]>=11.12,<12`. The lock already selects
11.12.0. The runtime and retrieval package selections are identical across the
two locks.

| Generator version | Wheel SHA-256 | METADATA SHA-256 |
| --- | --- | --- |
| 8.0.1 | `b91ac00e0d031aaee0bc69fd3851384b2c36e569859df13b2a564b5d2d67aab3` | `e82d7c0b92e58263d1f803e05fa4fe8ef8f159de819ba461331d3776cf2ab97f` |
| 9.0.0 | `15ccb78616831688cab1d1ddd5e0ba2e7886cd83462f63d11d1b922f43a294c0` | `65f20c754bd5a8269c85a0e87f5fd378baf1e5bd8b5459ada89deab8fcdaa83b` |

Both wheels ship identical Apache-2.0 licence text and OWASP Foundation notice
under their respective `.dist-info/licenses/` directories. The SHA-256 digest
of `LICENSE` is `8d774b8e55770e19ccdbebe68a10c7505efaa6988257e87bfc58bf0c6675817b`, and the digest
of `NOTICE` is `22cfe3d5461b54aafdbcd4138f0f2d9dd16bbf70251901e22a0e5766f8c63599`.
Both omit the `License-Expression` metadata field. Inspection of every archive
member found zero ELF files in either wheel.

## 2026-12-22 lock refresh wheel review

The refresh replaces 15 reviewed archives across 12 runtime/retrieval packages:
filelock 4.7.0, huggingface-hub 2.8.0, mcp and mcp-types 2.4.0,
opentelemetry-api 1.46.2, protobuf 7.37.1, python-multipart 0.0.37, PyYAML 6.0.5,
sse-starlette 4.0.1, Starlette 1.11.1, tqdm 4.70.2 and Uvicorn 0.58.0.

Each old and new wheel matched its `uv.lock` hash, and every member matched RECORD.
Complete shipped licence texts and declared expressions are unchanged. The four
native archives (one protobuf, three PyYAML) keep the same ELF paths, needed names
and SONAMEs; their bytes change. MCP and mcp-types now require Python 3.11 and
tqdm requires 3.10, below the project's 3.12 minimum.

Markdown-it-py, mypy, onnx, platformdirs, pyparsing, Ruff and urllib3 also change.
They are outside the runtime/retrieval policy and their wheels were not inspected.
Releases younger than three days on 2026-12-22 (feedparser-sgmllib 2.2.0 and
Starlette 1.11.2) are left for the next refresh. Existing notice, native-closure
and redistribution dispositions remain unresolved.
