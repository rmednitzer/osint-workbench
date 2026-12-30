# Bounded retrieval consistency receipt — 2026-12-30

RET-13's paired transport and accepted-generation cases passed on installed
application bytes at test commit `0c66917cab30c140d1ffbf4fa6177d6349b831b2`, whose
parent is `f2a3ce7c1156c8ec7e48cc823be4e724a0ca4ae0`. The new
[test module](../../tests/test_retrieval_consistency.py) is SHA-256
`c96bf0e0b1ba65a02b66a2d8511607b878480ee67b1cc5a7aaaa78b49befb8ec`.
This receipt covers the bounded RET-13 subset of E04. Full E04 and RET-2 retain
their separate acceptance gaps.

## Exact inputs and local results

The installed wheel is SHA-256
`51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
All 72 installed application source/data files exactly match this test commit;
the change adds tests, with no application, SQL, CI or dependency change. The lock
is SHA-256 `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d`.
An offline, hash-constrained isolated build of this exact test/source revision
with uv 0.14.0 exited successfully. Its safely checked source archive contains all
516 tracked source files plus PKG-INFO and includes the exact new test hash above.
That archive is SHA-256
`6b4d0d8cc26dee2823d08b2e0b25930995cf2d83ec3b39c61841a17383bff245`.
The fresh 77-member wheel is byte-identical to the installed wheel above; both
wheel RECORDs verify, and METADATA and the full Apache-2.0 licence bytes remain
unchanged. The wheel contains no ELF member. The private build-verification record
is SHA-256 `58dd36922719e9f268eeb4c56a5df50491d52c613850b9634d9401b961023987`.
This binds the tested code revision, with no new legal or native clearance claim.
The later Markdown revision still requires its own rebuilt/scanned artifacts.

Both local profiles ran serially on one exclusively owned disposable PostgreSQL
18.7 / pgvector 1.0.0 fixture with core schema 17 and retrieval profile 6. A
post-qualification read-only probe confirmed the installed extension version, all
23 published migration digests, unchanged database/server identity, no competing
client and no reader UPDATE privilege. Its private record is SHA-256
`a772a5c4399f20da421e08e20170be33d7688b92b8ca92dbb7c6f836fbd80f18`.
The owned reader TCP endpoint, database, credentials and evidence root were fixed
within each outage/recovery case; private locators are omitted.

| Installed profile | Selected cases | Fail / error / skip / warning / xfail / xpass / deselected | Pytest duration | Qualifier elapsed time |
| --- | ---: | --- | ---: | ---: |
| CPython 3.12.14 | 116 passed | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 89.89 s | 91.177 s |
| CPython 3.14.4 | 116 passed | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 92.92 s | 94.424 s |

Each ordered invocation ran the new two-case file first and the existing affected
vector, encoder, MCP and retrieval-authority files in the same process. The
116-case totals overlap this new coverage; they are not added into a global test
count. The public-shaped command below preserves the actual selected files and
options. The supervising harness supplies the qualified executable, private test
root and inherited anonymous JUnit descriptor path; it filters the streams before private
persistence. Substitute those inputs under the
[installed native runbook](../../CONTRIBUTING.md#full-native-integration).

```sh
"$qualified_python" -B -m pytest \
  tests/test_retrieval_consistency.py tests/test_vector_index.py \
  tests/test_encoder.py tests/test_encoder_packet.py tests/test_mcp_protocol.py \
  tests/test_mcp_startup.py tests/test_mcp_admission.py \
  tests/test_mcp_pagination.py tests/test_mcp_serialization.py \
  tests/test_retrieval_authority.py \
  --require-integration --import-mode=importlib --durations=25 --durations-min=0.1 \
  -p no:cacheprovider --basetemp "$private_test_root" --tb=short -q -ra \
  --junitxml "$inherited_junit_path"
