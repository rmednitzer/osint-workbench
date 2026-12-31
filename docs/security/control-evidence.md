# Secure-development control evidence

This register is the initial bounded technical selection for the current
single-operator CLI and stdio profiles. It does not assess an ASVS level, every
applicable control, the complete roadmap or a production deployment. A control's
presence here is an allocation and evidence inventory, not a conformance result.
The [alignment review](../testing/roadmap-alignment-2026-10-19.md) identifies the
review baseline; candidate test results must be read from their exact CI revision.

## Reference identity and assessment vocabulary

The selected source is OWASP ASVS **5.0.0**, English JSON at the upstream
`v5.0.0_release` tag, linked in [S3](../references.md#s3). The retrieved file's SHA-256 is
`bcdbec214d70abcfad9284a31d4f9e5134305831d628aad3aa85d7e26626cb35`.
The identifiers below were checked against that file. Summaries are deliberately
short; the versioned source defines the actual requirements.

- **Partial:** implemented controls and discriminating tests exist for named
  paths; broader applicability, deployment or verification remains unresolved.
- **Not assessed:** no claim is made from a reference, scanner result or nearby
  test. This applies to controls outside this initial selection.
- **Not applicable:** requires a documented feature/boundary rationale. No
  blanket browser, authentication or remote-profile exclusion is made here.

No selected control is marked completely satisfied in this review.

## Selected ASVS controls

Paths in the implementation column are under `src/osint_workbench/`.

| ASVS 5.0.0 | Bounded allocation | Implementation and discriminating tests | Assessment and remaining scope |
| --- | --- | --- | --- |
| V1.2.4 | Parameterized database operations | `database.py`, `jobs.py`, `cloud.py`, `record_purge.py`; [collector SQL denials](../../tests/test_collector_role.py), [reader grants](../../tests/test_reader_authority.py), [accounting concurrency](../../tests/test_cloud_settlement.py) | Partial. Bound values and fixed internal SQL fragments are reviewed; these tests do not prove every query, query plan, extension or future adapter safe. Broad writer authority remains a separate open issue. |
| V1.2.5 | Fixed runtime subprocess arguments | `collection.py`, `api_acquisition.py`, `local_encoder.py`, `local_reranker.py`; [hostile acquisition inputs](../../tests/test_acquisition_audit.py), [encoder packets](../../tests/test_encoder_packet.py), [child lifetime](../../tests/test_inference_child_lifetime.py) | Partial. No source-selected shell/program path; bounded parser/model children are not complete filesystem/network sandboxes. Native runtime and operator-selected artifact trust remain dependencies. |
| V1.3.6 | Constrain outbound acquisition | `fetch.py`, `api_http.py`, `oauth.py`; [DNS limits](../../tests/test_dns_policy.py), [address fallback](../../tests/test_address_fallback.py), [TLS](../../tests/test_tls_transport.py), [API transport](../../tests/test_api_transport.py), [OAuth](../../tests/test_oauth.py) | Partial. Actual configured paths enforce public-address pinning, TLS identity and redirect policy. Representative Internet/public-PKI/provider behavior and future browser/proxy paths remain unaccepted. |
| V1.5.1 | Reject unsafe XML feed parsing | `feed_parser.py`; [entity and malformed-feed cases](../../tests/test_core.py), [native acquisition](../../tests/test_acquisition_audit.py) | Partial. Applicable to the bounded RSS/Atom parser; generic legal XML, archives and PDF are unimplemented and require separate controls. Resource limits do not establish hostile native-parser containment. |
| V1.5.2 | Decode data into bounded declared types | `api_parser.py`, `contracts.py`, `recovery.py`; [strict API envelopes](../../tests/test_api_parser.py), [core contracts](../../tests/test_core.py), [recovery refusal](../../tests/test_recovery.py) | Partial. Source/wire/checkpoint data cannot select executable object constructors. This is not assurance of all native model formats or third-party transitive deserializers. |
| V2.2.2 | Enforce validation inside trusted application paths | `mcp_server.py`, `api_acquisition.py`, `cli.py`; [actual MCP protocol errors](../../tests/test_mcp_protocol.py), [API admission](../../tests/test_api_acquisition.py), [operator file admission](../../tests/test_operator_input.py) | Partial. Unknown tools/fields and unsafe bounded inputs are refused before effects in tested paths. Remote authentication and principal/workspace isolation remain unimplemented. Separate reviewer SQL authority is implemented; human independence and deployment custody remain unqualified. |
| V5.3.2 | Construct evidence file paths from validated digests | `evidence.py`; [digest refusal and symlink boundary, tampering](../../tests/test_core.py) | Partial. Object paths come from a checked SHA-256 digest under the store root. Operator-selected roots, manifests and checkpoint paths remain trusted input with parent-directory custody outside the claim. |
| V13.2.2 | Least-privilege database accounts per component | `database.py` identity checks and migrations; [reader](../../tests/test_reader_authority.py), [collector](../../tests/test_collector_role.py), [reviewer](../../tests/test_reviewer_authority.py), [worker](../../tests/test_worker_authority.py) authority | Partial. The general `ow_writer` operator capability stays broad. A supervised dispatcher egress boundary, OS account provisioning on real hosts and database administrators are outside these tests. |
| V16.5.1 | Return fixed error codes to MCP clients | `mcp_server.py`; [backend-failure canary and malformed parameters](../../tests/test_mcp_protocol.py) | Partial. Covers the stdio tool boundary. Other output surfaces are not assessed by this row. |

### Scoped evidence reads

[ADR-0066](../adr/0066-scoped-evidence-reads.md) extends the partial coverage
above. V1.2.4 uses fixed SQL and bound source, time and query values across
[lexical](../../tests/test_search.py) and [hybrid](../../tests/test_vector_index.py)
candidate selection. V1.5.2 covers the closed, bounded briefing input with
[recomputed-digest counterexamples](../../tests/test_intelligence.py).
V2.2.2 checks the [advertised tool schemas](../../tests/test_mcp_protocol.py)
and independently enforces intervals in the reader before executing a query.
This leaves database administration, source authenticity, independent review
and cross-workspace authorization outside the tested claim.

## Project coding rules and STPA allocation

The twelve [coding rules](secure-development.md#coding-rules) remain the local
implementation contract. Acquisition and credential tests allocate SC1/SC3/SC6;
immutable evidence, fencing, lifecycle and recovery tests allocate SC2/SC4/SC8;
installed-wheel, publication and exact-set signing checks allocate SC5; explicit
cloud policy/reservations/settlement allocate SC7. The detailed controller,
feedback, unsafe-action and residual allocations remain in
[STPA](../assurance/stpa.md). This register does not create new hazard IDs or
reinterpret a test count as hazard closure.

Operator text/source-file admission was a concrete gap: named pipes blocked
before validation and text import read without a byte cap. The successor uses
the existing guarded regular-file reader with fixed call-site limits. Actual CLI
negative cases cover FIFO/device/directory/symlink/missing/oversized/malformed
inputs; growth and exact-byte/Unicode cases preserve the valid boundary.
Regular-file I/O still has no physical deadline, and parent custody remains an
operator assumption.

A synthetic provider-echo probe also found that schema-valid output could return
the active dispatch credential. The successor checks decoded typed strings/keys
before accepting application effects, retaining the completed attempt's usage or
reservation and fixed refusal diagnostic. [Credential tests](../../tests/test_cloud_credentials.py)
cover all credential channels, literal/JSON-escaped echoes and actual native
TLS/ledger/assertion/retry boundaries. This is an exact active-token backstop;
arbitrary encodings, other secrets and general DLP remain outside the guarantee.

## Lifecycle, supply chain and unresolved assurance

NIST SSDF SP 800-218 **v1.1** remains the adopted lifecycle reference [S2](../references.md#s2).
Requirements/ADRs/STPA, intentional review, locked inputs, installed tests,
protected merges, source/artifact scans, provenance and vulnerability reporting
provide project evidence. This is not an SSDF practice-by-practice assessment,
independent organizational assurance or proof of effective vulnerability-response
staffing. Those broader assessments remain open.

The [static gate](../../CONTRIBUTING.md#bounded-static-analysis) applies mypy
to application modules except the individually explained discovery exclusions in
[pyproject.toml](../../pyproject.toml). Ruff's security rules cover application
and script Python. Reviewers must check the stated reasons for line-level
exceptions, including trust in the build environment and synthetic test inputs.
The [scope review](../testing/static-analysis-2026-12-31.md) records the
new-file and suppression controls and the remaining type diagnostics.
SQL, native code, model quality and dependencies need separate checks. Zero open
hosted alerts is an observation, not proof of security. Python/native-file
inventories and supplementary notices retain incomplete native/OS/model
composition and unresolved redistribution outcomes.

ASVS V15.1.1 asks for documented risk-based time frames for remediating
vulnerable components and updating libraries. None are documented, so this
control is open and not selected above. Choosing them is a maintainer decision.

Before a broader profile or release claim, the maintainer must select its
applicable controls, identify evidence and residuals, and perform the missing
verification. In particular: human reviewer independence and credential custody,
label-specific semantic support, broader producer authority separation, complete
static/type coverage, restricted
content and query-disclosure controls, remote MCP authorization, representative
model/provider behavior, deployment isolation and full recovery remain open.
No certification, regulatory applicability or legal redistribution clearance is
established here.

## Retained-output acceptance review — 2026-10-20

At baseline `b31ae468bbdc22ea3a8d14b326f00dd0dbf402c1`, the character worker's
uniqueness-conflict handling did not verify retained output before success.
[ADR-0059](../adr/0059-chunk-output-integrity.md) adds bounded SQL set comparison
before downstream acceptance. This applies coding rules 3, 9 and 11: parameterized
values, explicit integrity refusal and transactional fenced completion. It keeps
immutable conflicting rows and records a fixed error instead of repairing history.

Verification remains revision-bound to installed native tests and independent
review. This targeted correction and the existing static gates do not establish
complete coding-standard or ASVS conformance. Broader writer authority, historical
output qualification and the backlog's hybrid-search expiry race remain open.

Successor note, 2026-12-24:
[ADR-0060](../adr/0060-expiry-safe-hybrid-pagination.md) closed the hybrid-search
expiry race named above.
[ADR-0064](../adr/0064-security-scan-control-boundaries.md) adds separate chunk,
local enrichment and dispatcher SQL capabilities, exercised by
[worker authority tests](../../tests/test_worker_authority.py); operator writer
authority remains broad. [ADR-0068](../adr/0068-domain-observation-history.md)
observation history adds bounded paths to V1.2.4 and V1.5.2, exercised by
[observation tests](../../tests/test_observations.py). Historical chunk output
qualification remains open and ASVS completeness is unchanged.
