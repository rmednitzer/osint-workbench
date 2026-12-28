"""Explicit retired-record SQL deletion; no CAS, backup or media-erasure claim."""

import json
from pathlib import Path
from typing import Literal

from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, ConfigDict, Field, field_validator

from . import lifecycle, recovery
from .contracts import Digest, Identifier, StrictModel
from .errors import WorkbenchError
from .text import digest

# Ceilings of one deletion closure. The lifecycle policy has its own ceilings.
MAX_ROWS = 10_000
MAX_METADATA = 16 * 1024 * 1024
MAX_PLAN = 4 * 1024 * 1024
# A receipt contains fixed identifiers and deletion counts, never the plan rows.
MAX_RECEIPT_BYTES = 4096
KEYS = {
    "sources": ("source_id",),
    "collection_state": ("source_id",),
    "lifecycle_control": ("singleton",),
    "lifecycle_items": ("source_id", "external_key"),
    "lifecycle_holds": ("hold_id",),
    "lifecycle_tombstones": ("source_id", "external_key"),
    "lifecycle_events": ("operation_id",),
    "snapshots": ("snapshot_id",),
    "documents": ("document_id",),
    "document_heads": ("source_id", "external_key"),
    "domain_observations": ("operation_id",),
    "domain_acceptances": ("operation_id",),
    "jobs": ("job_id",),
    "job_events": ("event_id",),
    "job_acknowledgements": ("job_id", "event_id"),
    "chunks": ("chunk_id",),
    "collection_runs": ("run_id",),
    "enrichments": ("enrichment_id",),
    "assertions": ("assertion_id",),
    "assertion_reviews": ("review_id",),
    "briefings": ("briefing_id",),
    "remote_operations": ("attempt_id",),
    "embedding_spaces": ("space_id",),
    "retrieval_generations": ("generation_id",),
    "retrieval_members": ("generation_id", "document_id"),
    "retrieval_exclusions": ("generation_id", "document_id"),
    "retrieval_vectors": ("generation_id", "document_id", "ordinal"),
    "retrieval_active": ("singleton",),
}
DELETE_ORDER = (
    "briefings",
    "assertion_reviews",
    "assertions",
    "enrichments",
    "job_acknowledgements",
    "job_events",
    "jobs",
    "chunks",
    "retrieval_active",
    "retrieval_vectors",
    "retrieval_exclusions",
    "retrieval_members",
    "domain_acceptances",
    "domain_observations",
    "document_heads",
    "documents",
    "snapshots",
)


# Exact column names for the admitted published profile, including generated FTS.
# Future data-bearing columns require an explicit closure review, not inferred support.
COLUMNS = {
    "migrations": "version sha256 applied_at",
    "sources": "source_id enabled freshness_seconds last_attempt last_success last_error",
    "snapshots": "snapshot_id source_id raw_sha256 text_sha256 extractor acquired_at",
    "documents": "document_id source_id external_key snapshot_id title body "
    "published_at search_vector",
    "document_heads": "source_id external_key document_id",
    "domain_observations": "operation_id source_id external_key generation previous_operation "
    "previous_accepted document_id state_sha256 canary_sha256 outcome removed_count "
    "receipt_sha256 observed_at",
    "domain_acceptances": "operation_id receipt_sha256 confirm_removals database_principal "
    "accepted_at",
    "jobs": "job_id kind dedup_key payload status attempt fence lease_until result available_at "
    "max_attempts last_error created_at updated_at claimed_by",
    "job_events": "event_id job_id attempt fence event code recorded_at",
    "job_acknowledgements": "job_id event_id actor rationale database_principal acknowledged_at",
    "chunks": "chunk_id document_id chunker ordinal start_offset end_offset text_sha256 body",
    "collection_runs": "run_id source_id status accepted_documents raw_sha256 error_code "
    "started_at finished_at suppressed_documents http_status refused_documents",
    "collection_state": "source_id resource_sha256 next_attempt failures etag "
    "last_modified raw_sha256 api_cursor api_profile_sha256 api_page api_seen_cursors",
    "enrichments": "enrichment_id document_id job_id generator_id prompt_version prompt_sha256 "
    "response_sha256 status created_at",
    "assertions": "assertion_id enrichment_id document_id subject predicate object "
    "statement polarity "
    "start_offset end_offset quote",
    "assertion_reviews": "review_id assertion_id decision actor rationale reviewed_at "
    "authority database_principal",
    "briefings": "briefing_id content created_at",
    "remote_operations": "attempt_id operation_id route_id policy_sha256 task data_class "
    "decision reason packet_sha256 currency reserved status input_tokens output_tokens usage "
    "estimated_cost response_sha256 error_code created_at updated_at settlement_basis "
    "settled_cost settlement_evidence_sha256 settled_by settlement_rationale settled_at "
    "database_principal",
    "lifecycle_control": "singleton dataset_id revision",
    "lifecycle_items": "source_id external_key retention_class retain_until",
    "lifecycle_holds": "hold_id source_id external_key placed_at released_at",
    "lifecycle_tombstones": "source_id external_key retired_at",
    "lifecycle_events": "operation_id request_sha256 revision source_id external_key action actor "
    "rationale result recorded_at",
    "retrieval_migrations": "version sha256",
    "embedding_spaces": "space_id manifest dimensions",
    "retrieval_generations": "generation_id space_id dimensions corpus_sha256 status "
    "error_code created_at",
    "retrieval_members": "generation_id document_id",
    "retrieval_exclusions": "generation_id document_id reason",
    "retrieval_vectors": "generation_id space_id dimensions document_id ordinal start_offset "
    "end_offset text_sha256 embedding",
    "retrieval_active": "singleton generation_id",
}


