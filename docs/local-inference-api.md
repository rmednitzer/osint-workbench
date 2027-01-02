# Operator-controlled local inference API

This opt-in generation profile connects existing compatible chat servers over
loopback HTTP or TLS to a configured private IP. Native llama.cpp Unix-socket
generation and local ONNX embeddings/reranking remain available independently.
This is a client integration, not a deployed inference server, embedding API or
remote MCP service. See [ADR-0052](adr/0052-local-inference-chat-api.md).

## Qualify the backend before selection

The operator must qualify and retain private evidence for the actual server
revision, model weights/revision and licence, alias, chat template, JSON Schema
support, context limits, resource/concurrency limits, authentication and TLS.
Disable remote model forwarding, provider sessions and metered upstreams; verify
that server/container egress prevents unintended external inference. A local
Ollama address can forward to cloud models. IP locality and EU hosting alone
prove neither local execution nor sovereignty. Keep model/runtime configuration
under operator custody for the duration of work.

The manifest's qualification and model-revision digests identify those operator
records. The application cannot verify the server's live weights or forwarding,
billing, jurisdiction or library composition. The existing native socket profile
has stronger local executable/model-file checks. The API profile has no exact
native tokenizer preflight or literal-control-token guarantee. Separate chat
roles do not eliminate prompt injection. Schema and quotation checks establish
bounded proposal structure and located quotations, not entailment or truth.

Qualify the exact server/model combination. Ollama and vLLM document compatible
structured-output fields, but authored HTTP fixtures and the pinned native chat
test do not establish acceptance of every vendor version or pretrained model.
No model is fetched, pulled or started by configuring this profile.
For llama.cpp, retain the native profile's [version, feature and advisory checks](local-intelligence.md#server-version-and-options);
the synthetic test pin is not an operational adoption decision.

## Private manifest

Store the JSON outside the repository. A synthetic loopback example follows;
replace the two evidence digests with the actual reviewed private records.

```json
{
  "schema_version": 1,
  "adapter": "local-openai-chat/1",
  "endpoint": "http://127.0.0.1:11434/v1/chat/completions",
  "model": "synthetic",
  "operator_controlled": true,
  "remote_forwarding": false,
  "metered": false,
  "qualification_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "model_revision_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "data_classes": ["public"],
  "max_input_bytes": 65536,
  "max_output_tokens": 1024,
  "timeout_seconds": 45
}
```

