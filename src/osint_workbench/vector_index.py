"""Exact pgvector generations: only fully accounted builds may activate.

Explicit content exclusions can leave an active generation semantically partial.
"""

import json
import uuid
from importlib.resources import files

import psycopg
from psycopg.sql import SQL
from psycopg.types.json import Jsonb

from .database import LIFECYCLE_LOCK, Database, migrate, refuse_during_checkpoint
from .errors import WorkbenchError
from .evidence import EvidenceStore
from .lifecycle import assert_document_visible
from .local_encoder import EncoderManifest, LocalEncoder
from .retrieval import reciprocal_rank_fusion
from .retrieval_profile import current as profile_current
from .search import (
    ELIGIBLE_DOCUMENTS,
    LEXICAL_CANDIDATES,
    NO_FILTERS,
    SearchFilters,
    validate_query,
)
from .text import digest


def migrate_retrieval(dsn):
    migrate(dsn)
    # Keep this literal declaration readable by the repository's static checker.
    # A source contract test binds its exact order to retrieval_profile.MIGRATIONS.
    scripts = [
        files("osint_workbench").joinpath(p).read_text()
        for p in (
            "retrieval.sql",
            "migrations/retrieval_002_lifecycle.sql",
            "migrations/retrieval_003_purge_role.sql",
            "migrations/retrieval_004_member_exclusions.sql",
            "migrations/retrieval_005_writer_updates.sql",
            "migrations/retrieval_006_profile_status.sql",
        )
    ]
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LIFECYCLE_LOCK,))
        conn.execute("SELECT pg_advisory_xact_lock(418287405)")
        relation = conn.execute("SELECT to_regclass('ow.retrieval_migrations')").fetchone()
        if relation is None:
            raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH")
        exists = relation[0]
        applied: dict[int, str] = (
            dict(conn.execute("SELECT version,sha256 FROM ow.retrieval_migrations").fetchall())
            if exists
            else {}
        )
        if set(applied) != set(range(1, len(applied) + 1)) or len(applied) > len(scripts):
            raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH")
        if len(applied) < len(scripts):
            refuse_during_checkpoint(conn)
        if (
            not exists
            and conn.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone()
        ):
            raise WorkbenchError("VECTOR_EXTENSION_ALREADY_PROVISIONED")
        for version, script in enumerate(scripts, 1):
            sha = digest(script.encode())
            if version in applied:
                if applied[version] != sha:
                    raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH")
                continue
            try:
                conn.execute(script)
            except psycopg.Error as exc:
                code = {
                    "OWR01": "RETRIEVAL_MIGRATION_OWNER_REQUIRED",
                    "OWR02": "RETRIEVAL_DEFAULT_ACL_UNSAFE",
                    "OWR03": "RETRIEVAL_STATUS_AUTHORITY_INVALID",
                }.get(exc.sqlstate)
                if code is not None:
                    raise WorkbenchError(code) from None
                if version == 1 and isinstance(exc, psycopg.errors.InsufficientPrivilege):
                    raise WorkbenchError("RETRIEVAL_PROVISIONING_DENIED") from None
                raise
            conn.execute("INSERT INTO ow.retrieval_migrations VALUES (%s,%s)", (version, sha))


MAX_CORPUS_DOCUMENTS = 1000
# The extra row distinguishes overflow from an exact, full-size match.
_HEAD_IDS = SQL(
    "ARRAY(SELECT document_id FROM ow.active_documents ORDER BY document_id LIMIT %s) AS head_ids"
)
# Check each sampled head once. A second chunk, a vector from an older
# generation or a vector for an explicitly excluded member cannot fill a gap.
_COVERAGE = SQL(""", (SELECT count(*) FROM unnest(heads.head_ids) AS h(document_id)
    WHERE EXISTS (SELECT 1 FROM ow.visible_retrieval_vectors v
                  WHERE v.generation_id=g.generation_id AND v.document_id=h.document_id)
      AND NOT EXISTS (SELECT 1 FROM ow.visible_retrieval_exclusions e
                      WHERE e.generation_id=g.generation_id AND e.document_id=h.document_id)
    ) AS indexed_documents""")


def _corpus_digest(document_ids):
    return digest(json.dumps(document_ids).encode())


def _corpus_state(document_ids, expected):
    # Match the generation's ordered head IDs. They bind immutable document
    # content. Never read bodies or run an encoder to sample index currency.
    if len(document_ids) > MAX_CORPUS_DOCUMENTS or _corpus_digest(document_ids) != expected:
        return "changed"
    return "current"