class Request(StrictModel):
    document_id: Digest
    operation_id: Identifier
    actor: str = Field(min_length=1, max_length=96)
    rationale: str = Field(min_length=1, max_length=2000)

    @field_validator("actor", "rationale")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("nonblank actor and rationale required")
        return value


class Row(StrictModel):
    key: dict[str, str | int | bool]
    sha256: Digest


class Plan(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    format: Literal[2] = 2
    kind: Literal["retired_record_purge_plan"] = "retired_record_purge_plan"
    request: Request
    created_at: AwareDatetime
    dataset_id: str
    policy_revision: int = Field(ge=0, le=lifecycle.MAX_REVISION)
    migrations: dict[str, Digest]
    source_id: Identifier
    external_key: Digest
    rows: dict[str, tuple[Row, ...]]
    invalidated_generations: tuple[str, ...]
    shared_snapshots: tuple[Digest, ...]
    retained_collection_references: int = Field(ge=0)

    @field_validator("format", mode="before")
    @classmethod
    def integer_format(cls, value):
        if type(value) is not int:
            raise ValueError("integer format required")
        return value

    def request_sha(self, plan_sha):
        return lifecycle.purge_request_sha(
            self.request.operation_id,
            self.source_id,
            self.external_key,
            self.request.actor,
            self.request.rationale,
            plan_sha,
        )


class LegacyPlan(Plan):
    """A whole-dataset plan of an earlier release: readable for replay, never applied."""

    format: Literal[1] = 1
    inventory_sha256: Digest


def _authorize(conn, history):
    """Require exact effective purge authority, including SET ROLE reachability."""
    identity = conn.execute("""SELECT
      session_user<>current_user AS changed_identity,
      NOT pg_has_role(current_user,'ow_purger','USAGE') AS missing_role,
      NOT coalesce(has_schema_privilege(current_user,to_regnamespace('ow')::oid,'USAGE'),false)
        AS missing_schema,
      EXISTS(SELECT 1 FROM pg_roles r
        WHERE pg_has_role(current_user,r.oid,'MEMBER') AND
          (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls
           OR r.rolname NOT IN (current_user,'ow_purger'))) AS unsafe_roles,
      EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ow_purger' AND rolcanlogin) AS login_group,
      EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.admin_option AND
        pg_has_role(current_user,m.member,'MEMBER')) AS role_delegation,
      EXISTS(SELECT 1 FROM pg_database WHERE datname=current_database() AND
        (pg_has_role(current_user,datdba,'MEMBER') OR
         has_database_privilege(current_user,oid,'CREATE'))) AS database_authority,
      EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname IN ('ow','ow_vector','public') AND
        (pg_has_role(current_user,n.nspowner,'MEMBER') OR
         has_schema_privilege(current_user,n.oid,'CREATE'))) AS schema_authority,
      EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname IN ('ow','ow_vector') AND
        has_schema_privilege(current_user,n.oid,'USAGE WITH GRANT OPTION')) AS schema_delegation,
      EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN ('ow','ow_vector') AND
        pg_has_role(current_user,c.relowner,'MEMBER')) AS owned_relations,
      EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname IN ('ow','ow_vector') AND
        pg_has_role(current_user,p.proowner,'MEMBER')) AS owned_functions,
      EXISTS(SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
        WHERE n.nspname IN ('ow','ow_vector') AND
        pg_has_role(current_user,t.typowner,'MEMBER')) AS owned_types,
      EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname IN ('ow','ow_vector') AND p.prosecdef
        AND has_schema_privilege(current_user,n.oid,'USAGE')
        AND has_function_privilege(current_user,p.oid,'EXECUTE')) AS definer_functions,
      EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN ('ow','ow_vector') AND c.relkind='S'
        AND has_sequence_privilege(current_user,c.oid,'USAGE,SELECT,UPDATE')) AS sequences,
      EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN ('ow','ow_vector') AND c.relkind IN ('r','p','v','m','f')
        AND has_table_privilege(current_user,c.oid,'TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'))
        AS table_authority,
      EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN ('ow','ow_vector') AND c.relkind IN ('r','p','v','m','f')
        AND has_table_privilege(current_user,c.oid,'DELETE WITH GRANT OPTION'))
        AS delete_delegation""").fetchone()
    if not identity or any(identity.values()):
        raise WorkbenchError("PURGE_OPERATOR_REQUIRED")
    names = (*recovery.CORE, "migrations")
    if "retrieval/1" in history:
        names += (*recovery.RETRIEVAL, "retrieval_migrations")
    columns = conn.execute(
        """SELECT n.nspname,c.relname,a.attname
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
      WHERE n.nspname='ow' AND c.relname=ANY(%s::text[])
        AND c.relkind IN ('r','p')""",
        (list(names),),
    ).fetchall()
    expected_columns = {(name, column) for name in names for column in COLUMNS[name].split()}
    if {(r["relname"], r["attname"]) for r in columns} != expected_columns:
        raise WorkbenchError("PURGE_OPERATOR_REQUIRED")
    # Include generated columns: table SELECT grants also cover search_vector.
    allowed = {(r["nspname"], r["relname"], r["attname"], "SELECT") for r in columns}
    allowed |= {
        (r["nspname"], r["relname"], r["attname"], "INSERT")
        for r in columns
        if r["relname"] == "lifecycle_events"
    }
    allowed.add(("ow", "lifecycle_control", "revision", "UPDATE"))
    if "retrieval/1" in history:
        allowed |= {
            ("ow", "retrieval_generations", column, "UPDATE") for column in ("status", "error_code")
        }
    granted = conn.execute("""SELECT n.nspname,c.relname,a.attname,p.privilege,
        has_column_privilege(current_user,c.oid,a.attnum,
          p.privilege || ' WITH GRANT OPTION') AS delegation
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
      CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('REFERENCES')) p(privilege)
      WHERE n.nspname IN ('ow','ow_vector') AND c.relkind IN ('r','p','v','m','f')
      AND has_column_privilege(current_user,c.oid,a.attnum,p.privilege)""").fetchall()
    actual = {(r["nspname"], r["relname"], r["attname"], r["privilege"]) for r in granted}
    if actual != allowed or any(r["delegation"] for r in granted):
        raise WorkbenchError("PURGE_OPERATOR_REQUIRED")
    deletes = conn.execute("""SELECT n.nspname,c.relname
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname IN ('ow','ow_vector') AND c.relkind IN ('r','p','v','m','f')
      AND has_table_privilege(current_user,c.oid,'DELETE')""").fetchall()
    actual_deletes = {(r["nspname"], r["relname"]) for r in deletes}
    allowed_deletes = {("ow", name) for name in DELETE_ORDER if name in names}
    # Purge keeps run history. The grant serves `collection_history.apply`.
    allowed_deletes.add(("ow", "collection_runs"))
    if actual_deletes != allowed_deletes:
        raise WorkbenchError("PURGE_OPERATOR_REQUIRED")


def _admit(conn):
    """Check authority, schema and dependencies. Return the migration history."""
    # Admit authority from catalog feedback before selecting protected history rows.
    # A denied principal must not fail first with a raw PostgreSQL privilege error.
    if not conn.execute(
        "SELECT coalesce(pg_has_role(current_user,to_regrole('ow_purger')::oid,"
        "'USAGE'),false) AS ok"
    ).fetchone()["ok"]:
        raise WorkbenchError("PURGE_OPERATOR_REQUIRED")
    configured = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='ow' AND c.relname='retrieval_migrations') AS present"
    ).fetchone()["present"]
    _authorize(conn, {"retrieval/1": "configured"} if configured else {})
    history = recovery._history(conn)
    recovery._full_visibility(conn)
    # Unknown deletion side effects cannot be inferred from the reference schema.
    # Reviewed exceptions cannot run on this purge's DELETE operations: the
    # ledger transition is BEFORE UPDATE (19), review authentication is BEFORE
    # INSERT (7). The capacity guards are AFTER INSERT per statement (4)
    # and AFTER UPDATE per row (17). Their installation was checked in
    # _history. Unexpected names or widened events remain refused.
    if conn.execute("""SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='ow'
        AND NOT t.tgisinternal AND NOT ((c.relname='remote_operations'
          AND t.tgname='remote_operation_transition' AND t.tgtype=19)
          OR (c.relname='remote_operations' AND t.tgname='guard_remote_owner' AND t.tgtype=23)
          OR (c.relname='jobs' AND t.tgname='guard_worker_job' AND t.tgtype=23)
          OR (c.relname='jobs' AND t.tgname='record_chunk_event' AND t.tgtype=7)
          OR (c.relname='job_events' AND t.tgname='guard_worker_event' AND t.tgtype=7)
          OR (c.relname='domain_observations' AND t.tgname='guard_domain_observation'
            AND t.tgtype=7)
          OR (c.relname='domain_acceptances' AND t.tgname='guard_domain_acceptance'
            AND t.tgtype=7)
          OR (c.relname IN ('lifecycle_items','lifecycle_holds','lifecycle_tombstones',
                            'lifecycle_events','lifecycle_control')
              AND t.tgfoid='ow.guard_lifecycle_capacity()'::regprocedure
              AND ((t.tgname='reserve_policy_rows' AND t.tgtype=4
                    AND c.relname<>'lifecycle_control')
                   OR (t.tgname='resize_policy_row' AND t.tgtype=17)))
          OR (c.relname='assertion_reviews' AND t.tgname='authenticate_review'
            AND t.tgtype=7)) UNION ALL
        SELECT 1 FROM pg_rewrite w JOIN pg_class c ON c.oid=w.ev_class
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='ow' AND w.rulename<>'_RETURN' UNION ALL
        SELECT 1 FROM pg_constraint c JOIN pg_class r ON r.oid=c.confrelid
        JOIN pg_namespace n ON n.oid=r.relnamespace WHERE c.contype='f'
        AND n.nspname='ow' AND (c.connamespace<>n.oid OR c.confdeltype<>'a') LIMIT 1""").fetchone():
        raise WorkbenchError("PURGE_UNSUPPORTED_DEPENDENCY")
    return history


