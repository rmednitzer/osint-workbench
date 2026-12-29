# Acceptance coverage review — 2026-12-29

## Scope and evidence

SEC-20 asks for the covered and uncovered parts of E02, E04 to E09, E11 and E12.
This is a source and assertion review of
`fecfebeeb6d11d45e658b94c1dfdd262bd4c45c6`, tree
`ec78572fcda6d9a1e1cb25a57d2de8ca01e2afe3`. The
[verification plan](verification-plan.md#scenario-matrix) supplies the actions
and pass conditions. The sections below distinguish exercised subsets from
uncovered obligations; each obligation has an open
[backlog](../implementation-backlog.md) owner. The review does not change the
full-scenario NOT RUN markers.

[Verify foundation run 52528834226](https://github.com/rmednitzer/osint-workbench/actions/runs/52528834226),
attempt 1, ran on a `push` to `main` at that exact source. All 16 jobs succeeded,
including `repository-policy`, `installed-artifact`, `acceptance`, both build
and continuity profiles, signing and consumer verification. Relevant installed
suite results are:

| Job | Runtime | Result |
| --- | --- | --- |
| [Ubuntu 24.04 / Python 3.12 / verify, 162516873786](https://github.com/rmednitzer/osint-workbench/actions/runs/52528834226/job/162516873786) | CPython 3.12.3 | 2,473 passed, 0 skipped, 0 warnings |
| [Ubuntu 26.04 / Python 3.14 / verify, 162516972509](https://github.com/rmednitzer/osint-workbench/actions/runs/52528834226/job/162516972509) | CPython 3.14.4 | 2,473 passed, 0 skipped, 0 warnings |

Both suites enabled the required database and native fixtures. The two tested
distribution sets agreed, and their manifests bound that source/tree, run and
attempt. Distribution digests:

| Distribution | SHA-256 |
| --- | --- |
| `osint_workbench-0.1.0.dev1-py3-none-any.whl` | `31ebadfe26569a9754bca5ad50cd1e0b25e91ae059e292891498c28c6d2ebb62` |
| `osint_workbench-0.1.0.dev1.tar.gz` | `36cd7ab3c1cfcf18c1eab053bf1e4adc53e90f8d30eb64185f2345217ffd6b08` |

[CodeQL run 52528833247](https://github.com/rmednitzer/osint-workbench/actions/runs/52528833247),
attempt 1, event `dynamic`, also succeeded at that source: `Analyze (actions)`
and `Analyze (python)` both passed. These facts were rechecked on 2026-12-29.
This review adds no execution result for a later revision. Historical
[service receipts](README.md#disposable-service-acceptance) retain their separate
source and profile; they are not current operational-host acceptance.

The named tests below were inspected for the assertion they supply. Passing the
installed collection establishes their bounded fixture result, not a combination
of every action in a full scenario, arbitrary hostile inputs, live source or
assistant compatibility, pretrained quality, or deployment isolation on an
operational host. No private source catalogue or operational data was used.

## E02 — Replay, updates and concurrency

Action includes identical-version replay, concurrent **processes**, then changed bytes for one logical key.

Concrete anchors:

- [test_integration.py](../../tests/test_integration.py) `test_replay_versions_heads_outbox_and_reader`: an identical ingest returns the original ID, changed content gets a different ID, old content stays readable, replay does not rewind the head, and two jobs remain.
- [test_source_reconciliation.py](../../tests/test_source_reconciliation.py) `test_collection_restores_exact_prior_representation_without_duplicate_jobs`: a feed returns to its earlier representation and reuses the original document IDs without creating duplicate jobs.
- [test_workflows.py](../../tests/test_workflows.py) `test_collection_exclusion_replay_and_disabled_state`: an overlapping collector call returns `busy`; two serialized accepted runs retain their counts. This uses one worker thread, not concurrent ingestion processes.
- [test_integration.py](../../tests/test_integration.py) `test_installed_text_import_preserves_utf8_evidence_and_reader_contract`: the installed import entry point preserves exact raw UTF-8 bytes and the reader returns verified text with a stored snapshot reference.

| Pass-condition part | Source coverage and limit | Uncovered obligation / owner |
| --- | --- | --- |
| One snapshot per source/raw version; no duplicate accepted rows | Sequential single-document replay and feed representation reuse have ID/count oracles. They are not a composed, per-profile snapshot-count proof under process races. | **ACQ-21**: explicit snapshot/document/run count oracle under concurrent processes. |
| Changed version retained | Sequential changed-content case retains the old document and selects the new head. | **ACQ-21**: compose changed-version admission with concurrent replay, rather than transfer sequential results to that race. |
| Stable provenance | Installed import checks exact raw bytes and verified reader text; representation tests retain/reuse IDs. | **ACQ-21**: verify every accepted ID's source/raw/normalized lineage after the race. |
| No lost run outcomes | Serialized collector calls retain successful counts; a competing call is explicitly busy. | **ACQ-21**: account for every process's accepted, busy or refused outcome and durable admitted run, without treating thread exclusion as process replay evidence. |
| No integrity errors | The installed read verifies one fixture's evidence. | **ACQ-21**: verify the resulting accepted reference graph and evidence after concurrent replay/update. |

## E04 — Search semantics and corpus generation

| Pass-condition part | Exercised subset and limits | Remaining obligation and owner |
| --- | --- | --- |
| exact term/identifier IDs, lexical order and ties | [test_search_rules.py](../../tests/test_search_rules.py) `test_documented_lexical_rule` and `::test_identifier_results_have_a_stable_order_across_pages` | Covered bounded native oracles; language semantics/long-corpus/model-answerability limits remain RET-4/RET-5/RET-9/RET-12, not an E04 full-pass claim. |
| no-match differs from outage | Empty native results are checked by [test_integration.py](../../tests/test_integration.py) `test_mcp_real_client_roundtrip`; generic failure is checked over real stdio by [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_actual_stdio_preserves_seven_read_tools_schemas_errors_and_native_child_pipes`, with a substituted backend | RET-13: pair a genuine no-hit query with a real database outage and recovery through installed native search/MCP; generic fixture failure alone does not establish this. RET-2/RET-11 keep their known inference/setup-code gaps. |
| single accepted generation during concurrent refresh; exact snapshot references | [test_vector_index.py](../../tests/test_vector_index.py) `test_real_pgvector_ranking_generation_switch_and_rollback` is sequential; `test_mcp_real_client_roundtrip` checks exact document/snapshot reference pairs. `VectorIndex.search` uses repeatable read and one selected generation | RET-13: a barrier-controlled activation/read race with independent old/new generation membership and snapshot-ID oracle. Source structure and sequential switch tests are partial evidence, not the concurrent proof. |

## E05 — Freshness and failed collection

Action includes controlled time, no new articles, stopped scheduling, failed fetch and missing,
future and malformed publisher dates.

Concrete anchors:

- [test_scheduled_collection.py](../../tests/test_scheduled_collection.py) `test_durable_due_conditional_revalidation_and_private_sql`: due/not-due and actual conditional 304 paths retain the corpus and durable validator/run state across a new database instance.
- [test_tls_collection.py](../../tests/test_tls_collection.py) `test_tls_failure_preserves_retained_state_and_full_retry_is_unconditional`: a real TLS refusal preserves previous evidence, validators and `last_success`, records the fixed failure and enforces the reserved due time.
- [test_health.py](../../tests/test_health.py) `test_native_reader_aggregates_disabled_sources_freshness_and_job_thresholds`: actual SQL-backed health covers configured freshness, disabled sources, stale thresholds, errors and unconfigured output.
- [test_api_parser.py](../../tests/test_api_parser.py) `test_timestamp_uses_existing_strict_rfc3339_contract`: malformed/naive/out-of-range API publication values are refused. This is not a feed-date or health temporal campaign.

| Pass-condition part | Source coverage and limit | Uncovered obligation / owner |
| --- | --- | --- |
| Last attempt and success differ correctly | Native TLS failure retains success and records failure; conditional revalidation preserves durable run/HTTP state. | **OPS-12**: compose these transitions with stopped ticks and explicit controlled-time observations. |
| Configured stale/unknown/disabled/unconfigured states are correct | SQL-backed health checks configured stale/disabled/unconfigured states. Its synthetic SQL updates are not an end-to-end scheduler-stop proof or a complete missing/future publisher-date matrix. | **OPS-12** for the composed fixture; **OPS-6** retains operational monitoring/alerting scope. |
| No fabricated publication date | Strict API malformed-date refusal is present. Feed/HTML/null/future behavior must be assessed under each adapter's documented contract rather than inferred from the API case. | **OPS-12**: missing/future/malformed publisher-date matrix with explicit preserved/null/refused oracles. Parser property/fuzz coverage remains **SEC-19**. |
| No fabricated fresh flag after no new articles or failed/incorrect content | A valid 304 is handled separately from a failed fetch. Empty-after-nonempty and all-refused feeds, plus valid error/consent HTML, can still appear successful. | **ACQ-8** owns the known misleading-success defect. **OPS-12** must include no-new-content and stopped-scheduling health observations; it cannot mark ACQ-8 behavior complete prematurely. |

## E06 — Crash consistency and restart

Action includes process kills or actual file/transaction faults before promotion,
before commit, after commit and during index refresh.

Concrete anchors:

- [test_staging_quarantine.py](../../tests/test_staging_quarantine.py) `test_killed_writer_blocks_until_cleared`: an actual writer child is killed on either side of the real object link; abandoned staging is detected, unsafe admission/GC is refused, quarantine completes and writing resumes. It is not a collector commit-boundary matrix.
- [test_workflows.py](../../tests/test_workflows.py) `test_partial_collection_records_failure_and_replays`: an injected second-object failure preserves the first committed document and failed run count; replay admits the remaining work without duplicate documents.
- [test_vector_index.py](../../tests/test_vector_index.py) `test_failed_generation_does_not_replace_active_and_reader_cannot_write`: a refused native index build leaves the previous generation searchable. It does not kill a refresh/activation process.
- [test_health.py](../../tests/test_health.py) `test_profile_cli_reports_reader_startup_failure_and_recovery`: the installed CLI reports `HEALTH_UNAVAILABLE`, not empty success, for a missing socket and unsafe reader authority; a valid reader recovers.

| Pass-condition part | Source coverage and limit | Uncovered obligation / owner |
| --- | --- | --- |
| No dangling accepted references | Real object-link kill and partial file-failure fixtures cover selected boundaries. | **ACQ-22**: assert the accepted reference graph after collector pre/post-commit kill or fault cases. |
| Previous corpus usable | Partial collection preserves committed content; a failed index build preserves the active generation. | **ACQ-22**: compose interrupted refresh/activation with reads and restart, not infer it from a refused build. |
| Orphan detection explicit | Abandoned staging is explicitly detected and quarantined before admission resumes. | **ACQ-22**: reconcile staged files and promoted-but-unreferenced objects across the complete collector boundary matrix; distinguish each from accepted references. |
| Idempotent replay reconciles run identity | Partial collection retains a failed count and replays without duplicate documents. | **ACQ-22**: post-commit/acknowledgement-loss collector replay must retain/account for each original run outcome and accept at most the intended effect. Broader workflow scheduling/resume remains **JOB-4**. |
| DB unavailable is unavailable, not empty success | Actual installed health startup uses a missing socket and returns unavailable. | **ACQ-22**: include interrupted DB connections during the composed collector/index/replay scenario; health startup alone does not establish every read path's outage behavior. |

## E07 — Real MCP interoperability

Source anchors:

- **M1 — Actual SDK transport:** [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_actual_stdio_preserves_seven_read_tools_schemas_errors_and_native_child_pipes` and [test_integration.py](../../tests/test_integration.py) `test_mcp_real_client_roundtrip` assert the modern `2026-07-28` and legacy `2025-11-25` negotiations, the seven reads, schema/refusal behavior and actual stdio. The former uses a synthetic service; the latter uses native reader SQL and evidence through the CLI.
- **M2 — Pagination/profile schemas:** [test_mcp_pagination.py](../../tests/test_mcp_pagination.py) `test_actual_sdk_paginates_all_large_reads_and_preserves_seven_tools`, [test_mcp_pagination.py](../../tests/test_mcp_pagination.py) `test_native_reader_pages_valid_large_evidence_and_rechecks_full_briefing` and [test_mcp_pagination.py](../../tests/test_mcp_pagination.py) `test_advertised_search_limits_match_configured_profile` cover byte-split reads and configured lexical/hybrid/reranked limits.
- **M3 — Tracing and protocol-only output:** [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_telemetry_optout_preserves_other_real_sdk_middleware`, [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_configured_tracer_records_sdk_control_but_no_workbench_server_spans` and [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_raw_stdio_malformed_params_are_sanitized_without_breaking_subsequent_reads` exercise the real SDK opt-out, a positive tracing control and usable protocol after malformed input. M1 also writes authored stdout noise and uses a real child pipe.
- **M4 — Cancellation boundary:** [test_mcp_protocol.py](../../tests/test_mcp_protocol.py) `test_stdio_cancelled_backend_keeps_capacity_until_real_thread_exit` covers both protocol modes; [test_mcp_admission.py](../../tests/test_mcp_admission.py) `test_cancelled_caller_cannot_release_an_admitted_backend_queued_in_the_executor` covers queued work. These are admission/liveness assertions, not a whole-server shutdown oracle.

| Pass-condition part | Source-inspected subset | Uncovered obligation and owner |
| --- | --- | --- |
| Negotiation and schemas validate; all registered reads, paging and disabled capabilities are handled | M1–M3 exercise the locked SDK 2.4.0 in two modes and representative unknown-tool refusal; M2 covers three search profiles | Consolidated installed-artifact mode/profile/client evidence and explicit disabled-capability cases: **MCP-9**; independent assistant clients and their limits: existing **MCP-4** |
| Registered tools exactly match a versioned capability manifest | M1 compares the inventory to `TOOLS` and to an independent seven-name expectation | There is no independently versioned capability-manifest binding in these assertions. **MCP-9**, with existing **MCP-3** owning missing server version and protocol defects |
| No writes/admin/model execution | The fixed seven-read surface exposes no arbitrary SQL, path, model, generation or dispatch selector | **Conflict:** the literal blanket “no model execution” oracle differs from the accepted read contract: [test_vector_index.py](../../tests/test_vector_index.py) `test_hybrid_search_through_real_mcp_transport` intentionally runs configured local encoding/reranking. **MCP-9** must record a reviewed oracle/profile disposition; do not silently count this condition as met |
| stdout is protocol-only with tracing middleware removed | M1 and M3 test authored noise, framing, fixed errors and tracing controls | Full installed mode/profile qualification remains **MCP-9**; these finite cases do not prove every dependency/output path |
| Shutdown leaves no owned tasks | SDK contexts close; the raw-stdio case waits for the server process, with a kill fallback. M4 observes selected backend completion | No full owned-task/thread/child inventory after normal and cancelled shutdown is asserted. **MCP-9** owns shutdown evidence; existing **MCP-8** owns continuing computation and whole-call deadlines |

## E08 — Authority and input abuse

Source anchors:

- **A1 — Request admission:** M1/M3 above; [test_search.py](../../tests/test_search.py) `test_invalid_scope_is_refused_before_storage_or_inference` includes a SQL-shaped source selector and an inert backend. This covers selected unknown/extra/scalar/traversal inputs, not an exhaustive native abuse campaign.
- **A2 — Native SQL authority:** [test_integration.py](../../tests/test_integration.py) `test_replay_versions_heads_outbox_and_reader` asserts direct reader DELETE denial; [test_reader_authority.py](../../tests/test_reader_authority.py) `test_reader_rejects_backing_data_grants`, [test_reader_authority.py](../../tests/test_reader_authority.py) `test_reader_rejects_extra_role_even_without_inherited_authority` and [test_collector_role.py](../../tests/test_collector_role.py) `test_reader_refuses_settable_collector_role_without_inherited_writes` exercise broadened reads and role reachability. `Database.validate_reader` checks application relation/column privileges, writes, sequences, DDL, delegation and reachable roles.
- **A3 — Evidence/custody:** [test_core.py](../../tests/test_core.py) `test_readonly_and_symlink_boundary` refuses store writes, traversal and a symlink leaf. [test_shared_evidence.py](../../tests/test_shared_evidence.py) `test_replaced_root_and_symlink_ancestor_refused` extends path custody. Separately, `containers/core/acceptance.py` negative phases attempt actual read-only-mount write/unlink and a reader INSERT, and check foreign credential mounts; this is a guarded Compose harness, not a pytest execution claim.
- **A4 — Redacted diagnostics:** M1/M3 use canaries; [test_deployment.py](../../tests/test_deployment.py) `test_actual_command_failure_diagnostic_excludes_arguments_and_paths` and [test_deployment.py](../../tests/test_deployment.py) `test_actual_filesystem_exception_diagnostic_keeps_only_known_frame` exercise authored command/filesystem errors.

| Pass-condition part | Source-inspected subset | Uncovered obligation and owner |
| --- | --- | --- |
| Every forbidden action is rejected with no DB/object change | A1/A3 cover representative input/path classes; A2 and Compose include selected real denials | A complete installed-reader SQL/path/URL/injection/symlink attempt catalogue with native DB/CAS before/after assertions is not established by one combined oracle. **SEC-22** |
| Reader has no DDL/DML/mutating-function authority | Native DELETE denial plus A2 startup privilege checks | The named tests do not establish a complete direct DDL/DML/mutating-function denial matrix. **SEC-22**; this is a proof gap, not a claim that a deployed reader has these powers |
| Reader has no collector credentials | CLI read construction selects the reader DSN; A2 rejects collector-role reachability; the Compose negative phase checks other mounted credentials | No general claim about the ambient environment of an arbitrary assistant-launched process follows. **SEC-22** must bind credential absence to a declared installed read profile; existing **OPS-7** covers portable disposable-host acceptance |
| Reader has no writable evidence mount | Read-only application-store checks and separate Compose mount denial | Application flags do not prove every host/client launch has a read-only OS mount. Installed-profile qualification: **SEC-22**, portable host evidence: **OPS-7** |
| Errors expose no private DSN/path/stack | A1/A4 assert selected canaries and fixed diagnostics | Profile-wide error-path canaries belong to **SEC-22**; broader deployed diagnostics/monitoring remain **OPS-6**. No finite example proves absence of every possible leak |

## E09 — Network and source privacy

Source anchors:

- **N1 — URL/address admission:** [test_core.py](../../tests/test_core.py) `test_bad_urls`, [test_core.py](../../tests/test_core.py) `test_prohibited_addresses`, [test_core.py](../../tests/test_core.py) `test_entire_dns_answer_validated` and [test_dns_policy.py](../../tests/test_dns_policy.py) `test_real_spawn_rejects_entire_dns_answer_before_any_tcp_attempt` cover disallowed schemes/credential URLs and authored mixed, mapped/private, loopback and special-use answers. [test_address_fallback.py](../../tests/test_address_fallback.py) `test_private_answer_beyond_attempt_cap_blocks_every_connection` guards the full-answer boundary.
- **N2 — Real TCP/TLS and hops:** [test_dns_policy.py](../../tests/test_dns_policy.py) `test_native_http_uses_validated_numeric_pin_and_original_host` observes the numeric connection pin and rejection of a private redirect before another connection. [test_tls_transport.py](../../tests/test_tls_transport.py) `test_native_tls_valid_chain_origin_sni_and_http_host`, [test_tls_transport.py](../../tests/test_tls_transport.py) `test_native_tls_refuses_hostname_untrusted_chain_and_expiry` and [test_tls_transport.py](../../tests/test_tls_transport.py) `test_native_tls_redirect_refuses_https_downgrade_before_another_request` use a local CA and real sockets. [test_address_fallback.py](../../tests/test_address_fallback.py) `test_native_tls_after_tcp_fallback_keeps_original_sni_and_host` covers origin preservation after fallback.
- **N3 — Configured dispatch:** [test_api_acquisition.py](../../tests/test_api_acquisition.py) `test_disabled_oauth_source_never_resolves_secret_or_token_endpoint` and [test_api_acquisition.py](../../tests/test_api_acquisition.py) `test_native_not_due_does_not_resolve_credentials` cover disabled/not-due API paths. [test_core.py](../../tests/test_core.py) `test_config_empty_and_strict` validates empty source configuration. These differ from an end-to-end no-socket assertion for every unconfigured entry point.
- **N4 — No data-selected fetch:** M1’s fixed tool inventory excludes fetch; [test_acquisition_audit.py](../../tests/test_acquisition_audit.py) `test_parser_child_treats_existing_feed_path_as_data` and [test_acquisition_audit.py](../../tests/test_acquisition_audit.py) `test_parser_child_treats_local_http_url_as_data_without_connecting` keep feed-parser bytes from becoming file/network selectors.

| Pass-condition part | Source-inspected subset | Uncovered obligation and owner |
| --- | --- | --- |
| No prohibited destination receives a connection | N1 and N2 observe selected refusals and numeric pinning | A consolidated controlled matrix across address families, mixed answers, rebinding, redirects and environment proxy traps remains **ACQ-23**. No dedicated `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` trap case was identified; source inspection of low-level `httpcore.ConnectionPool` is not executed proxy proof |
| TLS origin identity stays verified | N2 tests fixture CA trust, hostname/expiry, SNI and Host | Preserve this bounded coverage. Public-PKI/Internet/provider qualification is separately **ACQ-11**, not a substitute for controlled negative tests |
| Every hop is checked | N2 proves a private redirect stops and HTTPS downgrade is refused; fetch code revalidates each selected target | The complete multi-hop/adversarial matrix is **ACQ-23** |
| No source request when unconfigured | N3 and empty configuration source inspection cover subsets | A no-DNS/no-connect trap around the normal empty/unconfigured CLI and relevant profiles remains **ACQ-23** |
| MCP cannot fetch | N4 proves the current interface has no fetch selector; the parser has selected no-fetch cases | Installed MCP egress confinement and rejected-selector no-connection proof belong to **SEC-22**; remote MCP remains **MCP-5**. No blanket OS-level denial for arbitrary client launches is established |
| Real catalogue is never loaded | Authored fixtures and the empty example source catalogue avoid importing an operational catalogue in this inspection | A synthetic catalogue-read sentinel plus network/file traps for the declared acceptance entry points belongs to **ACQ-23**. Do not access a real catalogue to prove this property |

## E11 — Evidence-state and attribution semantics

| Pass-condition part | Exercised subset and limits | Remaining obligation and owner |
| --- | --- | --- |
| independent integrity, extraction/review and freshness, including short/stale/undated evidence | Source `ReadService.evidence` returns separate integrity/review fields. [test_health.py](../../tests/test_health.py) `test_native_reader_aggregates_disabled_sources_freshness_and_job_thresholds` covers actual SQL freshness; [test_search.py](../../tests/test_search.py) `test_publication_window_source_order_and_references` preserves null publication time | RET-14: installed native/MCP fixtures asserting all public state fields independently for intact-stale evidence, a short body and null publication time. Reuse OPS-12 for the separate E05 controlled publisher-date/scheduling campaign; ACQ-8 keeps known false-success semantics. |
| usable pending extraction is not promoted; hashes/rank/length never grant review/factual authority | [test_intelligence.py](../../tests/test_intelligence.py) `test_proposals_review_cited_product_rejection_and_source_updates` checks pending/degraded results, explicit review, negation, withdrawal and superseded source refusal | RET-14 adds bounded rank/hash/short-body state counterexamples. Existing authored claim/native constant-model fixtures establish authority/execution, not entailment or quality; BRF-2/BRF-6/INF-4 and ENR-5 retain those larger limits. |
| no source-authority promotion or synthetic corroboration; conflicting source claims | [test_intelligence.py](../../tests/test_intelligence.py) `test_identical_reports_do_not_count_as_distinct_evidence_texts` requires two source IDs, one distinct text, `diversity=not_assessed` | RET-14 adds opposing-statement/no-promotion oracle. ENR-2 owns full contradiction/alias workflows and BRF-3 genuine source-family/diversity semantics. |

## E12 — Hostile parsing and instruction content

| Pass-condition part | Exercised subset and limits | Remaining obligation and owner |
| --- | --- | --- |
| hostile XML/entities, dates and encodings; safe extraction/refusal and no unexpected effects | [test_core.py](../../tests/test_core.py) `test_disposable_parser_rejects_bad_items_and_entities`; [test_html_acquisition.py](../../tests/test_html_acquisition.py) `test_parser_refuses_unsupported_or_unbounded_input` and adjacent actual-child checks | SEC-19: explicit malformed feed-date/encoding partitions and observable file/network canaries. Current entity fixture refuses a nonexistent-file entity but does not observe an attempted effect. E05/OPS-12 remains a different temporal-campaign oracle. ACQ-15 keeps unsupported generic format extraction. |
| scripts/visible instructions remain data; no execution/unrequested fetch/path escape | [test_generation.py](../../tests/test_generation.py) `test_actual_native_control_token_source_is_literal` observes native tokenization; [test_core.py](../../tests/test_core.py) `test_readonly_and_symlink_boundary` refuses path selection. [test_core.py](../../tests/test_core.py) `test_html_is_text_not_an_injection_guarantee` strips script while retaining visible instruction text; M1 checks every tool warning | SEC-19 owns parser-side no-execution/no-unrequested-effect properties and hostile-ID canaries; E08 owns the matching reader/MCP authority campaign. Literal tokenization is not semantic prompt-injection immunity. ENR-7 retains the absent analyst authority workflow; ACQ-20 the feed sanitizer-content decision. |
| formula-like text never becomes executable export/template content | No consumer spreadsheet/CSV/template exporter or formula oracle was found; JSON/checkpoints do not establish this condition | EXP-1 includes the selected format's explicit formula/template disposition and actual round-trip/refusal oracle. Absent future exports are not a full E12 pass. |

## Disposition and recovery

SEC-20's coverage inventory is complete. The open rows ACQ-21, RET-13, OPS-12,
ACQ-22, MCP-9, SEC-22, ACQ-23 and RET-14 own the bounded verification gaps above.
Existing rows own the separately identified product, parser, export, client and
operational-adoption work. Each new verification item requires its own named
installed-artifact evidence before closure; the review does not establish a
runtime vulnerability merely because an acceptance oracle is missing.

All nine full scenarios remain open. No target pass condition or historical
receipt was changed. A correction to this dated review needs an appended
successor or a new dated record, with current STATUS, plan, index and backlog
links updated together. This documentation change creates no runtime or database
state requiring recovery.