def corpus(conn, *, bodies=False):
    summary = conn.execute("""SELECT count(*) AS n,coalesce(sum(length(body)),0) AS size
                              FROM ow.active_documents""").fetchone()
    if summary["n"] > MAX_CORPUS_DOCUMENTS or summary["size"] > 2_000_000:
        raise WorkbenchError("REFERENCE_CORPUS_LIMIT")
    columns = "document_id,snapshot_id,body" if bodies else "document_id"
    # The selected columns are fixed internal constants.
    rows = conn.execute(
        "SELECT " + columns + " FROM ow.active_documents ORDER BY document_id"  # noqa: S608
    ).fetchall()
    return rows, _corpus_digest([row["document_id"] for row in rows])


# Encoder refusals determined by document content under a fixed manifest. Any
# other failure (integrity, compatibility, timeout, availability) fails the build.
EXCLUSION_REASONS = frozenset(
    {
        "INVALID_ENCODER_INPUT",
        "ENCODER_PACKET_TOO_LARGE",
        "ENCODER_INPUT_TOO_LONG",
        "TOKEN_OFFSETS_UNSUPPORTED",
        "ENCODER_CHUNK_LIMIT",
        "ENCODER_RESULT_LIMIT",
        # A chunk of only unknown tokens can pool to a zero vector.
        "INVALID_EMBEDDING_NORM",
    }
)

# Each member has exactly one disposition: vectors or an explicit exclusion.
_UNACCOUNTED = """SELECT 1 FROM ow.retrieval_members m WHERE generation_id=%s
    AND EXISTS (SELECT 1 FROM ow.retrieval_vectors v
    WHERE v.generation_id=m.generation_id AND v.document_id=m.document_id)
    = EXISTS (SELECT 1 FROM ow.retrieval_exclusions e
    WHERE e.generation_id=m.generation_id AND e.document_id=m.document_id) LIMIT 1"""


def _profile_current(conn):
    return profile_current(conn)


def _excluded(conn, generation_id):
    return conn.execute(
        "SELECT count(*) AS n FROM ow.visible_retrieval_exclusions WHERE generation_id=%s",
        (generation_id,),
    ).fetchone()["n"]