class _Budget:
    def __init__(self, rows, size):
        self.rows, self.size = rows, size

    def take(self, value):
        self.rows -= 1
        self.size -= len(value.encode())
        if self.rows < 0 or self.size < 0:
            raise WorkbenchError("PURGE_LIMIT_EXCEEDED")


def _query(conn, table, where="true"):
    columns = sql.SQL(",").join(map(sql.Identifier, recovery._columns(conn, table)))
    query = sql.SQL("SELECT row_to_json(t)::text AS value FROM (SELECT {} FROM ow.{} WHERE {}) t")
    return query.format(columns, sql.Identifier(table), sql.SQL(where))


def _select(conn, table, budget, where="true", params=()):
    """Rows of one table that match, counted against the budget while they arrive."""
    values = []
    with conn.cursor(name="purge_" + table) as cursor:
        cursor.execute(_query(conn, table, where), params)
        for row in cursor:
            budget.take(row["value"])
            values.append(json.loads(row["value"]))
    return sorted(values, key=lambda r: recovery._json(_key(table, r)))


def _policy(conn):
    """Bound the policy by row count and PostgreSQL JSON text size."""
    control = _select(conn, "lifecycle_control", _Budget(2, MAX_METADATA))
    if len(control) != 1:
        raise WorkbenchError("PURGE_INVALID_POLICY")
    budget = _Budget(lifecycle.MAX_POLICY_ROWS, lifecycle.MAX_POLICY)
    tables = {name: _select(conn, name, budget) for name in lifecycle.POLICY_TABLES}
    lifecycle.validate_policy(
        {"format": 1, "kind": "lifecycle_policy", "control": control[0], "tables": tables}
    )
    # Content that an earlier purge removed must not have come back, for any item.
    if conn.execute(
        "SELECT 1 FROM ow.documents d JOIN ow.lifecycle_events e "
        "ON e.source_id=d.source_id AND e.external_key=d.external_key "
        "WHERE e.action='purge' LIMIT 1"
    ).fetchone():
        raise WorkbenchError("RECOVERY_PURGED_CONTENT_PRESENT")
    return {"lifecycle_control": control, **tables}


