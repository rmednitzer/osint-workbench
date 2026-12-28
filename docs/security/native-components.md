# Native ELF evidence boundary

The [SEC-3 wheel review](../testing/sec-3-build-wheel-2026-12-28.json)
updates the application archive digest after the Hatchling refresh. Neither
wheel contains ELF files. All third-party variants remain unchanged.

The [review for numbers in the quotation](../testing/quoted-numbers-wheel-2026-12-25.json)
binds two changed modules to a new application wheel. All 73 members were checked in both
wheels and none is an ELF file. Third-party variants and native dependency limits are
unchanged.

The
[review for streamed checkpoints](../testing/streamed-checkpoints-wheel-2026-12-25.json)
binds nine changed modules to a new application wheel. All 73 members were checked in both
wheels and none is an ELF file. Third-party variants and native dependency limits are
unchanged.

The [review for core schema 16](../testing/core-16-wheel-2026-12-25.json) binds a new
application wheel with one added migration, one added module, fourteen changed modules and
a changed README. All members were checked, 71 in the baseline and 73 in the candidate,
and none is an ELF file. Third-party variants and native dependency limits are unchanged.

The [text storage review](../testing/text-storage-limits-wheel-2026-12-25.json) binds a new
application wheel with one added migration, eight changed modules and a changed README.
All members were checked, 70 in the baseline and 71 in the candidate, and none is an ELF
file. Third-party variants and native dependency limits are unchanged.

The [readiness review](../testing/readiness-before-claim-wheel-2026-12-24.json) binds
eight changed modules to a new application wheel. All 70 members were checked in both
wheels and none is an ELF file. Third-party variants and native dependency limits are
unchanged.

The [2026-12-24 documentation review](../testing/audit-documentation-wheel-2026-12-24.json)
binds the README of the documentation audit to a new application wheel. All 70
members were checked in both wheels and none is an ELF file. Third-party variants
and native dependency limits are unchanged.

The [statement-time read review](../testing/statement-time-wheel-2026-12-23.json)
binds the updated briefing and vector index modules to a new application wheel.
Both RECORD inventories were checked and neither application wheel contains ELF
files. Third-party variants and native dependency limits are unchanged.

The [scoped reads wheel review](../testing/scoped-reads-wheel-2026-12-23.json)
checks each member of the application wheel, including the new search module.
The application still ships no ELF files. Only its archive identity changes in
the native inventory. All third-party wheel variants and closure limits remain.

The [README/input-admission successor](../testing/readme-alignment-wheel-2026-10-19.json)
inspects every member of the newly built application wheel. Its only changes are
`cli.py`, METADATA and RECORD; no ELF member is present. The application's explicit
empty-set archive identity changes, while every third-party variant and all 147
native proof entries remain unchanged relative to the named baseline. Empty sets
do not establish external/native dependency closure.

The [credential-output successor](../testing/readme-alignment-secret-successor-2026-10-19.json)
advances the application archive after inspecting all members of the next wheel.
Only `cloud.py` and RECORD differ from the first candidate, with no ELF objects.
All third-party variants, 147 native proof entries and unresolved closure outcomes
remain unchanged; the prior application receipt remains historical.

This policy inventories ELF objects belonging to the 47 locked Python runtime
plus retrieval distributions on supported Linux x86_64 profiles. It adds a binary
evidence check alongside the distribution inventory, SBOM and licence-text review.
It is not a complete native dependency graph, vulnerability assessment, licence
clearance or proof of the libraries that a running process actually loads.

## What is inspected

[The policy](native-components.json) records complete per-distribution ELF-file
sets, with wheel-relative paths, sizes, SHA-256 values and parsed ELF metadata.
A variant is a whole set: the verifier must not combine individual matching files
from different variants. The installed WHEEL expanded tag set must equal the
proof archive filename's expanded tag set; an extension-bearing ABI3 installation cannot fall back to a universal
empty-set proof merely by losing its extension and RECORD entry. WHEEL tags are
publisher-supplied metadata, not cryptographic archive-origin proof. An empty set
is also explicit, so adding a RECORD-listed
ELF object to a previously non-ELF distribution requires review. Distribution
names and versions must match the exact runtime inventory.