class VectorIndex:
    def __init__(self, db: Database, encoder: LocalEncoder):
        if not isinstance(encoder, LocalEncoder):
            raise WorkbenchError("RETRIEVAL_CONFIGURATION_INVALID")
        try:
            manifest = EncoderManifest.model_validate_json(encoder.manifest.model_dump_json())
        except (ValueError, TypeError):
            raise WorkbenchError("RETRIEVAL_CONFIGURATION_INVALID") from None
        # Keep generation metadata and every native operation on one owned contract.
        self.db, self.encoder = db, LocalEncoder(manifest)
        self.space_id = manifest.identity()

    @staticmethod
    def _building(conn, generation):
        # A status fence is checked under the row lock; all accepted chunks in
        # this transaction retain that authority until commit. Cooperative purge
        # additionally holds the exclusive lifecycle barrier between transactions.
        row = conn.execute(
            "SELECT status FROM ow.retrieval_generations WHERE generation_id=%s FOR UPDATE",
            (generation,),
        ).fetchone()
        if row is None or row["status"] != "building":
            raise WorkbenchError("RETRIEVAL_GENERATION_INVALIDATED")

    def _manifest_matches(self, dimensions, manifest):
        # Canonical identity distinguishes JSON booleans from equal Python ints.
        return (
            dimensions == self.encoder.manifest.space.dimensions
            and manifest is not None
            and digest(json.dumps(manifest, sort_keys=True).encode()) == self.space_id
        )

    def _space_matches(self, conn, dimensions):
        registered = conn.execute(
            "SELECT manifest FROM ow.embedding_spaces WHERE space_id=%s AND dimensions=%s",
            (self.space_id, dimensions),
        ).fetchone()
        return registered is not None and self._manifest_matches(dimensions, registered["manifest"])

    def build(self, store: EvidenceStore):
        with self.db.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows, corpus_sha = corpus(conn, bodies=True)
        if not rows:
            raise WorkbenchError("EMPTY_RETRIEVAL_CORPUS")
        generation = uuid.uuid4()
        manifest = self.encoder.manifest.model_dump(
            exclude={"model_path", "tokenizer_path", "threads"}
        )
        dimensions = self.encoder.manifest.space.dimensions
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO ow.embedding_spaces(space_id,manifest,dimensions)
                          VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",
                (self.space_id, Jsonb(manifest), dimensions),
            )
            if not self._space_matches(conn, dimensions):
                raise WorkbenchError("INCOMPATIBLE_EMBEDDING_SPACE")
            conn.execute(
                """INSERT INTO ow.retrieval_generations
                          (generation_id,space_id,dimensions,corpus_sha256,status)
                          VALUES (%s,%s,%s,%s,'building')""",
                (generation, self.space_id, dimensions, corpus_sha),
            )
        try:
            count = 0
            excluded: dict[str, int] = {}
            for row in rows:
                snapshot = self.db.snapshot(row["snapshot_id"])
                raw_text = store.get(snapshot["text_sha256"])
                store.get(snapshot["raw_sha256"])
                if digest(row["body"].encode()) != digest(raw_text):
                    raise WorkbenchError("DOCUMENT_INTEGRITY_MISMATCH")
                reason = None
                with self.db.connect() as authority:
                    self._building(authority, generation)
                    assert_document_visible(authority, row["document_id"])
                    try:
                        vectors = self.encoder.chunks(raw_text.decode("utf-8"))
                    except WorkbenchError as exc:
                        if exc.code not in EXCLUSION_REASONS:
                            raise
                        vectors, reason = [], exc.code
                if reason is not None:
                    excluded[reason] = excluded.get(reason, 0) + 1
                    if 2 * sum(excluded.values()) > len(rows):
                        raise WorkbenchError("RETRIEVAL_EXCLUSION_LIMIT")
                count += len(vectors)
                if count > 4096:
                    raise WorkbenchError("REFERENCE_CHUNK_LIMIT")
                with self.db.connect() as conn:
                    self._building(conn, generation)
                    assert_document_visible(conn, row["document_id"])
                    conn.execute(
                        "INSERT INTO ow.retrieval_members VALUES (%s,%s)",
                        (generation, row["document_id"]),
                    )
                    if reason is not None:
                        conn.execute(
                            "INSERT INTO ow.retrieval_exclusions VALUES (%s,%s,%s)",
                            (generation, row["document_id"], reason),
                        )
                    for ordinal, vector in enumerate(vectors):
                        start, end = vector["start"], vector["end"]
                        if (
                            type(start) is not int
                            or type(end) is not int
                            or not 0 <= start < end <= len(row["body"])
                            or digest(row["body"][start:end].encode()) != vector["sha256"]
                        ):
                            raise WorkbenchError("INVALID_CHUNK_PROVENANCE")
                        conn.execute(
                            """INSERT INTO ow.retrieval_vectors
                            (generation_id,space_id,dimensions,document_id,ordinal,
                             start_offset,end_offset,text_sha256,embedding)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::ow_vector.vector)""",
                            (
                                generation,
                                self.space_id,
                                dimensions,
                                row["document_id"],
                                ordinal,
                                start,
                                end,
                                vector["sha256"],
                                json.dumps(vector["vector"]),
                            ),
                        )
            with self.db.connect() as conn:
                self._building(conn, generation)
                stored = conn.execute(
                    "SELECT document_id FROM ow.retrieval_members "
                    "WHERE generation_id=%s ORDER BY document_id",
                    (generation,),
                ).fetchall()
                missing = conn.execute(_UNACCOUNTED, (generation,)).fetchone()
                recorded = conn.execute(
                    "SELECT count(*) AS n FROM ow.retrieval_exclusions WHERE generation_id=%s",
                    (generation,),
                ).fetchone()["n"]
                actual_chunks = conn.execute(
                    "SELECT count(*) AS n FROM ow.retrieval_vectors WHERE generation_id=%s",
                    (generation,),
                ).fetchone()["n"]
                # Validate the captured build contract, not the current corpus:
                # unrelated corpus drift remains a separate activation decision.
                if (
                    stored != [{"document_id": row["document_id"]} for row in rows]
                    or missing
                    or actual_chunks != count
                    or recorded != sum(excluded.values())
                    or count == 0
                ):
                    raise WorkbenchError("INCOMPLETE_RETRIEVAL_GENERATION")
                ready = conn.execute(
                    "UPDATE ow.retrieval_generations SET status='ready' "
                    "WHERE generation_id=%s AND status='building' RETURNING generation_id",
                    (generation,),
                ).fetchone()
                if ready is None:
                    raise WorkbenchError("RETRIEVAL_GENERATION_INVALIDATED")
            return {
                "generation_id": str(generation),
                "space_id": self.space_id,
                "documents": len(rows),
                "chunks": count,
                "excluded_documents": sum(excluded.values()),
                "exclusion_reasons": dict(sorted(excluded.items())),
                "status": "ready",
            }
        except Exception as exc:
            code = exc.code if isinstance(exc, WorkbenchError) else "INDEX_BUILD_FAILED"
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE ow.retrieval_generations SET status='failed',error_code=%s "
                    "WHERE generation_id=%s AND status='building'",
                    (code, generation),
                )
            raise WorkbenchError(code) from None

    def activate(self, generation_id):
        try:
            identifier = uuid.UUID(str(generation_id))
        except (ValueError, TypeError):
            raise WorkbenchError("INVALID_GENERATION_ID") from None
        with self.db.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            conn.execute("SELECT pg_advisory_xact_lock(418287407)")
            row = conn.execute(
                "SELECT * FROM ow.retrieval_generations WHERE generation_id=%s", (identifier,)
            ).fetchone()
            if not row or row["status"] != "ready" or row["space_id"] != self.space_id:
                raise WorkbenchError("INCOMPATIBLE_GENERATION")
            if not self._space_matches(conn, row["dimensions"]):
                raise WorkbenchError("INCOMPATIBLE_EMBEDDING_SPACE")
            members, sha = corpus(conn)
            stored = conn.execute(
                "SELECT document_id FROM ow.retrieval_members "
                "WHERE generation_id=%s ORDER BY document_id",
                (identifier,),
            ).fetchall()
            if sha != row["corpus_sha256"] or stored != members or not members:
                raise WorkbenchError("STALE_RETRIEVAL_GENERATION")
            missing = conn.execute(_UNACCOUNTED, (identifier,)).fetchone()
            if missing:
                raise WorkbenchError("INCOMPLETE_RETRIEVAL_GENERATION")
            conn.execute(
                """INSERT INTO ow.retrieval_active(singleton,generation_id) VALUES (true,%s)
                          ON CONFLICT(singleton) DO UPDATE
                          SET generation_id=excluded.generation_id""",
                (identifier,),
            )
        return {"generation_id": str(identifier), "status": "active"}

    def status(self, *, include_coverage=False):
        with self.db.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY")
            status = {"retrieval": "hybrid-exact", "corpus_state": "unavailable"}
            exists = conn.execute(
                "SELECT to_regclass('ow.retrieval_active') AS relation"
            ).fetchone()["relation"]
            if exists is None:
                return {**status, "retrieval_state": "unconfigured"}
            if not _profile_current(conn):
                return {**status, "retrieval_state": "migration_required"}
            # The profile probes must not fix an earlier snapshot. Sample the
            # active generation, its registration, exclusions and heads together.
            row = conn.execute(
                SQL("""SELECT g.space_id,g.generation_id,g.status,g.dimensions,
                       g.corpus_sha256,s.manifest,
                       (SELECT count(*) FROM ow.visible_retrieval_exclusions e
                        WHERE e.generation_id=g.generation_id) AS excluded_documents,
                       heads.head_ids {}
                       FROM ow.retrieval_active a
                       JOIN ow.retrieval_generations g USING(generation_id)
                       CROSS JOIN (SELECT {}) AS heads
                       LEFT JOIN ow.embedding_spaces s ON s.space_id=g.space_id
                         AND s.dimensions=g.dimensions AND s.space_id=%s""").format(
                    _COVERAGE if include_coverage else SQL(""), _HEAD_IDS
                ),
                (MAX_CORPUS_DOCUMENTS + 1, self.space_id),
            ).fetchone()
            if not row:
                return {
                    **status,
                    "retrieval_state": "unconfigured",
                    "generation_id": None,
                    "excluded_documents": None,
                }
            status.update(
                generation_id=str(row["generation_id"]),
                excluded_documents=row["excluded_documents"],
                retrieval_state="incompatible",
            )
            if (
                row["space_id"] == self.space_id
                and row["status"] == "ready"
                and self._manifest_matches(row["dimensions"], row["manifest"])
            ):
                status["retrieval_state"] = "ready"
                status["corpus_state"] = _corpus_state(row["head_ids"], row["corpus_sha256"])
                if include_coverage and status["corpus_state"] == "current":
                    status.update(
                        active_documents=len(row["head_ids"]),
                        indexed_documents=row["indexed_documents"],
                    )
            return status

    def search(
        self, query: str, limit: int = 20, offset: int = 0, *, filters: SearchFilters = NO_FILTERS
    ):
        validate_query(query)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise WorkbenchError("INVALID_PAGE")
        if type(offset) is not int or not 0 <= offset <= 200:
            raise WorkbenchError("INVALID_PAGE")
        with self.db.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            relation = conn.execute(
                "SELECT to_regclass('ow.retrieval_active') AS relation"
            ).fetchone()["relation"]
            if relation is None:
                raise WorkbenchError("RETRIEVAL_UNCONFIGURED")
            if not _profile_current(conn):
                raise WorkbenchError("RETRIEVAL_MIGRATION_REQUIRED")
            active = conn.execute("""SELECT g.* FROM ow.retrieval_active a
                                   JOIN ow.retrieval_generations g
                                   USING(generation_id)""").fetchone()
            if not active:
                raise WorkbenchError("RETRIEVAL_UNCONFIGURED")
            if active["space_id"] != self.space_id or active["status"] != "ready":
                raise WorkbenchError("INCOMPATIBLE_GENERATION")
            if not self._space_matches(conn, active["dimensions"]):
                raise WorkbenchError("INCOMPATIBLE_EMBEDDING_SPACE")
            vector = self.encoder.query(query)
            sample = conn.execute(
                SQL("SELECT ") + _HEAD_IDS, (MAX_CORPUS_DOCUMENTS + 1,)
            ).fetchone()
            corpus_state = _corpus_state(sample["head_ids"], active["corpus_sha256"])
            drifted = corpus_state != "current"
            selectors = filters.model_dump()
            semantic = conn.execute(
                ELIGIBLE_DOCUMENTS
                + SQL("""SELECT v.document_id,
                min(v.embedding OPERATOR(ow_vector.<=>) %(vector)s::ow_vector.vector) AS distance
                FROM ow.visible_retrieval_vectors v JOIN eligible USING(document_id)
                WHERE generation_id=%(generation)s GROUP BY v.document_id
                ORDER BY distance,v.document_id
                LIMIT 100"""),
                {**selectors, "vector": json.dumps(vector), "generation": active["generation_id"]},
            ).fetchall()
            lexical = conn.execute(
                LEXICAL_CANDIDATES
                + SQL("SELECT document_id FROM ranked ORDER BY rank DESC,document_id"),
                {**selectors, "query": query, "limit": 100, "offset": 0},
            ).fetchall()
            rankings = [[r["document_id"] for r in pool] for pool in (lexical, semantic)]
            fused = reciprocal_rank_fusion(rankings)
            # Preserve the contributing positions even if a candidate expires
            # before hydration or the optional reranker reorders this page.
            lexical_ranks, semantic_ranks = (
                {doc: rank for rank, doc in enumerate(pool, 1)} for pool in rankings
            )
            # Repeatable Read preserves row versions, not statement-time expiry.
            # Hydrate the complete bounded union once; filter before pagination
            # while retaining the original RRF scores/order. No pool backfill.
            # Multiple heads may reference one document; DISTINCT also bounds
            # fetched rows by the candidate IDs, before Python materialization.
            hydrated = conn.execute(
                ELIGIBLE_DOCUMENTS
                + SQL("""SELECT DISTINCT document_id,snapshot_id,source_id,title,published_at,
                left(body,1000) AS excerpt, length(body)>1000 AS excerpt_truncated
                FROM eligible WHERE document_id=ANY(%(ids)s::text[])"""),
                {**selectors, "ids": [rank["id"] for rank in fused]},
            ).fetchall()
            by_id = {document["document_id"]: document for document in hydrated}
            visible = [
                {
                    **by_id[rank["id"]],
                    "rrf_score": rank["rrf_score"],
                    "lexical_rank": lexical_ranks.get(rank["id"]),
                    "semantic_rank": semantic_ranks.get(rank["id"]),
                }
                for rank in fused
                if rank["id"] in by_id
            ]
            omitted = len(fused) - len(visible)
            results = visible[offset : offset + limit]
            return {
                "strategy": "hybrid-exact",
                "corpus_state": corpus_state,
                "generation_id": str(active["generation_id"]),
                "space_id": self.space_id,
                # Excluded documents are reachable lexically, never semantically.
                "excluded_documents": _excluded(conn, active["generation_id"]),
                "omitted_candidates": omitted,
                "degraded": drifted or omitted > 0,
                "degradation_reason": (
                    "CORPUS_CHANGED"
                    if drifted
                    else "CANDIDATE_VISIBILITY_CHANGED"
                    if omitted
                    else None
                ),
                "results": results,
            }
