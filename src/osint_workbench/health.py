"""Explicit operator thresholds over reader-visible aggregate metadata.

This is a bounded readiness sample, not an SLO, evidence-integrity probe or model
execution test. Source age uses the database clock and also respects each source's
configured freshness state. Retrieval readiness means the configured index reports
an active compatible generation. Optional checks compare head IDs with that
generation and verify document-level vector presence. Neither establishes recall.
Status and source aggregates use separate read transactions and are not an atomic
snapshot. Existing database connection, statement and admission timeouts apply.
"""

from .database import SCHEMA_VERSION
from .errors import WorkbenchError
from .service import ReadService
from .vector_index import MAX_CORPUS_DOCUMENTS

_SOURCE_COUNTS = (
    "sources",
    "enabled_sources",
    "unobserved_sources",
    "uncollected_sources",
    "stale_sources",
    "error_sources",
    "future_source_successes",
)
_PROFILE_COUNTS = (
    "attempted_sources",
    "unmatched_attempts",
    "future_source_attempts",
    "fresh_sources",
    "partial_sources",
    "retained_after_error_sources",
)
_SOURCE_FIELDS = """SELECT count(*) AS sources,
    count(*) FILTER (WHERE enabled) AS enabled_sources,
    count(*) FILTER (WHERE enabled AND last_success IS NULL
      AND last_attempt IS NOT NULL) AS unobserved_sources,
    count(*) FILTER (WHERE enabled AND last_success IS NULL
      AND last_attempt IS NULL) AS uncollected_sources,
    count(*) FILTER (WHERE enabled AND (freshness='stale' OR
      extract(epoch FROM statement_timestamp()-last_success)>%s)) AS stale_sources,
    count(*) FILTER (WHERE enabled AND last_error IS NOT NULL) AS error_sources,
    count(*) FILTER (WHERE enabled AND last_success>statement_timestamp())
      AS future_source_successes"""
_SOURCE_QUERY = _SOURCE_FIELDS + " FROM ow.source_status"
_PROFILE_QUERY = (
    _SOURCE_FIELDS
    + """,
    count(*) FILTER (WHERE enabled AND last_attempt IS NOT NULL) AS attempted_sources,
    count(*) FILTER (WHERE enabled AND last_attempt IS NOT NULL
      AND (last_success IS NULL OR last_attempt>last_success)) AS unmatched_attempts,
    count(*) FILTER (WHERE enabled AND last_attempt>statement_timestamp())
      AS future_source_attempts,
    count(*) FILTER (WHERE enabled AND freshness='fresh'
      AND extract(epoch FROM statement_timestamp()-last_success)<=%s
      AND last_success<=statement_timestamp()) AS fresh_sources,
    count(*) FILTER (WHERE enabled AND last_error='API_PARTIAL') AS partial_sources,
    count(*) FILTER (WHERE enabled AND last_error IS NOT NULL AND last_success IS NOT NULL)
      AS retained_after_error_sources
    FROM ow.source_status"""
)