The current policy (reviewed 2026-12-24) contains 67 archive variants: 30
standard-ABI/ABI3 native registry wheels, 36 universal registry wheels and one
application wheel. There are 138 ELF-file proof entries across these variants;
repeated files across archives remain part of each complete set. The 2026-11-16
lock maintenance reduced the entries from 147 to 138 (NumPy and psycopg-binary),
so dated records below that cite 147 describe the earlier policy. The inspected
universal protobuf wheel has an empty ELF set, while its ABI3 wheel has an
extension object. All inspected universal wheels had no ELF objects. A CPython
3.12 installation contains 47 RECORD-listed ELF files across 11 distributions. A
local byte/metadata comparison is not a hosted runtime acceptance result for
every supported Python minor.

The prior policy at source `331d597` accounted for 49 distributions and 69
archive variants (30 native registry, 38 universal registry and the
application). Its 147 native ELF proof entries remained byte-for-byte unchanged
in the MCP 2.3.0 refresh. Only pure-package membership, MCP/filelock versions
and the application wheel identity changed; the former review remains in Git
history. Package additions and removals are listed in [the licence
review](dependency-licences.md).

The subsequent Starlette 1.9.0 lock refresh replaces its universal-wheel variant
after verifying the locked archive hash and inspecting all 41 ZIP members for
ELF magic. No ELF objects were found. The recorded empty set remains explicit;
all other wheel variants and all 147 ELF proof entries are unchanged. This does
not establish the absence of external or transitive native dependencies.

The subsequent certifi 2026.10.18 refresh verifies its locked universal-wheel
hash and inspects all 12 ZIP members. No ELF objects are present. Its explicit
empty variant changes archive identity; the 147 ELF proof entries remain unchanged.
The CA trust-data change is described in [the licence review](dependency-licences.md)
and remains separate from native binary identity.

The [2026-10-19 lock maintenance](../testing/lock-maintenance-2026-10-19.json)
checks every ZIP member in each of the five changed universal wheels after
verifying its locked hash. None contains an ELF object. Runtime policy updates
the filelock/httpcore2/httpx2 archive identities and retains their explicit empty
sets; the other two packages are development-only. All native variants and 147
ELF proof entries remain unchanged. The lock binding changes to the reviewed
resolution; empty sets still do not establish transitive native closure.

Wheel archive bytes are obtained from the public locked registry URLs and checked
against their `uv.lock` SHA-256 before ZIP inspection. Supported archive evidence
covers standard CPython 3.12, 3.13 and 3.14 manylinux x86_64 wheels and compatible
ABI3 wheels, plus universal wheels and the reviewed application wheel. It excludes
free-threaded, musl, Windows, macOS and other architectures. The earlier licence
review additionally inspected one unsupported CPython 3.13 free-threaded ONNX
Runtime wheel; that archive is not admitted by this native policy.

The inspection code reads bytes and parses ELF headers/dynamic entries; it does
not deliberately import, execute or dynamically load the wheel's native code and
does not run `ldd`. Ordinary Python site startup remains a trusted prerequisite,
as explained in [the native runbook](../native-inventory.md).
The observed type, machine, bit width, SONAME and DT_NEEDED names are binary
metadata, not evidence that the dependency exists, is compatible, is safe or is
resolved to a particular host file. A SONAME or version-looking filename is not
an established upstream component version. A matched ELF-set variant is evidence
of matching reviewed files, not unique proof of the original wheel archive when
several archives have identical ELF sets.

The installed check covers distribution RECORD-listed files visible in the
caller-prepared dedicated environment. It does not discover arbitrary unrecorded
files, externally installed libraries, loader environment changes, later file
replacement or files outside that inventory. Preparing and protecting the
installation remains a caller responsibility. Static libraries, statically linked
Rust/C/C++ dependencies, embedded code/data and dynamically selected plug-ins
cannot be reconstructed from ELF DT_NEEDED entries alone.