HTTP accepts literal loopback addresses. Private LAN endpoints require HTTPS,
a literal RFC1918 or IPv6 ULA address with a matching certificate IP SAN, and
`credential` using the existing [file/systemd references](api-acquisition.md#credential-custody).
The manifest bounds are `max_input_bytes` 1 to 65536 (default 65536),
`max_output_tokens` 1 to 8192 (default 1024) and `timeout_seconds` 1 to 120
(default 45). The prompt is also limited to 32000 characters.
Hostname discovery, public/link-local addresses, redirects and ambient proxies
are unsupported. Only `/v1/models` and `/v1/chat/completions` are called. Provider
or metered remote inference belongs to the separate [governed cloud profile](cloud-routes.md).

For a private CA, add `ca_path` and `ca_sha256`. The final path must be a bounded
regular file, without a symlink; its bytes must match the digest. Parent paths
remain operator-trusted. The configured CA replaces system roots for this client.
Otherwise verified system TLS trust is used. There is no insecure TLS option.
For bearer authentication, select a managed `credential` reference. A missing or
unsafe reference fails before network dispatch. Credentials never enter model
messages, durable markers or error text; exact active-token echoes in decoded
output are refused. This is not general secret detection or memory zeroization.

## Enqueue and work

Explicitly classify the input using a class permitted by the manifest. The two
commands need different logins ([command reference](command-reference.md)):

```sh
# OW_WRITER_DSN
osint-workbench enrich enqueue --local-api-manifest /private/local-api.json --document-id DOCUMENT_SHA256 --data-class public
# OW_ENRICHMENT_DSN and OW_EVIDENCE_ROOT
osint-workbench enrich work-once --local-api-manifest /private/local-api.json
```

The `OW_ENRICHMENT_DSN` login holds only `ow_local_enricher` and has an
`ow.worker_kinds` row of class `local` for this generator, inserted by the
database administrator ([runtime capabilities](operational-profile.md#runtime-capabilities-and-evidence-allocation)).
`work-once` also exits 0 after a failed job or when it is `blocked`, so read
`status` in the output.
Enrichment refuses a document over 16000 code points
(`ENRICHMENT_DOCUMENT_LIMIT`), whatever the manifest input budget allows.

Select exactly one native manifest, local API manifest or governed cloud route.
A local API manifest does not select a cloud fallback. Workers claim only jobs
with its exact generator identity. Changing the endpoint, qualification, model,
trust or budgets creates another identity; old jobs are not rerouted. Credential
value/reference rotation alone does not select another identity. Unclassified
or denied input is never sent to the API. Existing accepted-job deduplication is not
a reset command. Enrichment enqueue reports `job_status`, `enqueue_effect` and
`requeued=false` from the same SQL statement. `terminal_preserved` means the
existing succeeded/failed/cancelled job was retained; `pending_or_running` reports
nonterminal work, not a new-dispatch promise. Later transitions can change that
state. Use a new intentional `--operation-id` to request a new operation.

When a job is due, a worker first checks what would stop every job. It claims a job
only if all of these checks pass:

| Check | Codes if it fails |
| --- | --- |
| `max_input_bytes` leaves room for the fixed instruction at the start of every prompt | `LOCAL_API_INPUT_LIMIT` |
| The credential and the CA file can be used | `CREDENTIAL_UNAVAILABLE`, `CREDENTIAL_UNSAFE`, `CREDENTIAL_INVALID`, `LOCAL_API_TRUST_INVALID` |
| Admission is free and no receipt is unresolved | `INFERENCE_BUSY`, `INFERENCE_OUTCOME_UNKNOWN`, `INFERENCE_LOCK_UNSAFE` |
| The server answers in time and lists the configured alias | `LOCAL_API_UNAVAILABLE`, `LOCAL_API_HTTP_FAILURE`, `LOCAL_API_MODEL_UNAVAILABLE`, `FETCH_DEADLINE` |
| The evidence store supplies the text of at least one of the next eight due jobs | `EVIDENCE_UNAVAILABLE`, `EVIDENCE_INTEGRITY_MISMATCH`, `EVIDENCE_STORE_BUSY` |

If a check fails, `work-once` prints `{"status": "blocked", "error": "CODE"}`. No job
is claimed and no attempt is used, so the queue continues when the cause is gone. An
outage of the server therefore costs no queued job. Before planned work on the
server, still stop the timer and let a running tick finish: a server that stops
during a request leaves an uncertain outcome. The reasons are in
[ADR-0069](adr/0069-readiness-before-claim.md).

For an evidence code, check the mount, `OW_EVIDENCE_ROOT` and the read access of the
worker account first. If the store is right and only these documents are damaged,
restore their objects or cancel their jobs with `osint-workbench job cancel JOB_ID`
(`OW_WRITER_DSN`).

After the claim, a refusal that belongs to the job is terminal. Examples are a denied
data class, an invalid answer and a missing evidence object while the store still
supplies another text. A fault of the server or the store between the claim and the
request returns the job to the queue with a delay and uses one of its five attempts. So
does maintenance that keeps a finished answer from being stored (`LIFECYCLE_BUSY`). A
later attempt then requests it again. To redo a failed job, enqueue its document with a
new `--operation-id`.

The model-list probe checks the exact alias without submitting generation. It runs
before the claim and carries the credential but no job data.
The POST uses non-streaming structured chat, a fixed system message and separate
user input, bounded input/request/response bytes and an output-token request. The
probe and the POST share `timeout_seconds`: the POST gets the time that the probe left
over. The claim and the evidence reads do not count. If they take longer than 60
seconds, the POST is not sent and the job returns to the queue with `FETCH_DEADLINE`.
No tools/functions or automatic retries are sent.
Application byte bounds are not a server memory quota or context-fit proof.
Complete output must have one matching-model choice and a recognized terminal
reason. Truncation, refusal, tool calls and invalid schema accept no proposals.
Typed output still passes original-text quotation validation and fenced SQL
acceptance as pending review. This does not establish independent human review or workspace authorization;
use the [separate reviewer credential](reviewer-authority.md).

## Ambiguous outcome and explicit resolution

All cooperating local profiles use the same `OW_INFERENCE_LOCK` and private custody
protocol. An API receipt is written when the connection for the POST is open,
including TLS, and before anything is sent on it. A server that cannot be reached
leaves no receipt. The receipt records only operation UUID, generator identity and
request hash. It contains no endpoint, credential, prompt or source body. The
receipt is the lock path with `.unknown` appended. A timeout, disconnect,
malformed/unrecognized completion or HTTP error after submission retains the
reservation. Further cooperating inference is blocked even after the worker dies. A
terminal application validation/refusal error after a recognized completion releases
admission. Job fencing still prevents obsolete/cancelled results from being
accepted.

**An unresolved receipt stops all enrichment on this lock path until you resolve
it.** Each tick with due work ends as `blocked` with `INFERENCE_OUTCOME_UNKNOWN` and
the unit fails. Nothing is claimed or sent, so queued jobs stay as they are and you
can take the time that the evidence needs. Inspect the original job. It may
have failed with that code or remained `running` after a worker stopped.

1. Optional: stop the timer, so that no further failed tick is recorded. The queue
   does not depend on it. `systemctl is-active` prints `activating` while a tick runs.

   ```sh
   sudo systemctl disable --now osint-workbench-enrich-local-api.timer
   systemctl is-active osint-workbench-enrich-local-api.service
   ```

2. Use backend-specific operational evidence to establish that the named request
   has terminated, or stop and verify the relevant backend work. A health/model
   probe, caller timeout, job cancellation or idle unrelated backend is
   insufficient. Retain a private evidence record and compute its SHA-256.

3. Read `operation_id` from the private receipt and reconcile. Run the command as
   the account that owns the receipt, with the same `OW_INFERENCE_LOCK`. With
   another lock path, including the default of another account, it inspects a
   different lock and reports `idle`. It needs no database or API credential. Note
   `operation_id` and `generator_id` first. For manual runs, the receipt is
   `$OW_INFERENCE_LOCK.unknown` (by default
   `/tmp/ow-inference-<uid>.lock.unknown`). Run the same command without `sudo`,
   with your lock path and manifest. `INFERENCE_BUSY` means that another process
   holds the lock at that moment. Repeat the command.

   The resolution prevents the same operation from being sent again
   through this lock and its retained resolution record. The lease lasts
   `timeout_seconds` plus 120 seconds. If the job is still `running` after
   lease expiry and has an attempt left, a worker can claim it. If it
   reaches the resolution check, the attempt fails with
   `INFERENCE_OUTCOME_UNKNOWN`. At the claim limit the queue records
   `ATTEMPTS_EXHAUSTED` without submitting. A tick can then move to
   another job. Inspect the original row even if the tick returns idle.
   An authorized writer can cancel a running job before reconciliation
   with `osint-workbench job cancel REQUEST_UUID` (`OW_WRITER_DSN`).
   Cancellation does not resolve the receipt or verify termination.

   For the supervised service:

   ```sh
   sudo cat /var/lib/osint-workbench-enrich/inference.lock.unknown
   # No database credential. Runs as the receipt owner.
   sudo -u osint-workbench-enrich env OW_INFERENCE_LOCK=/var/lib/osint-workbench-enrich/inference.lock \
     /opt/osint-workbench/venv/bin/osint-workbench enrich reconcile \
     --local-api-manifest /etc/osint-workbench-enrich/local-api.json \
     --request-operation-id REQUEST_UUID --confirm-terminated \
     --termination-evidence-sha256 EVIDENCE_SHA256
   ```

4. Find the document of the job. Its `job_id` equals `REQUEST_UUID`.
   [`job list`](operational-profile.md#failed-jobs) includes `document_id` for
   listed failures. `job inspect` omits the payload. To check any job state and
   recover the data class and operation ID, query the database with the writer
   login (`OW_WRITER_DSN`). Keep its password in a password file, off the
   command line.

   ```sh
   # OW_WRITER_DSN
   psql "$OW_WRITER_DSN" -v job=REQUEST_UUID <<'SQL'
   SELECT status, last_error, payload->>'document_id' AS document_id,
          payload->>'data_class' AS data_class,
          payload->>'operation_id' AS operation_id
   FROM ow.jobs WHERE job_id = :'job';
   SQL
   ```

   Versions before [ADR-0069](adr/0069-readiness-before-claim.md) gave the same code
   to queued jobs that were never sent. To list every job with this code, replace the
   last line of the query. `GENERATOR_SHA256` is the `generator_id` of the worker:

   ```sql
   FROM ow.jobs WHERE kind = 'document.enrich/GENERATOR_SHA256'
     AND status = 'failed' AND last_error = 'INFERENCE_OUTCOME_UNKNOWN';
   ```

5. After [checking the failure](operational-profile.md#failed-jobs), start
   a replacement only if it is separately authorized. Preserve the document,
   data class and generator identity. Use a new `--operation-id` (letters,
   digits, `_` and `-`, starting with a letter or digit, at most 96
   characters). Repeating an [identical request](workflows.md#retry-an-enqueue-or-start-new-work)
   returns the retained job. The operation ID alone cannot identify it.
   The example assumes the original classification was `public`.

   ```sh
   # OW_WRITER_DSN
   osint-workbench enrich enqueue --local-api-manifest /private/local-api.json \
     --document-id DOCUMENT_SHA256 --data-class public --operation-id after-incident-1
   ```

6. If you stopped the timer, enable it again with
   `sudo systemctl enable --now osint-workbench-enrich-local-api.timer`.

The failed job stays failed after re-enqueueing and counts in
[aggregate health](operational-profile.md#aggregate-health) until you
[acknowledge](operational-profile.md#failed-jobs) it. Do not purge documents to clear
it.

`enrich reconcile` records an **operator termination attestation**, not independent proof.
It writes/fsyncs a private `ow-inference-resolution-REQUEST_UUID.json` audit in the lock directory before
removing the exact marker. Earlier lock-basename audit records are retained; this client does not adopt or
remove them automatically. Current resolution always requires explicit confirmation.
A retry after write-before-unlink failure accepts only
the identical evidence digest. Conflicting, unsafe or partial audit records stay
blocked and require private operator recovery. Preserve audit records under the
operator's retention/backup policy; they are not checkpointed or shared through
MCP. A resolved marker does not reset/retry the failed job or authenticate an
independent assertion reviewer. Keep the records in the lock directory: the worker
reads them there before it reserves a request, and without its record the job of a
killed worker would be sent again.

[Native marker custody](inference-marker-safety.md) still assumes cooperating
trusted processes sharing one stable lock path. It is not a same-UID sandbox or
cross-host scheduler. Never remove/change the lock or bypass a reservation to
restore throughput. Before binary rollback, stop workers, establish termination
and resolve API receipts using this version; older clients refuse the new format.


## Optional bounded supervised worker

`enrich work --local-api-manifest /private/local-api.json --max-jobs 4` processes
only already-enqueued jobs for that exact generator identity. The limit accepts
1–32 claims and defaults to 4. Native/cloud batch selection is refused; their
existing work-once commands remain separate. The tick stops at the first failed job
or [failed check before a claim](#enqueue-and-work) and then exits 1. Earlier accepted
proposals/abstentions stay committed. Its JSON contains aggregate counts and
`blocked`, which is null or the code of the failed check. Watch the state of the unit,
because `failed_jobs` does not rise in an outage. `idle_observed` is a bounded
observation of due work; `limit_reached` means the claim cap was reached, not that
another job exists. Neither is an empty-queue guarantee. No tick enqueues, resets or
approves work.

The opt-in `osint-workbench-enrich-local-api.service` and matching timer require:

- A separate `osint-workbench-enrich` OS account in the explicitly provisioned
  evidence-sharing group, and its own database login that is a member of
  `ow_local_enricher` only. The worker refuses `ow_writer` or any additional role
  (`UNSAFE_WORKER_IDENTITY`).
- One `ow.worker_kinds` row for that login, inserted by the database
  administrator. A missing row, wrong class or different generator stops startup
  with `WORKER_REGISTRATION_MISSING` before the queue or server is checked.
  One login holds one kind, so update the row after a manifest change that
  alters `generator_id`.

  ```sql
  -- Database administrator. LOGIN is the service's database login.
  INSERT INTO ow.worker_kinds (database_principal, kind, execution_class)
  VALUES ('LOGIN', 'document.enrich/GENERATOR_SHA256', 'local');
  ```

  `enrich reconcile --local-api-manifest FILE` prints `generator_id` without a
  database when no receipt is held. Run it under your own lock path.
- `/etc/osint-workbench-enrich/runtime.env` selecting only `OW_ENRICHMENT_DSN`, and
  `local-api.json` readable by the service through a root-owned private directory.
  Producers enqueue separately with `OW_WRITER_DSN`; the service never enqueues.
- A root-only `local-api-token` loaded by systemd, referenced in the manifest as
  `{"kind":"systemd","name":"local-api-token"}`. Token values never belong in
  the manifest, unit, environment or journal. This template requires a token.
- Previously provisioned group-readable evidence; do not broaden a private tree
  implicitly. The service mounts evidence read-only and cannot review proposals.

The service defaults to loopback network access. Private-LAN inference needs an
explicit reviewed address allowance plus the existing authenticated TLS manifest;
database connectivity must also fit the selected allowance. Resource/supervisor
limits and timer cadence are examples, not SLOs or backend memory/context proof.
Provision and test the account/storage/configuration before enabling the timer.

`OW_INFERENCE_LOCK` points into persistent private systemd StateDirectory at
`/var/lib/osint-workbench-enrich/`. Do not replace it with PrivateTmp or delete it
on restart. An uncertain request keeps its marker across ticks/restarts; another
tick cannot establish remote termination or safely replay it. Follow the explicit
reconciliation procedure above. The timer never confirms termination. Admission
coordinates cooperating processes with this account/path, not other accounts,
backend clients, hosts or GPU schedulers. Provision backend capacity independently.

Disable/stop the new timer and service to roll back supervision. Preserve unresolved
markers and job outcomes. Synthetic service acceptance does not qualify actual
Ollama/vLLM models, forwarding policy, licences or semantic usefulness.
