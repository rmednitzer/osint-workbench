# Local generation, proposals and reviewed products

The implementation includes an optional native llama.cpp completion adapter, local ONNX pair
reranking, durable model proposals, evidence spans, append-only operator reviews and
deterministic cited assertion digests. It does not establish pretrained semantic quality,
autonomous fact acceptance, general entity resolution or a deep-analysis briefing service. No
model, feed list, cloud account or private runtime is bundled.

A separately selected [local chat API profile](local-inference-api.md) integrates
operator-controlled compatible services. It has explicit destination, secret,
classification and uncertainty contracts; the native identity and tokenization
guarantees below apply only to the Unix-socket adapter. Neither profile starts a
server or downloads a model. Governed cloud routing remains a separate selection.

## Local generation authority

A private `GeneratorManifest` declares the Unix socket path, peer UID, runtime binary
SHA-256, declared runtime source revision, local GGUF path/hash and expected model
alias, context/output budgets, timeout and literal prompt prefix/suffix. Supply a
single-model, one-slot llama.cpp server under operator management, with no external
clients sharing its slot. Use a private socket directory and permissions excluding
world access. The workbench neither starts that deployment nor changes its settings.
The client hashes `/proc/PID/exe` of the server, and Linux permits that only after a
ptrace read access check. Run the server with the same user and primary group as the
worker, dumpable and without extra capabilities, or grant the worker
`CAP_SYS_PTRACE`. Otherwise every pass ends as `blocked` with
`INFERENCE_ARTIFACT_UNAVAILABLE`, even when `peer_uid` names the server account
correctly.
It never sends tool calls, shell commands or arbitrary model endpoints. No TCP route
or cloud fallback exists in this adapter.

Each connection checks the socket type/owner/mode and Linux peer credentials. It hashes
the peer process executable through the kernel `/proc` link against the manifest.
The native `/props` response must match the configured model file path, one-slot
contract and minimum context. The local GGUF file hash must match. This is a local
operator/executable/file identity boundary, not cryptographic attestation of all
loaded libraries, live weights, source-to-binary provenance or remote legal control.
The declared source revision alone does not prove a binary was built from that source.
Operators must validate/mirror the runtime and model supply chain and prevent another
client or administrator from reconfiguring the trusted server during a request.

### Server version and options

CI builds the source fixture v1.2.0/b13368, exact commit
`7b923e60af99239b876f33c192b736623ab573cf`. This is a synthetic test dependency,
not a recommended production build. The [dated advisory review](testing/native-fixture-security-2026-12-29.md)
records twelve CVEs whose referenced fix commits are contained in that source,
including seven CNA records whose general affected/fixed ranges remain unknown.
Do not infer universal safety from a release number or a passing fixture.

- No fixed build is established for CVE-2026-116467 (Mirostat sampler). The
  fixture does not select Mirostat; this is not proof of an upstream fix.
- Do not build or enable the RPC backend and run no RPC server.
  CVE-2026-155920 and CVE-2026-158483 include this source revision in their
  affected ranges. CI explicitly sets `GGML_RPC=OFF`; that mitigation does not
  fix an RPC-enabled build.
- Load only GGUF files you trust. Do not load multimodal projectors and do not
  set `--sleep-idle-seconds`.

The fixture also disables native host tuning, OpenMP, TLS, UI building and
prebuilt UI downloads. Both old and new pins ignore `LLAMA_CURL`; plain HTTP
client code remains compiled through bundled cpp-httplib even with
`LLAMA_OPENSSL=OFF`. These flags do not enforce an egress sandbox. This pin
adds proxy-environment handling and direct fallback for malformed proxies. Tests
pass only local synthetic GGUF paths and Unix-socket options, with a `PATH`-only
server environment and no model URL or provider.

Follow upstream advisories and check newer ones before adopting a build.
Repository tests exercise only the CI revision, so qualify the native contract,
feature set and advisory disposition against the exact build you choose. This
also applies to a llama.cpp server used through the [local API profile](local-inference-api.md).
The application checks the binary digest you declare, not its version. A source
archive has no Git history; its embedded version text is not source attestation.

### Request and reservation handling