## Component observations and unresolved closure

| Distribution | Observation supported by reviewed wheel contents | Remaining boundary |
| --- | --- | --- |
| NumPy | Extension objects and one separately bundled OpenBLAS shared object in `numpy.libs`; its shipped licence identifies OpenBLAS, LAPACK and GCC libgfortran | Exact bundled upstream versions, static components, corresponding source and full licence obligations are unresolved. Hashed filenames and SONAMEs are not upstream version evidence. |
| psycopg-binary | Extension objects plus separately bundled libraries with libpq, OpenSSL, Kerberos, LDAP, SASL and other library-family filenames | These are filename/ELF identity observations, not verified upstream versions or a complete dependency graph. Top-level Psycopg version/LGPL text does not resolve those libraries' notices or source obligations. |
| ONNX Runtime | Runtime/provider shared objects and a Python extension; separate shipped third-party notices are retained by the licence policy | Notice entries are not a verified component/version graph; static/provider dependencies and actual runtime loading remain unresolved. |
| cryptography, hf-xet, tokenizers, pydantic-core, rpds-py | Python extension ELF objects, including ABI3 objects where supplied | Statically linked Rust/native dependency graphs are not enumerated by this ELF inventory. |
| cffi, PyYAML, protobuf | Python extension ELF objects | Build-time/static native components and host-library resolution remain outside the observed DT_NEEDED boundary. |
| Remaining distributions, including the application | Explicit reviewed empty ELF sets where the inspected wheels contain no ELF object | An empty set does not establish absence of native dependencies in operating-system packages, subprocesses, plug-ins or optional external profiles. |

The policy deliberately does not invent native component versions from embedded
strings or library filenames. The Python distribution version identifies its
wheel package only. Resolving native vulnerabilities and distribution obligations
requires a successor review with attributable component/version evidence,
corresponding sources and the actual deployment's library resolution.

## Updating and interpreting the gate

The [2026-10-20 lock-maintenance review](../testing/lock-maintenance-2026-10-20.json)
checks every member of the new httpcore2/httpx2 2.15.1 and jsonpointer 3.4
universal wheels after lock-hash verification. None contains ELF objects.
Only the two runtime packages' explicit empty-set archive identities and the
lock binding change; jsonpointer remains development-only. All 147 native proof
entries and existing incomplete-closure dispositions remain unchanged.

Run the native verifier in the same isolated no-development runtime used for the
build inventory; its tooling interpreter may separately supply the maintained ELF
parser. Consult the verifier's CLI and [build evidence](../build-evidence.md) for
the integrated invocation. A successful report means the recorded ELF file sets
match an admitted variant. It preserves unresolved native-closure scope; it is
not a legal or security approval.

When a package changes, obtain its exact locked wheel, verify the archive hash,
inspect the complete ELF set and metadata, update the explicit variant and review
its notices/source obligations. Do not add a hash merely to make CI green. A new
ABI or platform requires explicit archive evidence and runtime acceptance; a
compatible-looking ELF header does not establish supported execution. Removing
this additive gate rolls back its enforcement without changing application state
or resolving obligations from already distributed binaries.

The [runtime CI policy successor](../testing/runtime-ci-policy-2026-10-19.json)
updates the reviewed application wheel identity after README changes. Comparison
with the prior wheel finds only METADATA and RECORD changed; all application
source and shipped licence bytes match. Every ZIP member was inspected for ELF
magic; the application's explicit empty set and all 147 native proof entries
remain unchanged. Dependency versions, lock identity and existing unresolved
notice/native obligations are unchanged.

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

## 2026-12-22 lock refresh

The [wheel review](dependency-licences.md#2026-12-22-lock-refresh-wheel-review)
moves MCP to 2.4.0 and replaces 15 archive variants. Four contain ELF files: one
protobuf ABI3 wheel and three PyYAML wheels. Their file sizes and hashes are
refreshed; ELF paths, needed names and SONAMEs are unchanged. The other 11 keep
explicit empty sets. Native dependency closure remains unresolved.