def _key(table, row):
    return {k: row[k] for k in KEYS[table]}


_BRIEFING = {
    "schema_version",
    "kind",
    "corpus_cutoff",
    "items",
    "selected_documents",
    "diversity",
    "degraded",
    "omission_reason",
}
_ITEM = {
    "assertion_id",
    "document_id",
    "snapshot_id",
    "source_id",
    "statement",
    "polarity",
    "quote",
    "start_offset",
    "end_offset",
    "review",
}


def _check_shape(briefing):
    content = briefing["content"]
    if (
        not isinstance(content, dict)
        or type(content.get("schema_version")) is not int
        or content.get("schema_version") != 1
        or set(content) != _BRIEFING
        or content.get("kind") != "reviewed_assertion_digest"
        or not isinstance(content.get("selected_documents"), list)
        or not isinstance(content.get("items"), list)
        or digest(json.dumps(content, sort_keys=True).encode()) != briefing["briefing_id"]
    ):
        raise WorkbenchError("PURGE_UNSUPPORTED_PRODUCT")
    selected = content["selected_documents"]
    if (
        not 1 <= len(selected) <= 50
        or len(content["items"]) > 100
        or type(content.get("degraded")) is not bool
        or content["degraded"] != (not bool(content["items"]))
        or content.get("diversity") != "not_assessed"
        or content.get("omission_reason")
        != (None if content["items"] else "no_reviewed_assertions")
        or not isinstance(content.get("corpus_cutoff"), str)
        or any(not isinstance(i, str) for i in selected)
        or len(set(selected)) != len(selected)
        or any(
            not isinstance(item, dict)
            or set(item) != _ITEM
            or not isinstance(item.get("document_id"), str)
            or not isinstance(item.get("assertion_id"), str)
            for item in content["items"]
        )
    ):
        raise WorkbenchError("PURGE_UNSUPPORTED_PRODUCT")


