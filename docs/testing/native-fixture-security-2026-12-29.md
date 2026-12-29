# Native fixture security and qualification, 2026-12-29

Scope: INF-3's existing disposable CPU test dependency. This record assesses
llama.cpp v1.2.0/b13368 at exact commit
`7b923e60af99239b876f33c192b736623ab573cf`, replacing b11669 at `620d2225`.
It is not a production/model adoption decision, a complete vulnerability audit or
a claim of deployed exposure. No exploit or advisory reproduction was run.

## Source and build provenance

The [v1.2.0 release](https://github.com/ggml-org/llama.cpp/releases/tag/v1.2.0)
and b13368 tag resolve to the exact candidate. The annotated v1.2.0 tag is unsigned;
no upstream signature verification is claimed. The 41,303,644-byte source archive
has SHA-256
`f9de435f3b356d0be32198a3db551c100dcf2f6a4c85afb9c0f69a986a422fc0`.
Local inspection checked 5,775 unique archive members under the expected root,
208,267,324 expanded bytes, no absolute/traversing member paths or device entries,
and extraction through Python's `data` filter. Tests generate their GGUF weights
locally; vocabulary fixtures in the source archive are not pretrained weights.

Source preparation, the test manifest revision and the installed profile's source
path move together. The CPU build uses these exact switches:

```text
-DGGML_RPC=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF
-DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON
-DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF
-DGGML_CCACHE=OFF -DCMAKE_BUILD_TYPE=Release
```

Only `llama-server` is requested, with two build workers. The source archive has
no `.git`: configuration reports `1.2.0-dev` and unknown Git metadata. Such embedded
text is not source attestation. Qualification binds the verified archive, actual
command, selected cache/features and resulting binary/library hashes.

### Deprecated CURL control and network limits

The old pinned source already lists `LLAMA_CURL` only in a no-replacement
deprecation helper ([old root CMake](https://github.com/ggml-org/llama.cpp/blob/620d2225cc436ab0b001e3200e590e3b286ef9ab/CMakeLists.txt#L174-L195)).
Old [common CMake](https://github.com/ggml-org/llama.cpp/blob/620d2225cc436ab0b001e3200e590e3b286ef9ab/common/CMakeLists.txt#L152)
unconditionally links cpp-httplib, and its download/client source is compiled.
The candidate retains that structure. `LLAMA_CURL=OFF` therefore did not remove
all HTTP client code in the old fixture; removing that inert flag does not turn
it back on. `LLAMA_OPENSSL=OFF` continues to withhold the TLS compile definition
and linked TLS libraries; BoringSSL/LibreSSL and prebuilt UI fetching are not
selected. Neither old nor new flags constitute an egress sandbox. This source
inspection does not establish that all upstream networking behavior is identical.
The preserved old build cache records `LLAMA_CURL:UNINITIALIZED=OFF`,
`LLAMA_OPENSSL:BOOL=OFF` and `GGML_RPC:BOOL=OFF`; its compiled common library
contains HTTP download paths without a direct TLS-library dependency. The
candidate adds proxy-variable/NO_PROXY handling and malformed-proxy direct
fallback in `common/http.h`. Test child processes receive only `PATH`, so no
proxy or provider environment is forwarded. This version-level difference is
recorded rather than hidden behind the obsolete CURL setting.

The fixture passes only a local synthetic GGUF path, one-slot CPU options and a
Unix socket. It provides no model URL, upstream provider, forwarding configuration
or operational secret. No live model/provider fetch is part of qualification.
Operational adoption must independently constrain server features and egress;
plain HTTP code remaining in the test binary grants no authority to use it.

## Advisory disposition

Fifteen primary CNA/CVE Services records were read on 2026-12-29. Identifiers and
hashes below refer to those exact fetched JSON bytes, not a mutable future record.
Upstream PR/release facts and comparisons were checked separately. For each of ten
distinct referenced fix commits, GitHub's comparison to the candidate reports
`ahead`, zero behind, and a merge base equal to that fix. This establishes source
containment, not exhaustive affected ranges or successful exploit retesting.
No version threshold is inferred merely from release chronology.

| CVE | CNA version evidence | Exact candidate disposition |
| --- | --- | --- |
| CVE-2026-116096 | b11796 is explicitly unaffected; other listed versions are points, not a complete range | Referenced fix [0a1ef309](https://github.com/ggml-org/llama.cpp/commit/0a1ef309cdbb9f2024f58a38fb4c42352c5db569) is contained |
| CVE-2026-126974 | b11160 (70c4e1582) affected; default unknown | Referenced fix [cf24317b](https://github.com/ggml-org/llama.cpp/commit/cf24317bea431b807dc93319d74c61bed6e20aff) is contained; general CNA range remains unknown |
| CVE-2026-126975 | b11160 (70c4e1582) affected; default unknown | Referenced fix [cf24317b](https://github.com/ggml-org/llama.cpp/commit/cf24317bea431b807dc93319d74c61bed6e20aff) is contained; general CNA range remains unknown |
| CVE-2026-131828 | b8628 (fbd441c37) affected; default unknown | Referenced fix [cf24317b](https://github.com/ggml-org/llama.cpp/commit/cf24317bea431b807dc93319d74c61bed6e20aff) is contained; general CNA range remains unknown |
| CVE-2026-131834 | b8979 (098705a29) affected; default unknown | Referenced fix [08f49598](https://github.com/ggml-org/llama.cpp/commit/08f49598c189d7fbf42bcbdc62ca3b3bf1758771) is contained; general CNA range remains unknown |
| CVE-2026-131835 | b9024 affected; default unknown | Referenced fix [cfb9d4b7](https://github.com/ggml-org/llama.cpp/commit/cfb9d4b754616ca47d165fa1ff8a7a80c30847e3) is contained; general CNA range remains unknown |
| CVE-2026-131836 | b9024 affected; default unknown | Referenced fix [72f4603c](https://github.com/ggml-org/llama.cpp/commit/72f4603c7c46b43fcec6d6761aeb488c4f382a64) is contained; general CNA range remains unknown |
| CVE-2026-131837 | a678916 affected; default unknown | Referenced fix [09452cde](https://github.com/ggml-org/llama.cpp/commit/09452cdeddfff66d16b8ac81a6c66291215448b4) is contained; general CNA range remains unknown |
| CVE-2026-133710 | b11003 ≤ build < b12556; default unaffected | Referenced fix [50518b64](https://github.com/ggml-org/llama.cpp/commit/50518b64c6f2191a116d2760042f106c4b3387d7) is contained |
| CVE-2026-134540 | 0.7.0-dev affected; b12405 explicitly unaffected | Referenced fix [9f26fe11](https://github.com/ggml-org/llama.cpp/commit/9f26fe11c73c7e74a5e99e7f1b6370ad8e1cb22d) is contained |
| CVE-2026-137057 | b7118 ≤ build < b12604; default unaffected | Referenced fix [46eb1742](https://github.com/ggml-org/llama.cpp/commit/46eb1742db6d2caec1bfa848c5702b1bdcc815e5) is contained |
| CVE-2026-138092 | 0.1–0.8.0 listed affected; 0.9.0 explicitly unaffected | Referenced fix [0978a6e9](https://github.com/ggml-org/llama.cpp/commit/0978a6e9022fb9bd6874b86154ee304e81929b9f) is contained |
| CVE-2026-116467 | 0.1–0.7.0 listed affected; no fixed version stated | Unresolved: referenced PR29992 is unmerged. No fixed build established for this review; fixture does not select Mirostat |
| CVE-2026-155920 | b12658 through b13656 inclusive; default unaffected | Candidate remains in range. RPC is disabled in this exact CPU build; mitigation, not an upstream fix |
| CVE-2026-158483 | 0 through b13656 inclusive; default unaffected | Candidate remains in range. RPC is disabled in this exact CPU build; mitigation, not an upstream fix |

The seven ZDI-listed issues reference merged PRs31336/32130/32131/32132/32133;
PR31336 is shared by three records. The remaining five fixed-source entries use
the CNA's exact referenced commits. A contained fix supports selecting this
fixture; it does not convert an unknown CNA range into a blanket not-affected
statement. The Mirostat record's reference labels do not establish that PR29992
merged. The RPC ranges still include b13368 even though that optional backend is
not built here. Reassess whenever the source, compiler controls, server options,
model provenance or CNA record changes, and before any operational adoption.

| CNA record | Record update timestamp | SHA-256 of fetched JSON |
| --- | --- | --- |
| CVE-2026-116096 | 2026-10-26T16:38:49.498Z | `c3ca5c6c3aea3e99f9f32b6e6c4967035556c4cc9bb012a1d6a72783c13ae058` |
| CVE-2026-126974 | 2026-11-18T17:07:56.531Z | `d0b51670ec5017c26da257b15c54593031777f9222858b1139fee3c569025e19` |
| CVE-2026-126975 | 2026-11-18T17:23:28.861Z | `0e90f885bb7f1ef9cb410f9174676366a5404fef0a5778e2632019ba26053415` |
| CVE-2026-131828 | 2026-12-10T20:20:40.045Z | `ce627225572aa5d4fccc1af28eac74b7d22310faf9115711ee6a83f2c53fc9ca` |
| CVE-2026-131834 | 2026-12-10T20:19:34.939Z | `bdc7ddabc6699b0338cdc5d6465024b07c79ceec5bf146ab0e3c6a99b4c42ba8` |
| CVE-2026-131835 | 2026-12-10T20:19:22.041Z | `c81916b1e857acd48ee223e1c756e46ed4fe3dee5412857018c4eb41a13aaa1e` |
| CVE-2026-131836 | 2026-12-10T20:19:09.143Z | `e837fb815846cd164f2de39d0caae217ed020a7123bfdea2fe1e3e3fe15c21a7` |
| CVE-2026-131837 | 2026-12-10T20:18:56.222Z | `cd1e4d83e2c4a098847e3787cceb9a0662d9f626282bbc72b9f66a7e4a85e7df` |
| CVE-2026-133710 | 2026-11-20T17:48:36.016Z | `1b19df6f13ac57c32fc3a2b4048a12f0c960fb87f0c2dc39d0eca402161bb89f` |
| CVE-2026-134540 | 2026-11-23T15:42:33.769Z | `51ee7d7b1134e78ad24c9cde0dfba73f96e66408b4ffd93e732b58e9c223a698` |
| CVE-2026-137057 | 2026-11-25T19:53:43.377Z | `7911aa6f10c6e84a3e08578d44bd17e90d4ab9ba1f906c70d19f728030a9ff17` |
| CVE-2026-138092 | 2026-11-30T17:32:06.507Z | `4835892538c14e67b6b68e58c5af1748d3188cba25061b2d3d3c6ca3c14a696e` |
| CVE-2026-116467 | 2026-10-26T19:34:25.208Z | `76023eea3199572a17cb86eadc6b1ccc1a929d80e0f195133e58b15bf18a78d0` |
| CVE-2026-155920 | 2026-12-23T13:23:31.986Z | `ba64b6269cb22cc18b8a15b0b174711f4b4deff09dbe8d6363ce7233a5d80526` |
| CVE-2026-158483 | 2026-12-26T02:14:12.022Z | `c0cabb2ce508621fd4aff7b679807070eb722b7acf1ac205a2e61095486b0239` |

The review does not assess current exploitation prevalence, CISA obligations,
unknown vulnerabilities or deployed inventories. No absence of a feed entry or
score is used to dismiss risk. The residual sampler and disabled-feature cases
remain explicit limits of test-fixture qualification, not operational risk
acceptance or an authorization to expose an inference/RPC server.

## Local qualification

The local build completed with CMake 4.5.1 and GNU C/C++ 14.2.0 on Linux
x86_64; its build-log interval was 604.56 seconds on this host. The actual runtime
reports `1.2.0-dev (build 0, commit unknown)`, as expected for this archive without
Git history. The final cache confirms RPC/native tuning/OpenMP/TLS/UI/prebuilt UI
OFF, CPU ON, and CUDA/Metal/Vulkan/SYCL/connect OFF. Build output embeds zero UI
assets. Generated compile definitions contain neither `GGML_USE_RPC` nor
`CPPHTTPLIB_OPENSSL_SUPPORT`; none of the 210 recorded compile units is a
ggml-rpc source.

Eight final ELF files were hashed. Direct `DT_NEEDED` inspection and the local
resolved launcher dependencies found no missing library and no CURL, TLS/OpenSSL,
OpenMP, RPC or GPU library dependency. Observed dependencies are the local
llama/ggml/mtmd libraries and host libstdc++, libgcc, libm, libc and loader.
This is the observed local load graph, not an inventory of every statically
compiled component or a loader guarantee on another host.

| Local ELF file | Bytes | SHA-256 |
| --- | --- | --- |
| `libggml-base.so.1.3.0` | 951648 | `2351277b77dbc01af1bb252fcaafbc7d7b610ae0334838d07f10be1873109b04` |
| `libggml-cpu.so.1.3.0` | 1525376 | `34ff66111c004ec883f3dfdd505822ca70938de24fcb589fa1be74bb683e06ac` |
| `libggml.so.1.3.0` | 51768 | `fe7253b0ad0a1ec7a5685e615ab75766d4ce487da5f2bfb205b57ab80f87c84c` |
| `libllama-common.so.1.2.0` | 6887856 | `1b3daf5e730a58e53a469f3d0947d4d6848309b9962ed9e8ee7a3ba8a1cde928` |
| `libllama-server-impl.so` | 5066464 | `320b16360e044658c6b4e81e6d0532104ce4cb71e048301d7afa38f6484d39ec` |
| `libllama.so.1.2.0` | 6241992 | `4946874a2aee6e74a120a16b82df77355cb841aa3510244bed39af1397a128e3` |
| `libmtmd.so.1.2.0` | 3593560 | `a1ca01a7f692c268ef61f6a397270d67154f3f1e3823c0fefd9a7db11ca121be` |
| `llama-server` | 17912 | `61e1db99f0a7a2c0d003249e453e2b933132c28f55046c9f482cb28221a48593` |

The normal source-preparation entry point accepted the exact approved archive
using a local response substitution, and refused a one-byte-altered archive
before extraction. That check made no network request; it establishes the entry
point's revised pin/digest gate, not a second independent upstream download.

On Python 3.12.14, 65 standalone token/marker/wire/custody regressions passed in
8.76 seconds, then three actual native generation/tokenization/chat cases passed
in 4.41 seconds. A complete targeted source run of generation, token boundaries,
marker custody, enrichment admission and local API integration passed **125 tests,
zero skips or warnings, in 92.31 seconds** using PostgreSQL 18.7 and pgvector
1.0.0. It ran with `--require-integration`, retrieval enabled, this exact native
binary and a task-owned inference lock. The database and native model fixtures
were disposable; all child processes exited. The overlapping targeted runs are
not additive test counts.

The native cases use actual constrained completion, the source-as-literal token
boundary and the compatible chat wire. Marker/admission/peer tests also use
recording synthetic peers where an uncertain outcome or ownership change must be
controlled. They are distinct from semantic quality and from full installed-wheel
or service acceptance. No source selector, manifest or server invocation was
changed to make these tests pass.


Native fixture success establishes execution, tokenizer/control-token boundaries,
JSON grammar and bounded local adapter/custody behavior. It does not establish
pretrained quality, model safety, GPU support, comprehensive native lineage,
operational service confinement or arbitrary-provider compatibility. Required
installed native CI on both LTS defaults remains a separate final-revision gate.
Historical receipts retain their original source/runtime identities.

## Control, access, jurisdiction and exit

| Dimension | Assessment for this existing test dependency |
| --- | --- |
| Control and access | Open-source ggml-org source is locally buildable without a vendor account. Operators retain the source, compiler command, binary and synthetic model; MIT terms in the exact archive were read. Unverified: upstream project governance and corporate/jurisdictional control were not independently established |
| Data flow | The existing GitHub source route exposes the requested public revision and ordinary connection metadata. The test invocation sends no user inventory, prompts, evidence, credentials or private model to that source host; generated weights and inference stay local |
| Jurisdiction and US CLOUD Act | GitHub is a US-controlled hosting dependency. Inferred: source-access metadata held by that provider may be subject to applicable US process. Local inference does not depend on a vendor-hosted API. This is not a legal determination or verified EU control of upstream |
| Lock-in and exit | MIT source, GGUF, ordinary local build tools and the bounded local HTTP/Unix-socket protocol permit a reviewed local mirror or alternate local runtime. Preserve exact source/digest/build inputs before hosted objects expire. An alternate build or runtime still requires its own wire/custody/advisory qualification |
| Digital sovereignty | Locally retained and executable test inputs permit local control and offline runtime. Unverified: EU-controlled upstream governance, build-chain ownership and operational sovereignty are not certified. This scoped fixture update does not adopt a production model, cloud route or new service, and does not waive sovereignty requirements for later adoption |

Technical fit and adoption are separate decisions: the synthetic regression result
qualifies only the named existing test fixture. It neither recommends this build
for operational service nor clears every bundled library's redistribution terms.
The source's MIT licence, cpp-httplib MIT text, nlohmann's MIT header metadata
and sheredom's public-domain notice were inspected as provenance inputs;
complete third-party composition/licence and host-loader review remain distinct.

## Recovery

There is no application schema, credential or stored-evidence conversion. A code
revert must restore the source-preparation pin/digest, test constant and CI source
path/build flags together, then rerun native qualification at that revision.
Reverting to the older fixture also reintroduces its older advisory disposition;
it is not a security repair. Dispose only of owned temporary build/model files
after evidence retention and process termination. No operational server was
changed by this work.
