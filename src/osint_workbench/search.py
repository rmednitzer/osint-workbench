"""Selectors and disclosure choices shared by the reader's search profiles."""

import json

from psycopg.sql import SQL
from pydantic import ConfigDict, model_validator

from .advisory import UtcDatetime
from .contracts import Identifier, StrictModel
from .errors import WorkbenchError


class SearchFilters(StrictModel):
    model_config = ConfigDict(frozen=True)

    source_id: Identifier | None = None
    published_since: UtcDatetime | None = None
    published_until: UtcDatetime | None = None

    @model_validator(mode="after")
    def ordered(self):
        if (
            self.published_since is not None
            and self.published_until is not None
            and self.published_since >= self.published_until
        ):
            raise ValueError("empty publication interval")
        return self

    @classmethod
    def parse(
        cls,
        source_id: str | None = None,
        published_since: str | None = None,
        published_until: str | None = None,
    ) -> "SearchFilters":
        # Bound before JSON encoding. Use the same strict timestamp parser as
        # acquisition, including offset validation and UTC overflow checks.
        values = {
            "source_id": source_id,
            "published_since": published_since,
            "published_until": published_until,
        }
        for key, value in values.items():
            if value is not None and (
                type(value) is not str or len(value) > (96 if key == "source_id" else 32)
            ):
                raise WorkbenchError("INVALID_SEARCH_FILTER")
        try:
            return cls.model_validate_json(json.dumps(values))
        except ValueError:
            raise WorkbenchError("INVALID_SEARCH_FILTER") from None


def validate_query(query: str) -> None:
    if (
        not isinstance(query, str)
        or not 1 <= len(query) <= 2000
        or not query.strip()
        or "\0" in query
    ):
        raise WorkbenchError("INVALID_QUERY")
    try:
        query.encode("utf-8")
    except UnicodeError:
        raise WorkbenchError("INVALID_QUERY") from None


NO_FILTERS = SearchFilters()

# Fixed SQL only. The reader's lifecycle view remains authoritative at each
# statement. SQL null comparisons exclude undated documents on either bound.
ELIGIBLE_DOCUMENTS = SQL("""WITH eligible AS (
    SELECT * FROM ow.active_documents
    WHERE (%(source_id)s::text IS NULL OR source_id = %(source_id)s)
      AND (%(published_since)s::timestamptz IS NULL OR published_at >= %(published_since)s)
      AND (%(published_until)s::timestamptz IS NULL OR published_at < %(published_until)s)
) """)

# One lexical candidate contract for direct reads and fusion. Deduplicate IDs
# before limiting (several retained heads can point to one document). Avoid
# fetching, sorting or measuring every matching document's body to rank a page.
# ow.search_query matches identifiers without word positions (ADR-0072). The rank
# keeps the phrase form, because a lexeme without positions adds nothing to it.
LEXICAL_CANDIDATES = ELIGIBLE_DOCUMENTS + SQL(""", ranked AS (
    SELECT DISTINCT document_id,
           ts_rank_cd(search_vector, websearch_to_tsquery('simple', %(query)s)) AS rank
    FROM eligible WHERE search_vector @@ (SELECT ow.search_query(%(query)s))
    ORDER BY rank DESC, document_id LIMIT %(limit)s OFFSET %(offset)s
) """)