def _briefings(conn, documents, held, budget):
    """Every briefing of the database is read and checked; those of the target are kept.

    A briefing names documents only inside its content. No index finds them, and a
    briefing that cannot be understood might name the target.
    """
    chosen = []
    # Identifier order keeps the first refusal stable. An oversize row arrives as NULL.
    query = sql.SQL(
        "SELECT CASE WHEN octet_length(v.value)<=%s THEN v.value END AS value FROM ({}) v"
    ).format(_query(conn, "briefings", "true ORDER BY briefing_id"))
    with conn.cursor(name="purge_briefings") as cursor:
        cursor.execute(query, (MAX_METADATA,))
        while batch := cursor.fetchmany(20):
            if any(row["value"] is None for row in batch):
                raise WorkbenchError("PURGE_LIMIT_EXCEEDED")
            briefings = [(row["value"], json.loads(row["value"])) for row in batch]
            named, cited = set(), set()
            for _, briefing in briefings:
                _check_shape(briefing)
                named.update(briefing["content"]["selected_documents"])
                cited.update(i["assertion_id"] for i in briefing["content"]["items"])
            by_document = {
                r["document_id"]: r
                for r in conn.execute(
                    "SELECT document_id,source_id,external_key,snapshot_id FROM ow.documents "
                    "WHERE document_id=ANY(%s::text[])",
                    (list(named),),
                ).fetchall()
            }
            by_assertion = {
                r["assertion_id"]: r
                for r in conn.execute(
                    "SELECT assertion_id,document_id,statement,polarity,quote,start_offset,"
                    "end_offset FROM ow.assertions WHERE assertion_id=ANY(%s::text[])",
                    (list(cited),),
                ).fetchall()
            }
            for value, briefing in briefings:
                selected = briefing["content"]["selected_documents"]
                if any(i not in by_document for i in selected):
                    raise WorkbenchError("PURGE_UNSUPPORTED_PRODUCT")
                for item in briefing["content"]["items"]:
                    assertion = by_assertion.get(item["assertion_id"])
                    if (
                        not assertion
                        or assertion["document_id"] != item["document_id"]
                        or item["document_id"] not in selected
                        or item["review"] != "accepted"
                        or item["snapshot_id"] != by_document[item["document_id"]]["snapshot_id"]
                        or item["source_id"] != by_document[item["document_id"]]["source_id"]
                        or any(
                            item[k] != assertion[k]
                            for k in (
                                "statement",
                                "polarity",
                                "quote",
                                "start_offset",
                                "end_offset",
                            )
                        )
                    ):
                        raise WorkbenchError("PURGE_UNSUPPORTED_PRODUCT")
                if documents.intersection(selected):
                    if any(
                        (by_document[i]["source_id"], by_document[i]["external_key"]) in held
                        for i in selected
                    ):
                        raise WorkbenchError("PURGE_HELD_COLLATERAL")
                    budget.take(value)
                    chosen.append(briefing)
    return sorted(chosen, key=lambda r: recovery._json(_key("briefings", r)))