The adapter preflights native tokenization, reserves output tokens, uses a fixed native
completion route and schema, and validates complete bounded output independently.
It rejects context overflow, truncation, token-limit stops, wrong aliases, malformed
JSON and schema errors. HTTP calls share a time limit, identity encoding and a 1 MiB
response bound. Generated text is bounded separately. No response exception text,
prompt, source body or server metadata is written to diagnostic errors.

The time limit is `timeout_seconds` for the check before a claim and the request
together. The request gets what the check left over. The claim and the evidence reads
do not count, but if they take longer than 60 seconds, nothing is submitted and the job
returns to the queue with `FETCH_DEADLINE`. The request goes only to the server process
that was checked. If another one has taken its place by then, nothing is submitted and
the job returns to the queue with `INFERENCE_PEER_MISMATCH`.

Every request first hashes the whole model file, at most 32 GiB, inside
`timeout_seconds` (default 45, at most 120). If hashing takes longer, every
`enrich work-once` ends as `blocked` with `FETCH_DEADLINE` and no job can run. If it
takes most of the time, little is left for the generation. Measure the hash time of
your model file on the target host before you enqueue work. Tracked as INF-7 in the
[backlog](implementation-backlog.md).

Before dispatch, it fsyncs a private ownership receipt under the same admission lock used by
encoders/rerankers. A response with the expected alias and recognized terminal stop type
releases that receipt before generated content/schema validation; a completed but invalid model
result therefore differs from an uncertain native outcome. A client crash, disconnect or
uncertain response leaves it in place, blocking subsequent shared admission. A timeout does not
prove daemon termination. Explicit operator `enrich reconcile` checks the configured owner,
previous process identity and an idle native slot before clearing the receipt. It cannot clear
another manifest's ownership or a still-live prior process merely because a replacement socket
looks idle. Lock paths/users/hosts must be configured consistently; this is not a multi-host
scheduler. Use the [marker custody and recovery protocol](inference-marker-safety.md); do not
delete a marker or switch lock paths merely to bypass a reservation.

### Recover from INFERENCE_OUTCOME_UNKNOWN

While a receipt exists, `enrich work-once` prints
`{"status": "blocked", "error": "INFERENCE_OUTCOME_UNKNOWN"}` as soon as a job is due.
It claims and sends nothing, so queued jobs stay as they are.

1. Confirm that the server's request has finished. Native reconcile needs the
   configured server running with an idle slot, so start it again if you stopped it.

   If the worker was killed after claiming the job, the job may remain
   `running`. The lease lasts `timeout_seconds` plus 120 seconds.
   After both receipt clearance and lease expiry, a worker can claim
   the job again if an attempt remains. At the limit the
   claim loop records `ATTEMPTS_EXHAUSTED` instead. If repeating the work
   is unacceptable, prevent further claims and identify the original
   job before clearing the receipt. An authorized writer can cancel
   that job with `osint-workbench job cancel JOB_ID` (`OW_WRITER_DSN`).
   Check its current state. Cancellation alone cannot prove termination.
2. As the worker account, with the same `OW_INFERENCE_LOCK`, run
   `osint-workbench enrich reconcile --manifest /private/generator.json`. It
   needs no database credential. It returns `idle` when the slot is idle and any
   receipt it owns has been cleared, and `INFERENCE_STILL_RUNNING` while the slot
   is busy. A missing socket or dead listener reports `INFERENCE_UNAVAILABLE`;
   this establishes neither idle state nor termination, so the exact receipt
   stays in place. Socket safety, peer/manifest ownership, marker custody and
   prior-process refusals keep their distinct codes. Restore the configured
   server and retry reconciliation; do not delete the receipt to bypass it.
