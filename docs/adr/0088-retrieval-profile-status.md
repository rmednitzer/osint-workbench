# ADR-0088: Read the recorded retrieval profile without migration-history authority

Status: ACCEPTED for retrieval profile 6. Date: 2026-12-29.

## Context and alternatives

The profile-4 exclusions view also exists under profile 5, whose change narrows
writer UPDATE rights. Its presence cannot establish the installed version.
Before installation, hybrid search queried an absent relation and reported the
same generic backend error as optional schema/extension permission denial.

| Alternative | Decision |
| --- | --- |
| Keep the current errors and structure probe | Rejected: obsolete authority can appear ready |
| Fix only the two setup codes | Insufficient: installed profile 4 and 5 remain indistinguishable |
| Infer a version from a view, grant, name or comment | Rejected: structure is not the recorded installed migration version |
| Grant the reader the migration table | Rejected: rows and digests exceed the read need |
| Owner-held one-row version view and exact column grant | Selected; scoped native permission and real-old-wheel compatibility controls passed |

The owner approved this narrow permission change and its isolated refusal
fixtures. This is not operational deployment authority. No writer, PUBLIC,
history, DML, delegation or new executable-function grant is introduced.

## Decision

1. Add retrieval migration 6. Published retrieval SQL and migrations 2–5 remain
   byte-identical. Core stays 17 and the checkpoint record format stays 3.
2. The existing migration-history owner creates
   `ow.retrieval_profile_status(version integer)`. The aggregate exposes the
   recorded maximum only for a contiguous positive migration sequence; malformed
   history yields NULL. It returns one row, not history rows or hashes. The reader
   is not independently verifying every migration digest; migration and recovery
   retain their packaged-byte checks and trust the authenticated owner ledger.
3. Only `ow_reader` gets `SELECT(version)`. The existing owner evaluates the
   aggregate over the private history. There is no definer function. Refuse an
   unexpected default ACL before REVOKE/GRANT, then enforce exact owner and
   reader-column-only ACLs. Do not repair owners, roles or defaults automatically.
4. The reader allowlist adds only this view/column. A missing projection on an
   installed old profile means `migration_required`, not a guessed version.
   Current recorded version 6 is necessary, but ordinary generation, manifest and
   corpus checks still determine readiness. Future/invalid versions fail fixed.
5. Before installation or without an active generation, hybrid search returns
   `RETRIEVAL_UNCONFIGURED`. First optional provisioning permission denial returns
   `RETRIEVAL_PROVISIONING_DENIED`; the first script includes both schema and
   extension creation, so the code does not claim which privilege was missing.
   Projection denial returns `RETRIEVAL_STATUS_UNAVAILABLE`. Other backend errors
   are not relabelled as missing configuration.
6. Preserve writer build/activate without adding a status grant. Reader-bound
   `ReadService` owns status/search, including health and the seven MCP reads.
   Low-level status/search with writer-only credentials is unsupported.
7. Keep lifecycle/migration/capture lock order and transactionally publish both
   the view/grant and the migration row. Pending migration refuses during capture.
8. Recovery and CLI version reporting share the packaged retrieval list. Keep
   the migrator's literal path declaration readable by the unchanged repository
   checker; a contract test binds its exact order to that packaged list. This
   retains two declarations, as before, without changing CI/checker authority.
   A view is not checkpoint data and is never loaded from a bundle. Preserve
   exact table/column layouts and database identity.
9. Qualify only exact core17/profile5 format-2/3 histories and existing
   core16/profile5 format-3 histories for the profile-6 metadata transition.
   Existing published format-2 pairs remain bounded by their full digests.
   Core16/profile6 never shipped and is not inferred. No arbitrary history prefix
   or missing-profile rule is introduced. Restore reports `adopted_retrieval_v5`
   when a qualified profile-5 source is upgraded to 6.

## Consequences, upgrade and rollback

Old readers reject the extra readable view with `UNSAFE_READER_IDENTITY`, even
when configured only for lexical reads. An already-running reader need not
immediately repeat startup validation; mixed old/new readers are unsupported.
Old migrators and recovery tools refuse the new history. Unchanged data tables
do not establish old-binary compatibility.

Keep a verified pre-upgrade checkpoint and its matching binary. A separately
authorized operational upgrade quiesces old readers/writers, installs the new
binary, applies profile 6 with the existing owner credential and restarts the
new readers. See the retrieval and recovery runbooks. A failed optional migration
does not undo a core migration already committed by the preceding command stage.

Code rollback alone is unsafe. Do not delete migration rows, edit published SQL
or automatically revoke permissions. Prefer a reviewed forward fix. Restoring
the older database/evidence pair requires reconciling later operations; a
separately approved compensating revoke does not restore old recovery-tool
compatibility. No new dependency, service, network call, CI configuration or
model adoption follows from this decision.

## Verification

Source controls and disposable native tests must cover recorded-version
admission, fixed setup errors, exact reader/owner ACLs, PUBLIC and reader-table
default-ACL refusals with rollback, wrong-owner/provisioning denial, published old
profiles, lifecycle/capture ordering and exact restore histories. Execute a
matching old application wheel for old-reader and recovery-tool behavior.
Source fakes are not native authority or restore evidence. STATUS records only
the checks actually completed; full target acceptance and deployment stay
separate.