def _closure(conn, history, policy, request):
    """The rows that the deletion touches, found by queries over the whole database."""
    selected = conn.execute(
        "SELECT source_id,external_key FROM ow.documents WHERE document_id=%s",
        (request.document_id,),
    ).fetchone()
    if selected is None:
        raise WorkbenchError("DOCUMENT_NOT_FOUND")
    logical = selected["source_id"], selected["external_key"]

    def key(d):
        return d["source_id"], d["external_key"]

    if not any(key(t) == logical for t in policy["lifecycle_tombstones"]):
        raise WorkbenchError("PURGE_RETIREMENT_REQUIRED")
    held = {key(h) for h in policy["lifecycle_holds"] if h["released_at"] is None}
    if logical in held:
        raise WorkbenchError("DOCUMENT_HELD")
    retrieval = "retrieval/1" in history
    names = recovery.CORE + (recovery.RETRIEVAL if retrieval else ())
    chosen = {n: [] for n in DELETE_ORDER if n in names}
    budget = _Budget(MAX_ROWS, MAX_METADATA)

    def select(table, where, *params):
        return _select(conn, table, budget, where, params)

    chosen["documents"] = select("documents", "source_id=%s AND external_key=%s", *logical)
    ids = [d["document_id"] for d in chosen["documents"]]
    documents = set(ids)
    by_document_id = "document_id=ANY(%s::text[])"
    observed = select(
        "domain_observations",
        by_document_id + " OR (source_id=%s AND external_key=%s)",
        ids,
        *logical,
    )
    if any((row["document_id"] in documents) != (key(row) == logical) for row in observed):
        raise WorkbenchError("PURGE_UNSUPPORTED_DEPENDENCY")
    chosen["domain_observations"] = observed
    chosen["domain_acceptances"] = select(
        "domain_acceptances",
        "operation_id=ANY(%s::uuid[])",
        [o["operation_id"] for o in observed],
    )
    chosen["enrichments"] = select("enrichments", by_document_id, ids)
    enrichments = {e["enrichment_id"] for e in chosen["enrichments"]}
    chosen["assertions"] = select(
        "assertions",
        by_document_id + " OR enrichment_id=ANY(%s::text[])",
        ids,
        list(enrichments),
    )
    if any(
        a["document_id"] not in documents or a["enrichment_id"] not in enrichments
        for a in chosen["assertions"]
    ):
        raise WorkbenchError("PURGE_CROSS_ITEM_REFERENCE")
    chosen["assertion_reviews"] = select(
        "assertion_reviews",
        "assertion_id=ANY(%s::text[])",
        [a["assertion_id"] for a in chosen["assertions"]],
    )
    chosen["jobs"] = select(
        "jobs",
        "job_id=ANY(%s::uuid[]) OR payload->>'document_id'=ANY(%s::text[])",
        [e["job_id"] for e in chosen["enrichments"]],
        ids,
    )
    jobs = [j["job_id"] for j in chosen["jobs"]]
    if conn.execute(
        "SELECT 1 FROM ow.enrichments WHERE job_id=ANY(%s::uuid[]) "
        "AND NOT document_id=ANY(%s::text[]) LIMIT 1",
        (jobs, ids),
    ).fetchone():
        raise WorkbenchError("PURGE_CROSS_ITEM_REFERENCE")
    by_job = {j["job_id"]: j for j in chosen["jobs"]}
    for enrichment in chosen["enrichments"]:
        job = by_job.get(enrichment["job_id"])
        if (
            not job
            or not isinstance(job["payload"], dict)
            or job["payload"].get("document_id") != enrichment["document_id"]
        ):
            raise WorkbenchError("PURGE_CROSS_ITEM_REFERENCE")
    chosen["job_events"] = select("job_events", "job_id=ANY(%s::uuid[])", jobs)
    chosen["job_acknowledgements"] = select("job_acknowledgements", "job_id=ANY(%s::uuid[])", jobs)
    chosen["chunks"] = select("chunks", by_document_id, ids)
    chosen["document_heads"] = select("document_heads", by_document_id, ids)
    chosen["briefings"] = _briefings(conn, documents, held, budget)
    snapshots = [d["snapshot_id"] for d in chosen["documents"]]
    shared = {
        r["snapshot_id"]
        for r in conn.execute(
            "SELECT DISTINCT snapshot_id FROM ow.documents "
            "WHERE snapshot_id=ANY(%s::text[]) AND NOT document_id=ANY(%s::text[])",
            (snapshots, ids),
        ).fetchall()
    }
    chosen["snapshots"] = select(
        "snapshots", "snapshot_id=ANY(%s::text[])", list(set(snapshots) - shared)
    )
    generations = set()
    if retrieval:
        for name in ("retrieval_members", "retrieval_exclusions", "retrieval_vectors"):
            chosen[name] = select(name, by_document_id, ids)
            generations.update(r["generation_id"] for r in chosen[name])
        chosen["retrieval_active"] = select(
            "retrieval_active", "generation_id=ANY(%s::uuid[])", list(generations)
        )
    return logical, chosen, generations, shared