```

The recorded harness supplied the owned database/inference/evidence configuration,
`OW_TEST_RETRIEVAL=1`, MCP rate absent/default 60 and an inherited anonymous JUnit
write FD. Parent-side filtering preceded private result persistence; both runs
needed zero credential redactions. The retained private records contain filtered
JUnit/logs and bounded configuration metadata, with environment key names rather
than values; unfiltered stdout/JUnit streams were not persisted. Normal and
isolated origin probes selected the same expected
installed package on each profile. Before/after checks found the same 103 locked
distributions, exact application bytes and 12,758 verified hashed RECORD entries
per profile, with zero record errors and unchanged source/test inputs.

The native activation fixture is authored in
[`encoder_bundle`](../../tests/conftest.py); the fixture module is SHA-256
`27bc2a7e5b2063c70489cc22fa00bedc4b3ffbd4307f4c81613d50f9c30ca488`.
Both profiles emitted the same 270-byte ONNX model, SHA-256
`2ef81c5e2a192bf0b130e3b4e23cc0aa592a8d470f5054c56d479c395ab5d907`,
and 823-byte tokenizer, SHA-256
`e81b890e555923aeeabb59b347bd17e7bca260252a95f054485e8b3e64175626`.
MCP 2.4.0, Psycopg 3.3.10, ONNX Runtime 1.32.0 and Tokenizers 0.23.3 were fixed by
the checked installed inventories. No pretrained artifact or live source was used.

## Independent oracles and failure boundaries

| Case | Intervention and independently checked result |
| --- | --- |
| Lexical zero hits, transport outage and recovery | One normal CLI MCP child and initialized SDK session use one reserved loopback byte relay. Real PostgreSQL forwarding and byte counters increase during positive/declared no-hit reads. Refusing new reader connections produces actual rejections, no new upstream connection, and exactly one text tool result with `is_error=True` decoding to `{"error":"BACKEND_UNAVAILABLE"}`. Re-enabling the same listener restores the original positive citations and legitimate empty result through the same surviving child/session. |
| Accepted-generation activation race | G1 is built over A/C. B replaces A's head, then ready G2 over B/C is fully built before the reader pauses. A timing-only wrapper on the constructed service-owned encoder waits after real G1 admission, delegates its saved native method, and releases only after separate real G2 activation returns committed. The accepted, corpus-changed G1 read returns C only with `CORPUS_CHANGED`; the later current/nondegraded G2 read returns B/C. Independent expected document/snapshot pairs, no lexical candidates, zero omitted/excluded counts and retained A integrity discriminate mixed-generation results. |

IDs are derived from authored source/raw/text/extractor/title inputs before the
real ingest receipt is compared; search output supplies no expected identifier.
The native query is positively nonzero and absent from current B/C titles/bodies.
Both builds precede the pause to respect lifecycle admission. Heads remain fixed
during the pause, so broader concurrent head/hydration drift remains unqualified.

Relay sockets/threads and the barrier reader have bounded cleanup assertions.
The actual SDK-owned child survives the fault and has exited after transport
teardown. Errors and captured stderr are bounded and checked against credential,
DSN, evidence-root and source-text canaries. Qualifier records found no remaining
owned processes or cleanup uncertainty, no unknown inference reservation before
or after either profile, no competing database clients, and reader UPDATE absent
after the existing temporary grant/refusal regression. After the post-qualification
checks, the current owned disposable container and volume were identity-checked
and removed, along with their unchanged credential and locator files. Final checks
found zero owned native processes, an idle inference lock and no unknown marker.
All logs, JUnit records, test temporary outputs and the private recovery backup
remain retained. Shared resources were left unchanged. The private cleanup record
is SHA-256 `77717f1eb802083174da05b93a72fe1e9f5eacea2b24207c2802f13279538ca3`.

This is an owned reader TCP transport interruption with the PostgreSQL server
remaining running. Server-crash recovery, operational availability, assistant-client
interoperability, semantic relevance, model adoption, language quality, throughput
and capacity remain unqualified by these two cases.

## Retained source trials and delivery gates

The initial source-only trial retained 1,832 passes, 31 reader-authority skips,
five failures and 794 deselections. Four systemd host-permission failures were
reproduced on the unchanged `f2a3ce7c` base on the same host. The fifth used
`/workspace` test-input staging where the Compose guard requires `/tmp` or
`/var/tmp`. Its corrected generated `/var/tmp` staging control passed once without
changing the guard. The original source trial remains failed; the separate
correction does not turn it into an all-green source run. All failed trials and
private recovery/fixture evidence remain retained.

The local result-record hashes are
`bd8c38c839f012d74176d3d8b9dadc712713b586666524a7f522e342415b7cfd`
(CPython 3.12.14) and
`b9f85f33c180bd0cf2cb9db545a57f643e33462241fd0af67b8d858d1629cab6`
(CPython 3.14.4). Their retained JUnit hashes are
`b89efde9d51486dec672fc61ce4651f887be7e572e8aef2fc307f944fb534a11`
and `292401e35901f7c04ced3c83369f24283937924f3051a54ffa0238ff08833049`.
The serial completion record is SHA-256
`7ca676fca3c020d2f2b66e19a2e6bd9f7f5095aa92f3639c9bf596b8336deec8`.
These are private-record bindings, not unrestricted logs for publication.
An independent retained-proof review found no blocker for this selected local
qualification; its private record is SHA-256
`67f149a2998b1981a6c28bb0ec5e60a5b20ba4c78f6fa4b42e953b0ee3c76929`.
That review leaves complete hosted and acceptance gates open.

Complete hosted native suites on both required LTS/Ubuntu profiles, acceptance,
exact-revision source/build/artifact/privacy checks, review and the exact GitHub
test-merge owner receipt remain required before integration. No future PR/main
run, signing or consumer result is claimed here; main needs its own fresh gates
after integration. This receipt is not silently rebound to the later documentation
or publication revision. The application/test bytes must match any reuse claim.

The [2026-12-29 coverage review](acceptance-coverage-2026-12-29.md) stays historical;
this is a dated successor for the bounded RET-13 subset. Full E04 and RET-2's
inference-code/fallback decision remain open, alongside semantic/model adoption
and operational acceptance. The test/documentation change needs no new deployed
schema, grant policy, service, dependency or automatic fallback.