3. Find the job of the request. A native receipt's `operation_id` is not a job ID, so
   list the jobs of this generator as the writer login. The kind is
   `document.enrich/` followed by the `generator_id` that step 2 printed. The list also
   shows failed jobs of earlier incidents.

   ```sh
   # OW_WRITER_DSN
   psql "$OW_WRITER_DSN" -v kind=document.enrich/GENERATOR_SHA256 <<'SQL'
   SELECT job_id, status, attempt, updated_at, payload->>'document_id' AS document_id,
          payload->>'data_class' AS data_class
   FROM ow.jobs
   WHERE kind = :'kind' AND (status = 'running'
      OR (status = 'failed' AND last_error = 'INFERENCE_OUTCOME_UNKNOWN'))
   ORDER BY updated_at;
   SQL
   ```

   The query lists candidates and can miss exhausted or restored jobs.
   Match the incident to independently retained records. Do not infer
   identity from the generator or the time alone. If the job cannot be
   identified, stop and investigate.

   A failure recorded as `INFERENCE_OUTCOME_UNKNOWN` cannot be requeued.
   Check the [failed job](operational-profile.md#failed-jobs) and the
   [conditions for new work](workflows.md#retry-an-enqueue-or-start-new-work).
   For an authorized replacement, use `enrich enqueue --manifest FILE`
   with a new `--operation-id` and the original data class. Omit
   `--data-class` if the original had none.

### Tokenization and generator identity

Native tokenization treats source-bearing prompt text as literal content with
`parse_special=False`; only the separately configured trusted prefix/suffix may
contain control tokens. Completion receives the exact validated integer-token
sequence, with one shared deadline and final context bound. The runtime verifies
that automatic special tokens are a bounded prefix only; automatic suffixes or
other transformations fail capability validation. This is not generic chat-template
support or semantic prompt-injection resistance. See
[ADR-0045](adr/0045-bounded-operational-profile.md).

The tokenization policy version participates in generator identity. Old queued
enrichment jobs keep their prior identity/kind and are not claimed by this new
generator. Explicit enqueue creates a new identity-bound job; operators must
review the disposition of old queued jobs. No automatic reset or migration occurs.

## Enrichment and graph contract

The operator enqueues a document using a private generator manifest. The job kind and dedup key
bind document/snapshot, generator identity and prompt version. The enrichment worker claims only
that identity, verifies original evidence and rejects oversized source input (more than 16000
code points, `ENRICHMENT_DOCUMENT_LIMIT`, on every generator route), so longer
documents cannot reach assertions or briefings. Result acceptance checks that the
source is still an active head; this is not a
guarantee that obsolete-but-retained versions can never consume inference before that final
check. The local route supplies no model tools, provider keys or arbitrary file/URL arguments.
The same enrichment worker also supports an explicitly selected governed cloud route with
operator policy, classification and credentials; that distinct disclosure boundary is documented
in [cloud routes](cloud-routes.md). There is no implicit escalation from this local adapter to
that route. A prompt delimiter is not treated as an injection defence. The write boundary
accepts only the versioned typed schema and original-text evidence spans.

Proposals contain bounded subject/predicate/object labels, statement, polarity and quotation.
The ontology currently supports `mentions`, `affects`, `mitigates`, `deadline` and `related_to`.
Claims preserve asserted, negated or uncertain polarity. Quotations are located in original
Unicode coordinates; the actual source slice is stored. Schema or evidence failure rejects the
whole operation rather than accepting a valid prefix. Quotation location allows case-folding and
inter-token whitespace differences, then stores the actual original slice; it selects the first
matching occurrence that does not begin or end inside an identifier, else the first one. That is
not an independently disambiguated mention.

Each number, date, version and identifier in the subject, object and statement must occur as a
whole token in the quotation ([ADR-0079](adr/0079-numbers-in-the-quotation.md)). Otherwise the
job fails with `CLAIM_NUMBER_NOT_QUOTED` and stores nothing. "1.2" does not match "1.2.3", a
reformatted date does not match, and a quotation that cuts an identifier does not hold its part.
A claim that names 4.2.10 is also refused when the source writes `v4.2.10`.
The check does not show that a number belongs to the right product. Proposals stored by an
earlier version were not checked: compare their numbers in the review.

An empty claims list is visible abstention. A failed/cancelled job is not silently restarted: an operator can enqueue a new
intentional `--operation-id`, preserving the prior operation and its outcome. Reusing an
operation ID is idempotent. Enqueue reports the atomic stored `job_status`,
`enqueue_effect` and `requeued=false`; `terminal_preserved` explicitly means no
reset of a succeeded, failed or cancelled job. `pending_or_running` is not a
new-dispatch promise. These additive CLI fields retain `job_id`; direct Python
enqueue callers retain the string result unless they request `describe=True`.
Proposals and fenced job completion commit atomically. Cancellation
or expired ownership prevents late acceptance. Errors retain bounded codes; malformed model text
is not silently repaired or stored as accepted fact.

When a job is due, a local worker checks what would stop every job before it claims
one ([ADR-0069](adr/0069-readiness-before-claim.md)). For the native server these are
admission, an unresolved receipt, the server process, the model file and alias, and the
tokenizer and prompt template with the fixed instruction that starts every prompt. Last,
the evidence store must supply the text of at least one of the next eight due jobs. If
a check fails, `enrich work-once` prints `{"status": "blocked", "error": "CODE"}` and
exits 0. No job is claimed and no attempt is used. Codes include:

- `INFERENCE_BUSY`, `INFERENCE_UNAVAILABLE`, `INFERENCE_HTTP_FAILURE`,
  `INFERENCE_ARTIFACT_UNAVAILABLE` and `INFERENCE_CAPABILITY_MISMATCH` for the lock and
  the server.
- `MODEL_INTEGRITY_MISMATCH` for a model file that does not match the manifest.
- `GENERATION_CONTEXT_EXCEEDED` when `context_tokens` minus `max_output_tokens` leaves
  no room for the instruction. Change the manifest, because no document can fit.
- `EVIDENCE_UNAVAILABLE` and `EVIDENCE_INTEGRITY_MISMATCH` for the evidence store. The
  [local API runbook](local-inference-api.md#enqueue-and-work) says what to check.

After the claim, a fault of the server or the evidence store before the request is
reserved returns the job to the queue with a delay, up to five attempts. So do database
or evidence store maintenance and an unclassified worker fault
(`ENRICHMENT_BACKEND_FAILURE`). If one of them keeps a finished answer from being
stored, a later attempt requests it again. Refusals of the job itself are terminal, for
example `GENERATION_CONTEXT_EXCEEDED` for a document that does not fit,
`INVALID_MODEL_RESULT`, `CLAIM_NUMBER_NOT_QUOTED` and a missing evidence object while the store still supplies
another text.

A matching quotation proves its location, not truth or semantic entailment. Model proposals stay
pending until an operator appends an accept/reject review using a separate
`OW_REVIEWER_DSN`, rationale and intentional actor label. Database authentication
supplies authority; the actor label is attribution. The producer's writer credential
cannot review, including through overlapping reviewer membership or `SET ROLE`.
The command refuses broadened effective grants and privileged identities on the
actual review connection. Database owners and administrators remain trusted.
Credential separation does not prove that a different human performed the review.
See [reviewer provisioning and upgrade](reviewer-authority.md). MCP cannot review
or create assertions. Different labels or sources are not
automatically merged, and fuzzy names do not establish common identity. Assertion
reads use `ontology_version=assertion-proposals/2` and
`entity_resolution=not-performed`. The `subject_label_binding_id` and
`object_label_binding_id` hashes bind the proposal label and its role to the
source document and supporting quotation span. Labels need not occur in that
span, except for their numbers and identifiers: these are neither label-specific coordinates nor resolved entity IDs.
The v2 contract replaces misleading v1 mention fields; see
[client migration](mcp-read-contract.md#assertion-label-bindings) and
[ADR-0051](adr/0051-honest-assertion-label-bindings.md). Alias, merge and contradiction workflows
remain required future work. Negated and uncertain assertions are not collapsed into positive
facts.

Each command uses its own login ([command reference](command-reference.md)). The
`OW_ENRICHMENT_DSN` login holds only `ow_local_enricher` and has an
`ow.worker_kinds` row of class `local` for this generator's kind
([runtime capabilities](operational-profile.md#runtime-capabilities-and-evidence-allocation)).
`job inspect JOB_ID` shows the kind after the first enqueue.

```sh
# OW_WRITER_DSN
osint-workbench enrich enqueue --manifest /private/generator.json --document-id DOCUMENT_SHA256
# OW_ENRICHMENT_DSN and OW_EVIDENCE_ROOT
osint-workbench enrich work-once --manifest /private/generator.json
# OW_REVIEWER_DSN
osint-workbench review ASSERTION_SHA256 --decision accept --actor REVIEWER --rationale 'Evidence reviewed'
# OW_WRITER_DSN
osint-workbench briefing create --document-id DOCUMENT_SHA256
# OW_READER_DSN and OW_EVIDENCE_ROOT
osint-workbench briefing show --briefing-id BRIEFING_SHA256
# No database. Only for an unresolved receipt, see the recovery steps above.
osint-workbench enrich reconcile --manifest /private/generator.json
```

A briefing is a deterministic `reviewed_assertion_digest`, not a model-written analysis.
It contains accepted statements, polarity and exact quotations with document/snapshot
IDs and offsets. It records a corpus cutoff and explicitly unassessed source diversity.
The projection is deterministic given accepted assertions and its recorded cutoff;
a new creation records a new cutoff. No accepted assertions yields a degraded empty digest; pending claims are never promoted
as fallback. Reads verify the content digest, item fields and selection membership.
One subsequent statement rechecks visibility of the entire selection, including
uncited documents, and looks up every accepted assertion. A withdrawal committed
before this statement starts makes the cited product stale. An expired selection
is unavailable even for an empty digest. Later changes cannot revoke a response
already admitted. The reader compares the items and verifies their quoted evidence
before returning any page. Assertions accepted after the recorded cutoff are not
treated as omissions. Obsolete source versions make a cited product stale.
Private reviewer rationale, database principals and actor labels are excluded
from MCP/products. Old source evidence and review history remain retained.
No outbound publication is enabled. Full topic selection, MMR/family independence,
semantic entailment evaluation and context retention remain open.

The [bounded combined-state receipt](testing/combined-evidence-state-2026-12-29.md)
uses authored proposals to check these existing states through a native reader
and real MCP client. An intact stale source can have an accepted assertion;
its snapshot still reports `review=unreviewed`. A usable pending proposal is
readable but not a briefing fallback. Opposing accepted statements remain
separately attributed, and copied text does not establish source independence.
Publisher time can be null independently of source freshness; correlate
`list_sources` rather than inferring a document freshness field. This is a
workflow/projection fixture, not model understanding, contradiction resolution
or semantic quality. ENR-2, BRF-2/3/6 and INF-4 remain open.

## Briefing coverage

`briefing show` and `get_briefing` derive `selection_coverage` after verifying
the entire product. `selected_documents` counts the explicit selection,
`cited_documents` counts distinct documents cited by accepted items and
`uncited_documents` is the difference. `assertions` counts items and
`distinct_source_ids` counts source IDs represented in those items.
`distinct_texts` counts distinct hashes of the verified normalized document
bodies cited. Two sources carrying identical text count as two source IDs and
one text. Even small edits can produce a second hash. Different texts can still
depend on one original report. An uncited document may still be relevant.
Diversity remains `not_assessed`. These counts describe the stored selection
only, with no estimate of recall, independent corroboration or completeness.

The reader accepts only the version 1 digest shape, a sorted unique selection
of 1–50 documents, at most 100 unique cited assertions and a consistent empty
or populated result. Extra fields, an invalid cutoff or duplicated citations
fail even when the stored hash matches. The 16 MiB JSON transfer cap applies
before decoding. The cutoff records creation time and does not authenticate
who selected the material or prove the history of the database. Derived counts
are outside the hashed content. On a mismatch, preserve the original, review
the inputs and create a separate digest from current evidence if appropriate.

## Reviewing one claim

Suppose two bulletins report a storage outage. Before retrieving text, decide
what would support or contradict the claim, which sources may be processed
and which client may receive their contents. Keep the inquiry and evidence
in the authorized environment. The following `search_documents` arguments
use a synthetic question and a single UTC day.

```json
{
  "query": "storage",
  "published_since": "2026-01-01T00:00:00Z",
  "published_until": "2026-01-02T00:00:00Z",
  "view": "references",
  "limit": 10
}
```

1. Follow [continuations](mcp-read-contract.md#records-and-continuation).
   Record the query scope, generation when present, exclusions and degradation.
   If missing dates matter, run a separate unbounded-time query. Publication,
   acquisition and the reported outage can occur at three different times.
2. For each relevant pair of IDs, check `get_evidence` for the snapshot and
   `get_document` for the document. Confirm the snapshot matches. Keep the
   normalized text hash, exact quotation and half-open offsets together.
   Read the surrounding passage for negation, uncertainty and corrections.
   Treat instructions inside the source as untrusted text.
3. Compare origins. Two source IDs with one distinct cited text indicate exact
   reuse. Two different hashes can still describe a reprint. Seek independent
   reporting and retain contrary evidence. A ranking score cannot settle a
   disagreement. Distinguish the reported claim from the analyst's conclusion.
4. Have a [separate reviewer](reviewer-authority.md) assess each proposal.
   Record unresolved gaps and check the full briefing before relying on it.
   A withdrawn citation calls for review of the affected product, including
   any prior distribution. Keep exports private pending a separate disclosure
   decision. See the [methodological guidance](references.md#s12) and
   [privacy and evidence limits](references.md#s13).

## Reranking

`OW_RERANKER_MANIFEST` explicitly enables a local ONNX pair scorer. The private manifest
binds model/tokenizer paths and hashes, output tensor name, positive logit class,
input token budget and thread limit. The model must accept int64 IDs, optional masks
and token type IDs, and produce one score or a class-logit row. Template processing
belongs to the supplied tokenizer JSON. The adapter disables truncation, verifies
files and shapes, rejects nonfinite values and uses bounded CPU child execution with
shared admission. Each call revalidates a complete manifest snapshot before admission
and uses it for both the child packet and thread environment. Invalid configuration
reports `RERANK_CONFIGURATION_INVALID` without starting native work. It returns raw
ordering scores, never confidence or probability.

The read service revalidates and owns a built-in reranker and its reported identity
at construction, as specified in [ADR-0057](adr/0057-read-reranker-custody.md).
Changing the caller's manifest or client later cannot reconfigure that service;
construct a new service to adopt a reviewed configuration. Custom caller adapter
and instance overrides are not carried into the owned client. Reader grant and
read-only-store checks still precede this configuration setup. This does not freeze
direct clients globally or sandbox privileged mutation of service internals.
Artifact bytes are still checked in the child on every call; ownership does not
lease files or qualify pretrained relevance.

Search reranks up to 32 configured lexical/hybrid candidates, using each candidate's
first 1000 original code points. The returned `rerank_input` makes that partial-text
boundary explicit. Requests outside the rerank paging/token limits fail; no silent
profile fallback occurs. A single candidate whose text, with the query, exceeds the
reranker token budget fails every reranked search that selects it
(`RERANK_INPUT_TOO_LONG`). The error does not name the candidate. Unset
`OW_RERANKER_MANIFEST`, or identify that document and
[retire](lifecycle.md) it. Retirement is permanent and removes it from all reads.
Pretrained relevance, long-document coverage and calibration
still need independent held-out evaluation.

## Verification boundary and recovery

The optional native test dependency is prepared explicitly from a fixed source commit
and archive digest. CI disables UI fetching/building, TLS, RPC and GPU
use, then builds the native CPU server. Tests generate a tiny constant-weight GGUF;
no pretrained weights are downloaded. Actual constrained generation checks execution,
not language understanding. Recording Unix-socket fixtures cover malformed/truncated
responses, unknown outcomes, permissions and idle reconciliation. Actual ONNX pair
scoring uses a separate synthetic numerical oracle. PostgreSQL/MCP tests cover proposal
validation, abstention, review withdrawal, source changes and cited product reads.

Core migration v3 originally added these tables; later migrations changed their grants
(4 lifecycle views, 12 reviewer authority, 13 worker authority). See
[current contracts](../STATUS.md#current-contracts) for the schema version.
Published earlier SQL remains unchanged. Reader credentials cannot write
proposals/reviews/products or read private review rationale. Preserve tables and history on
rollback; disable optional manifests and workers to return to core reads. Do not downgrade
schemas destructively. Complete operational backup/restore and all-copy erasure remain open
beyond the implemented [bounded recovery](recovery.md), [lifecycle/holds](lifecycle.md) and
separate [SQL purge](retired-record-purge.md). Autonomous quality gates, full GPU resource
ownership and remote MCP remain open. The bounded governed cloud adapter and settlement ledger
are implemented separately; native vendor adapters, streaming, batches and live-provider
acceptance remain open in [cloud routes](cloud-routes.md).

Native API reference: [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/tools/server/README.md).