def _make_plan(conn, history, policy, request, created_at=None):
    logical, chosen, generations, shared = _closure(conn, history, policy, request)
    rows = {
        name: tuple(Row(key=_key(name, r), sha256=digest(recovery._json(r))) for r in values)
        for name, values in chosen.items()
    }
    control = policy["lifecycle_control"][0]
    residual = conn.execute(
        "SELECT (SELECT count(*) FROM ow.collection_runs "
        "WHERE source_id=%s AND raw_sha256 IS NOT NULL) + "
        "(SELECT count(*) FROM ow.collection_state "
        "WHERE source_id=%s AND raw_sha256 IS NOT NULL) AS n",
        (logical[0], logical[0]),
    ).fetchone()["n"]
    return Plan(
        request=request,
        created_at=created_at
        or conn.execute("SELECT transaction_timestamp() AS t").fetchone()["t"],
        dataset_id=control["dataset_id"],
        policy_revision=control["revision"],
        migrations=history,
        source_id=logical[0],
        external_key=logical[1],
        rows=rows,
        invalidated_generations=tuple(sorted(generations)),
        shared_snapshots=tuple(sorted(shared)),
        retained_collection_references=residual,
    )


def plan(db, path: Path, *, document_id, operation_id, actor, rationale):
    request = Request(
        document_id=document_id, operation_id=operation_id, actor=actor, rationale=rationale
    )
    if not actor.strip() or not rationale.strip():
        raise WorkbenchError("INVALID_PURGE_REQUEST")
    with db.connect(lifecycle_exclusive=True) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        history = _admit(conn)
        value = _make_plan(conn, history, _policy(conn), request)
        payload = value.model_dump(mode="json")
        sha = digest(recovery._json(payload))
        bundle = recovery._json({"payload": payload, "sha256": sha})
        if len(bundle) > MAX_PLAN:
            raise WorkbenchError("PURGE_LIMIT_EXCEEDED")
        recovery._write_new(path, bundle)
    return {
        "sha256": sha,
        "counts": {n: len(v) for n, v in value.rows.items()},
        "invalidated_generations": len(value.invalidated_generations),
        "shared_snapshots": len(value.shared_snapshots),
        "retained_collection_references": value.retained_collection_references,
        "classification": "private_purge_plan",
        "physical_erasure": False,
    }


def _delete_rows(conn, table, keys):
    conditions = sql.SQL(" AND ").join(
        sql.SQL("{}=%s").format(sql.Identifier(k)) for k in KEYS[table]
    )
    query = sql.SQL("DELETE FROM ow.{} WHERE ").format(sql.Identifier(table)) + conditions
    # One pipeline for all rows: the exclusive lifecycle lock is held meanwhile.
    with conn.cursor() as cursor:
        cursor.executemany(query, [tuple(key[k] for k in KEYS[table]) for key in keys])
        return cursor.rowcount


def _read_plan(path, expected_sha):
    try:
        payload = recovery._read_envelope(path, expected_sha, limit=MAX_PLAN)
        model = LegacyPlan if payload.get("format") == 1 else Plan
        return model.model_validate_json(recovery._json(payload))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise WorkbenchError("INVALID_PURGE_PLAN") from None


def receipt(db, path: Path, expected_sha: str):
    """Read one historical decision without executing or replaying a deletion."""
    plan = _read_plan(path, expected_sha)
    request = plan.request
    with db.connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        _admit(conn)
        # Bound both the stored value and its expanded representation before
        # returning any JSON to the client. Never fetch the whole policy here.
        event = conn.execute(
            """SELECT e.action='purge' AND e.request_sha256=%s AND e.revision=%s
                      AND e.source_id=%s AND e.external_key=%s AND e.actor=%s AND e.rationale=%s
                      AND c.dataset_id::text=%s AND c.revision>=e.revision AS matches,
                      CASE WHEN pg_column_size(e.result)>%s THEN NULL
                           WHEN octet_length(e.result::text)<=%s THEN e.result::text END AS result
               FROM ow.lifecycle_events e LEFT JOIN ow.lifecycle_control c ON c.singleton
               WHERE e.operation_id=%s""",
            (
                plan.request_sha(expected_sha),
                plan.policy_revision + 1,
                plan.source_id,
                plan.external_key,
                request.actor,
                request.rationale,
                plan.dataset_id,
                MAX_RECEIPT_BYTES,
                MAX_RECEIPT_BYTES,
                request.operation_id,
            ),
        ).fetchone()
    if not event:
        raise WorkbenchError("PURGE_RECEIPT_NOT_FOUND")
    if not event["matches"]:
        raise WorkbenchError("PURGE_OPERATION_CONFLICT")
    if event["result"] is None:
        raise WorkbenchError("INVALID_PURGE_RECEIPT")
    try:
        result = lifecycle.PurgeResult.model_validate_json(event["result"])
    except ValueError:
        raise WorkbenchError("INVALID_PURGE_RECEIPT") from None
    if (
        result.operation_id != request.operation_id
        or result.plan_sha256 != expected_sha
        or str(result.dataset_id) != plan.dataset_id
        or result.source_id != plan.source_id
        or result.external_key != plan.external_key
        or result.policy_revision_before != plan.policy_revision
        or result.revision != plan.policy_revision + 1
        # A legacy receipt can omit newer tables, never a table in its own plan.
        or not plan.rows.keys() <= result.counts.keys()
        or result.counts["retrieval_generations_invalidated"] != len(plan.invalidated_generations)
        or any(result.counts.get(name, 0) != len(plan.rows.get(name, ())) for name in DELETE_ORDER)
    ):
        raise WorkbenchError("INVALID_PURGE_RECEIPT")
    return {"status": "recorded", "receipt": result.model_dump(mode="json")}


