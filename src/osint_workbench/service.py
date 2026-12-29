from .database import Database
from .errors import WorkbenchError
from .evidence import EvidenceStore
from .search import SearchFilters, validate_query
from .text import digest

_REFERENCE_METADATA = (
    "strategy",
    "corpus_state",
    "generation_id",
    "space_id",
    "excluded_documents",
    "omitted_candidates",
    "degraded",
    "degradation_reason",
    "reranker_id",
    "rerank_input",
    "candidate_limit",
)


class ReadService:
    def __init__(self, db: Database, store: EvidenceStore, *, encoder=None, reranker=None):
        db.validate_reader()
        if not store.read_only:
            raise ValueError("reader requires a read-only store")
        self.db, self.store = db, store
        self.reranker = None
        self.reranker_id = None
        if reranker is not None:
            from .local_reranker import LocalReranker, RerankerManifest

            if not isinstance(reranker, LocalReranker):
                raise WorkbenchError("RERANK_CONFIGURATION_INVALID")
            try:
                manifest = RerankerManifest.model_validate_json(reranker.manifest.model_dump_json())
            except (ValueError, TypeError):
                raise WorkbenchError("RERANK_CONFIGURATION_INVALID") from None
            # Search output and native scoring share an owned configuration.
            self.reranker = LocalReranker(manifest)
            self.reranker_id = manifest.identity()
        self.index = None
        if encoder is not None:
            from .vector_index import VectorIndex

            self.index = VectorIndex(db, encoder)

    def require_evidence_ready(self):
        """Check one ordered visible pair, or only the directory with no visible rows.

        This is stdio startup readiness, not corpus identity or completeness.
        Keep database admission before filesystem admission and retain per-read checks.
        """
        try:
            with self.db.connect() as conn:
                self.db.validate_reader(connection=conn)
                row = conn.execute(
                    "SELECT raw_sha256,text_sha256 FROM ow.visible_snapshots "
                    "ORDER BY snapshot_id LIMIT 1"
                ).fetchone()
                if row is not None:
                    self.store.require_any_set(((row["raw_sha256"], row["text_sha256"]),))
                else:
                    try:
                        with self.store.admission():
                            pass
                    except OSError:
                        raise WorkbenchError("EVIDENCE_UNAVAILABLE") from None
        except WorkbenchError:
            raise
        except Exception:
            raise WorkbenchError("BACKEND_UNAVAILABLE") from None

    def search(
        self,
        query: str,
        limit: int = 20,
        offset: int = 0,
        *,
        source_id: str | None = None,
        published_since: str | None = None,
        published_until: str | None = None,
        view: str = "excerpts",
    ):
        validate_query(query)
        filters = SearchFilters.parse(source_id, published_since, published_until)
        if view not in ("excerpts", "references"):
            raise WorkbenchError("INVALID_SEARCH_VIEW")
        # Keep lifecycle authority over candidates through optional local inference.
        with self.db.connect():
            page = self._search(query, limit, offset, filters)
        if view == "references":
            # Positive selection after ranking. Future row fields must not
            # silently disclose source labels, titles or text to this client.
            return {
                **{key: page[key] for key in _REFERENCE_METADATA if key in page},
                "view": view,
                "results": [
                    {"document_id": row["document_id"], "snapshot_id": row["snapshot_id"]}
                    for row in page["results"]
                ],
            }
        for row in page["results"]:
            if row["published_at"] is not None:
                row["published_at"] = row["published_at"].isoformat()
            row["excerpt_start"] = 0
            row["excerpt_end"] = len(row["excerpt"])
        return {**page, "view": view}

    def _search(self, query: str, limit: int, offset: int, filters: SearchFilters):
        size, start = limit, offset
        if self.reranker is not None:
            if (
                type(limit) is not int
                or not 1 <= limit <= 32
                or type(offset) is not int
                or not 0 <= offset <= 32
            ):
                raise WorkbenchError("INVALID_RERANK_PAGE")
            size, start = 32, 0
        if self.index is not None:
            result = self.index.search(query, size, start, filters=filters)
        else:
            rows = self.db.search(query, size, start, filters=filters)
            for position, row in enumerate(rows, start + 1):
                row["lexical_rank"] = position
            result = {
                "strategy": "lexical",
                "degraded": False,
                "results": rows,
            }
        if self.reranker is None:
            return result
        ranked = self.reranker.rank(query, result["results"]) if result["results"] else []
        return {
            **result,
            "strategy": result["strategy"] + "-reranked",
            "reranker_id": self.reranker_id,
            "rerank_input": "first_1000_codepoints",
            "candidate_limit": 32,
            "results": ranked[offset : offset + limit],
        }

    def status(self, *, include_coverage=False):
        value = self.db.status()
        if self.index is not None:
            value.update(self.index.status(include_coverage=include_coverage))
        return value

    def assertions(self, document_id=None, subject=None, limit=20, offset=0):
        from .intelligence import assertions

        return assertions(
            self.db, document_id=document_id, subject=subject, limit=limit, offset=offset
        )

    def briefing(self, briefing_id):
        from .intelligence import get_briefing

        return get_briefing(self.db, self.store, briefing_id)

    def document(self, document_id: str, offset: int = 0, size: int = 8000):
        result = self.db.document(document_id, offset, size)
        snapshot = self.db.snapshot(result["snapshot_id"])
        body = self.store.get(snapshot["text_sha256"]).decode("utf-8")
        if digest(result.pop("full_body").encode()) != snapshot["text_sha256"]:
            raise WorkbenchError("EVIDENCE_INTEGRITY_MISMATCH")
        result["text"] = body[offset : offset + size]
        result["text_sha256"] = snapshot["text_sha256"]
        result["text_start"] = min(offset, len(body))
        result["text_end"] = result["text_start"] + len(result["text"])
        result["integrity"] = "verified"
        return result

    def evidence(self, snapshot_id: str):
        result = self.db.snapshot(snapshot_id)
        self.store.get(result["raw_sha256"])
        self.store.get(result["text_sha256"])
        return {**result, "integrity": "verified", "review": "unreviewed"}
