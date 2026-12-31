# Local CPU retrieval profile

This optional profile provides local ONNX embeddings, token-aware spans, an exact
pgvector cosine ranking, lexical/rank fusion and explicit generation activation.
It is a bounded reference implementation, not a complete high-scale or semantically
accepted search deployment. No pretrained model is shipped or downloaded at runtime.
Tests generate a small ONNX graph and tokenizer with independently defined vectors;
this proves execution/numerical/provenance behavior, not language understanding.

## Provision and configure

Install the `retrieval` Python extra. Provision pgvector binaries from a reviewed source in
PostgreSQL 18. Do not run `CREATE EXTENSION vector` yourself.

`osint-workbench migrate-retrieval` uses the migration-only credential (`OW_MIGRATION_DSN`). It
first applies pending core migrations, then installs the optional extension into a dedicated
schema and applies the [current retrieval-profile migrations](../STATUS.md#current-contracts).
The core migration never requires the extension. The first run refuses any existing `vector`
extension with `VECTOR_EXTENSION_ALREADY_PROVISIONED` instead of relocating it. The migration
creates the extension, so the `OW_MIGRATION_DSN` login needs that right. pgvector is not a trusted
extension, so this normally means a superuser. First optional provisioning
permission denial reports `RETRIEVAL_PROVISIONING_DENIED`; the script also
creates its schema, so this does not identify one missing privilege. This is a new optional schema; do not remove it or downgrade after
retaining derived records.

Profile 6 publishes only the recorded installed version through the owner-held
`ow.retrieval_profile_status(version)` view. Only `ow_reader` receives the new
application `SELECT(version)` grant; migration history and hashes remain private.
The migration must run as
the existing history owner. `RETRIEVAL_MIGRATION_OWNER_REQUIRED` and
`RETRIEVAL_DEFAULT_ACL_UNSAFE` stop an unexpected owner or default grant without
repairing it. Inspect the selected credential and defaults privately; do not
grant broader authority to get past the refusal. No writer grant is added.

For an operational upgrade, first retain a verified checkpoint with its matching
old binary and quiesce old readers/writers. Install the new binary, apply the
retrieval migration under separate operator authority and restart/admit the new
reader processes. Old reader startup, including lexical-only startup, rejects
the extra effective read grant. Already-running old processes are not a supported
mixed-version profile. Old migration and recovery commands also reject the new
history. Code rollback does not roll back SQL or later accepted operations; see
[recovery compatibility](recovery.md#verification-boundary) and
[ADR-0088](adr/0088-retrieval-profile-status.md).

### pgvector version

Use pgvector 0.8.2 or later. Versions 0.6.0 to 0.8.1 have a buffer overflow in parallel HNSW index
builds (CVE-2026-3172). The application builds no HNSW index, but a database user who can build one
is exposed. CI tests 1.0.0. On 2026-12-24 Ubuntu had not patched its 26.04 package (0.8.1). Check
both the installed package version and the extension version in the database, which can lag it:

```sql
SELECT extversion FROM pg_extension WHERE extname = 'vector';
```

To upgrade, follow the [upgrade order](runtime-support.md#upgrade-order): stop clients and take a
checkpoint first, then take a new one after `ALTER EXTENSION vector UPDATE`. Restore requires the
same pgvector version as the checkpoint recorded, so an older checkpoint restores only onto a
target with that older version. Exact scans, the only search used here, are not affected by the
HNSW and IVFFlat default changes in pgvector 1.0.

### Encoder manifest

Keep the encoder manifest outside Git. It has `schema_version: 1`, local `model_path` and
`tokenizer_path`, SHA-256 fields `model_sha256` and `tokenizer_sha256`, `max_tokens`,
`overlap_tokens`, `output_name`, `threads` and an embedding `space` object. The latter contains
model/tokenizer revisions (the actual file digests), literal query/document templates with
exactly one `{text}` slot, `pooling` (`mean`, `cls` or `pooled`), `dimensions`, `normalized:
true`, `metric: cosine`, `precision: float32`. The tokenizer must be a Hugging Face Tokenizers
JSON file. The runtime accepts a nonempty set of int64 inputs named `input_ids`,
`attention_mask` or `token_type_ids`, and the named pooled or per-token output. Reference
artifacts use token IDs; accepting a supported input name alone does not establish the model's
intended embedding semantics. Unsupported contracts fail. Identity includes every semantic/split
parameter and artifact digest, excluding host paths and execution thread count.

Each `VectorIndex` revalidates and owns a deep encoder-manifest snapshot at
construction, including templates, artifact paths and thread count. Generation
metadata, chunk encoding and query encoding use that captured contract. Changing
the caller's encoder afterwards does not reconfigure an existing index or
`ReadService`. Construct a new index/service to apply reviewed configuration;
changed semantic identity remains incompatible with an old generation. An index
uses its own built-in local adapter; caller subclass/instance overrides and
in-flight queries are not adopted. Overlapping queries through the same index
still share its instance-local flight, and shared host admission remains active.
Invalid manifest configuration fails before database work. See
[ADR-0056](adr/0056-index-encoder-custody.md).

This correction does not establish the provenance of existing vectors. Old records
cannot reveal whether their producer changed configuration between calls. If
producer custody is uncertain, rebuild from reviewed unchanged artifacts and
activate the new generation after its normal checks. A build also verifies that
an existing embedding-space registry row exactly matches the captured manifest
and dimensions before creating any generation. A conflict fails with
`INCOMPATIBLE_EMBEDDING_SPACE`; neither the registry nor old vectors are rewritten.
Such a conflict needs a separately reviewed reconstruction or migration plan;
an ordinary rebuild in that conflicting registry is refused. Retain the old records;
do not relabel vectors or rewrite their manifest. Keep unqualified hybrid results
out of operational reliance until that requalification is complete. Model-file
tampering after construction still fails per-call byte checks; a snapshot is not
a file lease or protection against privileged Python mutation of index internals.

Only supplied model/tokenizer files are opened; both are verified before use. The
model is loaded from bytes, with external weight files unsupported. Model files and
native inference are trusted operator inputs; resource limits are not a model sandbox.
There is no `trust_remote_code`, hub login, cloud fallback or automatic model fetch.
Verify provenance, licence, export conversion/pooling, tokenizer and quality before use.

`index build` needs `OW_WRITER_DSN` (`ow_writer`) and a readable `OW_EVIDENCE_ROOT`. `index
activate` needs `OW_WRITER_DSN`. Build prints the `generation_id` and leaves the active generation
unchanged. See [commands and credentials](command-reference.md).

```sh
osint-workbench index build --manifest /private/encoder.json
osint-workbench index activate --manifest /private/encoder.json --generation GENERATION_UUID
```

Set private `OW_ENCODER_MANIFEST` for CLI/MCP hybrid search. If it is absent, the core search
remains lexical. If supplied but broken or mismatched, the call fails visibly; there is no
silent fallback. A query does not build an index or call a remote provider. The MCP SDK v2 stdio
server exposes seven read tools; configured search may run local query embedding/reranking.
There is no direct model-execution, indexing, generation switching or cancellation tool.
See [start and connect](mcp-read-contract.md#start-and-connect) and
[protocol and limits](mcp-read-contract.md#protocol-and-limits); remote MCP is not implemented.
Hybrid search accepts offsets 0–200 over two bounded candidate pools of at most 100 documents
each. Scores are reciprocal-rank fusion values, not confidence. The semantic pool has no distance
threshold: hybrid search returns the nearest indexed documents even when none is relevant.

## Contributing ranks

The [source and publication selectors](mcp-read-contract.md#search-scope-and-results)
restrict candidates within the current lifecycle view. Lexical results use
descending PostgreSQL `ts_rank_cd` (`rank`). The semantic pool uses the lowest
cosine distance among a document's eligible chunks. Document ID breaks ties in
each pool and after fusion. Multiple heads pointing to the same document consume
one candidate slot per pool.

[Lexical matching](mcp-read-contract.md#lexical-matching) requires every unquoted
word and does no stemming or compound splitting. Its query operators do not
constrain the semantic pool.

In the excerpt view, positions start at 1. Hybrid `rrf_score` sums
`1 / (60 + position)` for each contributing pool. A null `lexical_rank` or
`semantic_rank` contributes zero. Absence from the semantic top 100 alone cannot
distinguish exclusion, drift or a lower ranking. A reranker can change output
order while retaining these original positions. References omit all row scores.

After fusion, one lifecycle-filtered statement hydrates the complete bounded union.
SQL deduplication bounds fetched rows even if retained head mappings repeat an ID.
Candidates absent at hydration are omitted before offset/limit; surviving rows keep
their original fused order and scores. `omitted_candidates` counts omissions across
that union, not just the page. Omissions make `degraded` true with primary reason
`CANDIDATE_VISIBILITY_CHANGED`, unless existing corpus drift takes precedence as
`CORPUS_CHANGED`. An empty degraded result is valid. No outside-pool backfill occurs.
Reranking still receives at most the first 32 surviving candidates and retains the
omission metadata. This differs from `excluded_documents`, which counts recorded
encoder exclusions. See [ADR-0060](adr/0060-expiry-safe-hybrid-pagination.md).

Visibility is evaluated at hydration statement start; already admitted results may
complete after expiry, including during reranking. Pages remain live positional
queries, not a cross-call snapshot or response-time revocation guarantee.

## Admission and failure contracts

Encoder operations acquire a nonblocking OS file lock before spawning a child. Default lock is
per local UID; services sharing CPU capacity must share the same trusted UID and
`OW_INFERENCE_LOCK` file on the same host. Separate users/hosts/lock paths do not share
admission. Contention reports `INFERENCE_BUSY` without a queue or fallback. The slot is shared
by the encoder, reranker and local generator; it supplies cooperative exclusion, not fair
scheduling or GPU ownership. Encoder and reranker children each have 40 CPU seconds, 4 GiB
address space and a 45 s wall deadline. The encoder result bound is 16 MiB; the reranker
output-file bound is 64 KiB. Expired children are killed/reaped. Each encoder/reranker child
sets a Linux parent-death SIGKILL itself and refuses work with `INFERENCE_PARENT_UNBOUND` unless
its parent matches the admission holder. This prevents a bound child from continuing
indefinitely after its parent dies; it does not make lock release and child termination atomic.
A signal or resource-limit exit is reported as `ENCODER_UNAVAILABLE` or `RERANK_UNAVAILABLE`,
never as an invalid model result. The SIGKILL can arrive just after the dead parent's lock is
released; this is a bounded race, not a cross-process scheduler. Files are bounded to 512 MiB
model and 16 MiB tokenizer. Unsupported shapes and zero/nonfinite vectors fail. A query whose
templated form exceeds the manifest `max_tokens` (128 in the MiniLM example) fails the hybrid
search with `ENCODER_INPUT_TOO_LONG`; there is no lexical fallback. With reranking configured, one
candidate whose first 1,000 code points, with the query, exceed the reranker token budget fails the
whole search with `RERANK_INPUT_TOO_LONG`. The error does not name the candidate. Unset
`OW_RERANKER_MANIFEST` (and restart the MCP server) to search without reranking. Do not retire
documents on a guess: [retirement](lifecycle.md) is permanent. Tokenizer truncation is disabled;
chunk fitting rechecks the templated input budget and stores exact original Unicode offsets and
slice hashes.

Parent and child share a 2 MiB complete UTF-8 JSON packet limit. The parent checks
serialized bytes before admission; the child reads one extra byte to detect an
oversized valid prefix and rejects malformed, duplicate-key or truncated packets
before model session creation. Character, token and result bounds remain separate.

Index builds capture at most 1000 current documents and 2 million code points in aggregate, with
at most 4096 encoded chunks per generation. Those aggregate limits fail instead of truncating
the corpus. Encoder admission separately limits a document to 200000 code points and 512 chunks;
content refusals can produce the explicit exclusions below rather than failing the entire
generation. A document the encoder refuses because of its own content (blank or over-long input,
packet/chunk/result bounds, tokenizer offsets, or a zero-norm vector from unknown-only text) is
kept as a member with a recorded reason in `ow.retrieval_exclusions` instead of failing the
build. Integrity, compatibility, timeout and availability failures still fail it, and a build in
which more than half the members would be excluded fails with `RETRIEVAL_EXCLUSION_LIMIT`.
Builds, index status and hybrid search report `excluded_documents`; excluded documents remain
lexically searchable and readable as evidence. `degraded` reports corpus drift or candidate hydration omissions, not
every semantic coverage gap: it can be false while `excluded_documents` is nonzero. Inspect both
fields; no automatic coverage alarm is implemented. Non-finite model output and a manifest
without chunk budget are runtime/compatibility failures, not exclusions. See
[ADR-0041](adr/0041-explicit-retrieval-exclusions.md).

Before the first `migrate-retrieval`, status reports `unconfigured` and hybrid
search fails with `RETRIEVAL_UNCONFIGURED`. An installed legacy profile without
the version projection, or a recorded version below 6, reports
`migration_required`; hybrid search fails with `RETRIEVAL_MIGRATION_REQUIRED`
before using an encoder. The actual old version is not inferred from missing
structure. Missing projection permission reports `RETRIEVAL_STATUS_UNAVAILABLE`;
invalid, gapped or future version data reports `RETRIEVAL_MIGRATION_MISMATCH`.
Current profile 6 without an active generation remains `unconfigured`.
Real backend outages are not relabelled as missing installation.

Status/search belong to a reader-bound `ReadService`. A writer-only low-level
`VectorIndex.status` or `.search` call is unsupported: writers intentionally have
no version-view grant. CLI index build/activate retain their existing writer
authority and do not gain that read path. No configured hybrid failure silently
falls back to lexical search.

Partial builds stay inactive and are marked failed; a process crash can leave an inactive
building record. No automatic resumer/cleanup exists yet. Search uses exact pgvector scans and
PostgreSQL statement timeouts; no ANN performance claim is made.

Library and chunking-code versions (ONNX Runtime, Tokenizers, this application) are not part of
the space identity and are not stored with a generation. Record them yourself and rebuild after an
upgrade that may change tokenization or numerics.

The build retains immutable document IDs and model identity. Activation requires ready state,
compatible encoder identity and registered manifest/dimensions, matching current document set and exactly one disposition for every
member: vectors or a recorded exclusion. Hybrid search checks the same registered
manifest's canonical identity and dimensions before query inference; a conflict reports
`INCOMPATIBLE_EMBEDDING_SPACE` and status reports `incompatible`. The existing
active pointer, registry and vectors stay retained; no automatic repair or fallback
follows. A metadata match cannot establish historical vector-producer custody.
Active generation changes in one transaction. Rollback
uses the same activation checks; a generation for an outdated corpus cannot be activated. Search
checks its own repeatable-read corpus snapshot, excludes obsolete document heads and explicitly
marks corpus drift degraded. Later concurrent collection can create normal drift; operators must
rebuild and activate. Growth past the reference build bounds also reports degraded drift rather
than failing search, because no generation can exceed those bounds; builds and activation still
refuse the oversized corpus. Old generations remain retained for review.

## Supply-chain and sovereignty boundary

All document inference is local; this path sends no input to a model registry or cloud
API. ONNX Runtime is a Microsoft-origin open-source native dependency; Tokenizers and
its packaging dependencies have foreign upstream and build/distribution dependencies.
Local execution does not establish EU control of that supply chain. Operators must
review/build/mirror dependencies and approve the model's provenance and licence.
No EU-sovereignty or regulatory-conformance claim is made for an arbitrary bundle.
The portable ONNX/tokenizer and PostgreSQL data contracts support replacement/exit;
conversion accuracy and numerical compatibility still require validation.

## Verification and remaining acceptance

The [ACQ-22 index case](testing/acquisition-interruptions-2026-12-31.md)
stopped a builder after its first committed vector. The partial generation
remained `building` and could not be activated. The prior generation still
served the same citations while a new build reached `ready`. Check capacity
before rebuilding, then verify the new generation before explicit activation.
An abandoned generation still occupies space. RET-8 covers reclamation.

The [RET-13 receipt](testing/retrieval-consistency-2026-12-30.md) records two
native cases in `tests/test_retrieval_consistency.py`: lexical positive/no-hit
reads, a refused real reader TCP path with fixed MCP `BACKEND_UNAVAILABLE`, then
recovery through the same surviving stdio child/session; and a controlled read
paused after G1 admission while a separately committed activation selects G2.
The old corpus-changed G1 returns only its independently expected eligible C
citation, while the later current G2 returns B/C. Exact document/snapshot pairs
and retained A integrity are checked with the actual authored native encoder.
Heads do not change during the pause. The two installed local LTS profiles passed
the 116-case selection at `0c66917c`; full E04, concurrent head/hydration drift,
RET-2 inference failure/fallback and semantic/model quality remain open.

Identical overlapping `LocalEncoder.query` calls on one encoder instance share
one verified native computation under [ADR-0034](adr/0034-bounded-query-coalescing.md).
The exact validated query packet binds the flight; owners/waiters and wait time
are bounded. Followers receive independent vector copies. No completed cache is
retained, so later calls verify model files again. A waiting caller's timeout does
not cancel the owner. This adds no cross-process scheduling, persistent cache,
new MCP authority or semantic-quality claim.

`tests/test_encoder.py` executes actual ONNX Runtime CPU inference and validates exact fixture
vectors, Unicode spans, hashes, no silent truncation, zero-vector rejection and admission
release. `tests/test_vector_index.py` uses native pgvector and a real MCP client to test
build/switch/rollback, corpus drift, failed-build isolation and reader permissions. CI installs
the built wheel with hash-locked dependencies and a digest-pinned disposable PostgreSQL/pgvector
service. This is not a pretrained English/German relevance evaluation or GPU test. Bounded
synthetic reranking and native text generation also ship; see [local
intelligence](local-intelligence.md). Pretrained model adoption/calibration, held-out quality,
ANN scaling and automatic backfill/caches remain open in the full roadmap.

API references: [ONNX Runtime](https://onnxruntime.ai/docs/api/python/api_summary.html),
[Tokenizers](https://huggingface.co/docs/tokenizers/python/latest/api/reference.html),
[pgvector](https://github.com/pgvector/pgvector).

## Writer update authority

Retrieval migration 5 retains writer INSERT/SELECT behavior but restricts UPDATE
to `retrieval_generations.status,error_code` and `retrieval_active.generation_id`.
Generation identity, embedding space, dimensions, corpus digest, creation time and
the singleton key cannot be rewritten with writer UPDATE. This does not prevent a
trusted producer from inserting a new generation. Purger authority is unchanged.
Apply `migrate-retrieval` after a core upgrade; see [ADR-0053](adr/0053-reviewer-database-authority.md).