def apply(db, path: Path, expected_sha: str):
    value = _read_plan(path, expected_sha)
    with db.connect(lifecycle_exclusive=True) as conn, lifecycle.capacity_errors():
        history = _admit(conn)
        policy = _policy(conn)
        prior = conn.execute(
            "SELECT * FROM ow.lifecycle_events WHERE operation_id=%s", (value.request.operation_id,)
        ).fetchone()
        request_sha = value.request_sha(expected_sha)
        if prior:
            if prior["action"] != "purge" or prior["request_sha256"] != request_sha:
                raise WorkbenchError("PURGE_OPERATION_CONFLICT")
            result = lifecycle.PurgeResult.model_validate_json(recovery._json(prior["result"]))
            control = conn.execute("SELECT dataset_id FROM ow.lifecycle_control").fetchone()
            if str(result.dataset_id) != str(control["dataset_id"]):
                raise WorkbenchError("PURGE_OPERATION_CONFLICT")
            return {**result.model_dump(mode="json"), "replayed": True}
        if isinstance(value, LegacyPlan):
            raise WorkbenchError("PURGE_PLAN_FORMAT_UNSUPPORTED")
        observed = _make_plan(conn, history, policy, value.request, value.created_at)
        # Every collection run of the source changes this count. It informs the
        # reviewer; the deletion does not depend on it.
        observed = observed.model_copy(
            update={"retained_collection_references": value.retained_collection_references}
        )
        if observed != value:
            raise WorkbenchError("PURGE_STALE_PLAN")
        if value.policy_revision >= lifecycle.MAX_REVISION:
            raise WorkbenchError("LIFECYCLE_LIMIT_EXCEEDED")
        counts = {key: 0 for key in lifecycle.PURGE_COUNT_KEYS}
        for name in DELETE_ORDER:
            if name not in value.rows:
                continue
            counts[name] = _delete_rows(conn, name, [r.key for r in value.rows[name]])
            if counts[name] != len(value.rows[name]):
                raise WorkbenchError("PURGE_CHANGED_DURING_APPLY")
        if value.invalidated_generations:
            counts["retrieval_generations_invalidated"] = conn.execute(
                "UPDATE ow.retrieval_generations SET status='failed',"
                "error_code='RETIRED_RECORD_PURGED' "
                "WHERE generation_id=ANY(%s::uuid[])",
                (list(value.invalidated_generations),),
            ).rowcount
            if counts["retrieval_generations_invalidated"] != len(value.invalidated_generations):
                raise WorkbenchError("PURGE_CHANGED_DURING_APPLY")
        revision = conn.execute(
            "UPDATE ow.lifecycle_control SET revision=revision+1 RETURNING revision"
        ).fetchone()["revision"]
        result = lifecycle.PurgeResult.model_validate_json(
            recovery._json(
                {
                    "format": 1,
                    "kind": "retired_record_purge",
                    "operation_id": value.request.operation_id,
                    "plan_sha256": expected_sha,
                    "dataset_id": value.dataset_id,
                    "source_id": value.source_id,
                    "external_key": value.external_key,
                    "policy_revision_before": value.policy_revision,
                    "revision": revision,
                    "counts": counts,
                    "sql_deleted": True,
                    "physical_erasure": False,
                    "cas_objects_deleted": 0,
                    "backup_erasure": False,
                }
            )
        ).model_dump(mode="json")
        conn.execute(
            "INSERT INTO ow.lifecycle_events(operation_id,request_sha256,revision,"
            "source_id,external_key,action,actor,rationale,result) "
            "VALUES (%s,%s,%s,%s,%s,'purge',%s,%s,%s)",
            (
                value.request.operation_id,
                request_sha,
                revision,
                value.source_id,
                value.external_key,
                value.request.actor,
                value.request.rationale,
                Jsonb(result),
            ),
        )
    # A lost commit acknowledgement remains an error. An explicit retry reads the
    # transactionally stored decision rather than inferring success from missing rows.
    return {**result, "replayed": False}