def _count(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def _profile_facts(status, sources):
    """Project only validated counts. Unknown coverage must never look complete."""
    successful = (
        sources["enabled_sources"] - sources["unobserved_sources"] - sources["uncollected_sources"]
    )
    retained = sources["retained_after_error_sources"]
    if (
        sources["unmatched_attempts"] > sources["attempted_sources"]
        or sources["future_source_attempts"] > sources["attempted_sources"]
        or sources["partial_sources"] > sources["error_sources"]
        or retained > sources["error_sources"]
        or sources["error_sources"] - retained > sources["unobserved_sources"]
        or sources["fresh_sources"] + retained > successful
        or sources["fresh_sources"] + sources["stale_sources"] > successful
        or sources["fresh_sources"] + sources["future_source_successes"] > successful
    ):
        return None
    active = status.get("active_documents")
    indexed = status.get("indexed_documents")
    excluded = status.get("excluded_documents")
    coverage = "unavailable"
    if status.get("corpus_state") == "current":
        if (
            not all(_count(n) for n in (active, indexed, excluded))
            or active > MAX_CORPUS_DOCUMENTS
            or indexed + excluded > active
        ):
            return None
        if active == 0:
            coverage = "empty"
        else:
            coverage = "complete" if indexed == active else "partial"
    elif active is not None or indexed is not None:
        return None
    return {
        **{key: sources[key] for key in _PROFILE_COUNTS},
        "successful_sources": successful,
        "ready_jobs": status["ready_jobs"],
        "running_jobs": status["running_jobs"],
        "active_documents": active,
        "indexed_documents": indexed,
        "coverage_state": coverage,
    }


def _profiles(facts, thresholds):
    collected = facts["enabled_sources"] - facts["uncollected_sources"]
    if not facts["enabled_sources"]:
        acquisition = "unconfigured"
    elif not collected:
        acquisition = "manual"
    elif not facts["successful_sources"]:
        acquisition = "unavailable" if facts["error_sources"] else "unobserved"
    elif (
        facts["fresh_sources"] < collected
        or facts["unmatched_attempts"]
        or facts["future_source_attempts"]
    ):
        acquisition = "degraded"
    else:
        acquisition = "ready"
    backlog = (
        facts["pending_jobs"] > thresholds["max_pending_jobs"]
        or facts["failed_jobs"] - facts["acknowledged_failed_jobs"] > thresholds["max_failed_jobs"]
    )
    if facts["retrieval_state"] in ("not_configured", "unconfigured"):
        retrieval = "unconfigured"
    elif facts["retrieval_state"] != "ready":
        retrieval = "unavailable"
    else:
        retrieval = "ready" if facts["coverage_state"] == "complete" else "degraded"
    return {
        "acquisition": acquisition,
        "jobs": "degraded" if backlog else "ready",
        "retrieval": retrieval,
    }


def check(
    service: ReadService | None,
    *,
    max_source_age_seconds: int,
    max_pending_jobs: int,
    max_failed_jobs: int,
    require_retrieval: bool = False,
    require_current_index: bool = False,
    profile_states: bool = False,
    require_complete_index: bool = False,
) -> dict:
    """Return fixed aggregate facts and reason codes, excluding arbitrary backend fields.

    Pending means ready plus running jobs of every kind. The failed limit applies to
    failed jobs that no operator has acknowledged. A source that no collector has
    attempted has nothing to observe. Disabled sources do not
    fail freshness checks, but an installation without enabled sources is not
    ready. Equality with a job/age limit is accepted. Configuration bounds constrain
    inputs only; callers supply every numeric threshold explicitly.
    """
    if (
        type(max_source_age_seconds) is not int
        or not 1 <= max_source_age_seconds <= 31536000
        or type(max_pending_jobs) is not int
        or not 0 <= max_pending_jobs <= 1000000
        or type(max_failed_jobs) is not int
        or not 0 <= max_failed_jobs <= 1000000
        or type(require_retrieval) is not bool
        or type(require_current_index) is not bool
        or type(profile_states) is not bool
        or type(require_complete_index) is not bool
    ):
        raise WorkbenchError("INVALID_HEALTH_THRESHOLDS")
    profile_states = profile_states or require_complete_index
    require_current_index = require_current_index or require_complete_index
    require_retrieval = require_retrieval or require_current_index
    result: dict = {
        "format": 2 if profile_states else 1,
        "kind": "aggregate_health",
        "ready": False,
        "reasons": [],
        "thresholds": {
            "max_source_age_seconds": max_source_age_seconds,
            "max_pending_jobs": max_pending_jobs,
            "max_failed_jobs": max_failed_jobs,
            "require_retrieval": require_retrieval,
            "require_current_index": require_current_index,
        },
        "facts": {
            "schema_version": None,
            **dict.fromkeys(_SOURCE_COUNTS),
            "pending_jobs": None,
            "failed_jobs": None,
            "acknowledged_failed_jobs": None,
            "retrieval": "unavailable",
            "retrieval_state": "unavailable",
            "corpus_state": "unavailable",
            "excluded_documents": None,
        },
    }
    counts: tuple[str, ...] = _SOURCE_COUNTS
    query = _SOURCE_QUERY
    parameters: tuple[int, ...] = (max_source_age_seconds,)
    if profile_states:
        counts += _PROFILE_COUNTS
        query = _PROFILE_QUERY
        parameters = (max_source_age_seconds, max_source_age_seconds)
        result["thresholds"]["require_complete_index"] = require_complete_index
        result["profiles"] = dict.fromkeys(("acquisition", "jobs", "retrieval"), "unavailable")
        result["facts"].update(
            **dict.fromkeys(_PROFILE_COUNTS),
            successful_sources=None,
            ready_jobs=None,
            running_jobs=None,
            active_documents=None,
            indexed_documents=None,
            coverage_state="unavailable",
        )
    if service is None:
        result["reasons"] = ["HEALTH_UNAVAILABLE"]
        return result
    try:
        status = service.status(include_coverage=True) if profile_states else service.status()
        if not isinstance(status, dict) or not all(
            _count(status.get(key))
            for key in ("schema_version", "ready_jobs", "running_jobs", "failed_jobs")
        ):
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        if profile_states and status["schema_version"] != SCHEMA_VERSION:
            # Do not interpret profile counts under an unknown schema contract.
            result["facts"]["schema_version"] = status["schema_version"]
            result["reasons"] = ["HEALTH_SCHEMA_MISMATCH"]
            return result
        # An older view has no acknowledgements, and then every failed job counts.
        acknowledged = status.get("acknowledged_failed_jobs", 0)
        if not _count(acknowledged) or acknowledged > status["failed_jobs"]:
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        retrieval = status.get("retrieval")
        retrieval_state = status.get("retrieval_state", "not_configured")
        corpus_state = status.get("corpus_state", "unavailable")
        excluded = status.get("excluded_documents")
        if retrieval not in ("lexical", "hybrid-exact") or (
            retrieval == "hybrid-exact"
            and retrieval_state
            not in ("ready", "unconfigured", "migration_required", "incompatible")
        ):
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        if (
            corpus_state not in ("current", "changed", "unavailable")
            or (
                corpus_state != "unavailable"
                and (retrieval != "hybrid-exact" or retrieval_state != "ready")
            )
            or (excluded is not None and (retrieval != "hybrid-exact" or not _count(excluded)))
        ):
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        with service.db.connect() as conn:
            # Aggregate in SQL: source IDs, URLs, timestamps and error text never
            # enter the result or Python-side source inventory.
            sources = conn.execute(query, parameters).fetchone()
        if not isinstance(sources, dict) or not all(_count(sources.get(k)) for k in counts):
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        if (
            any(sources[k] > sources["enabled_sources"] for k in counts[2:])
            or sources["unobserved_sources"] + sources["uncollected_sources"]
            > sources["enabled_sources"]
            or sources["enabled_sources"] > sources["sources"]
        ):
            result["reasons"] = ["HEALTH_INVALID_STATUS"]
            return result
        facts = result["facts"]
        facts["acknowledged_failed_jobs"] = acknowledged
        if profile_states:
            extra = _profile_facts(status, sources)
            if extra is None:
                result["reasons"] = ["HEALTH_INVALID_STATUS"]
                return result
            facts.update(extra)
        facts.update({key: sources[key] for key in _SOURCE_COUNTS})
        facts.update(
            schema_version=status["schema_version"],
            pending_jobs=status["ready_jobs"] + status["running_jobs"],
            failed_jobs=status["failed_jobs"],
            retrieval=retrieval,
            retrieval_state=retrieval_state if retrieval == "hybrid-exact" else "not_configured",
            corpus_state=corpus_state,
            excluded_documents=excluded,
        )
        if profile_states:
            result["profiles"] = _profiles(facts, result["thresholds"])
        reasons = result["reasons"]
        for failed, code in (
            (facts["schema_version"] != SCHEMA_VERSION, "HEALTH_SCHEMA_MISMATCH"),
            (facts["enabled_sources"] == 0, "HEALTH_UNCONFIGURED"),
            (facts["unobserved_sources"] > 0, "HEALTH_SOURCE_UNOBSERVED"),
            (facts["stale_sources"] > 0, "HEALTH_SOURCE_STALE"),
            (facts["error_sources"] > 0, "HEALTH_SOURCE_ERROR"),
            (facts["future_source_successes"] > 0, "HEALTH_SOURCE_CLOCK_SKEW"),
            (facts["pending_jobs"] > max_pending_jobs, "HEALTH_PENDING_JOBS_EXCEEDED"),
            (
                facts["failed_jobs"] - acknowledged > max_failed_jobs,
                "HEALTH_FAILED_JOBS_EXCEEDED",
            ),
            (
                require_retrieval and (retrieval != "hybrid-exact" or retrieval_state != "ready"),
                "HEALTH_RETRIEVAL_UNAVAILABLE",
            ),
            (
                require_current_index
                and retrieval == "hybrid-exact"
                and retrieval_state == "ready"
                and corpus_state != "current",
                "HEALTH_INDEX_NOT_CURRENT",
            ),
            (
                require_complete_index
                and corpus_state == "current"
                and facts["coverage_state"] != "complete",
                "HEALTH_INDEX_INCOMPLETE",
            ),
        ):
            if failed:
                reasons.append(code)
        result["ready"] = not reasons
    except Exception:
        # Backend error codes and exception strings can carry operator data;
        # none are an allowed public health reason or fact.
        result["reasons"] = ["HEALTH_UNAVAILABLE"]
    return result
