"""Threshold decisions are offline; SQL semantics use a separate native reader case."""

import copy
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from osint_workbench.database import SCHEMA_VERSION
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.health import check
from osint_workbench.service import ReadService

LIMITS = {
    "max_source_age_seconds": 300,
    "max_pending_jobs": 2,
    "max_failed_jobs": 0,
}


def fixture(*, status=None, sources=None):
    counts = {
        "sources": 2,
        "enabled_sources": 1,
        "unobserved_sources": 0,
        "uncollected_sources": 0,
        "stale_sources": 0,
        "error_sources": 0,
        "future_source_successes": 0,
        "attempted_sources": 1,
        "unmatched_attempts": 0,
        "future_source_attempts": 0,
        "fresh_sources": 1,
        "partial_sources": 0,
        "retained_after_error_sources": 0,
    }
    counts.update(sources or {})
    value = {
        "schema_version": SCHEMA_VERSION,
        "ready_jobs": 1,
        "running_jobs": 1,
        "failed_jobs": 0,
        "retrieval": "lexical",
        "synthetic_private_field": "private-host.invalid /private/canary",
    }
    value.update(status or {})
    calls = []

    def execute(query, parameters):
        calls.append((query, parameters))
        return SimpleNamespace(fetchone=lambda: counts)

    service = SimpleNamespace(
        status=lambda *, include_coverage=False: copy.deepcopy(value),
        db=SimpleNamespace(connect=lambda: nullcontext(SimpleNamespace(execute=execute))),
    )
    return service, calls


def test_explicit_threshold_equality_and_fixed_safe_facts():
    service, calls = fixture()
    result = check(service, **LIMITS)
    assert result["ready"] and result["reasons"] == []
    assert result["format"] == 1 and "profiles" not in result
    assert "attempted_sources" not in result["facts"] and "coverage_state" not in result["facts"]
    assert result["thresholds"] == {
        **LIMITS,
        "require_retrieval": False,
        "require_current_index": False,
    }
    assert result["facts"]["pending_jobs"] == 2
    assert result["facts"]["retrieval_state"] == "not_configured"
    assert "private" not in json.dumps(result)
    assert len(calls) == 1 and calls[0][1] == (300,)
    assert "FROM ow.source_status" in calls[0][0]


@pytest.mark.parametrize(
    "status,sources,options,reason",
    [
        ({"schema_version": SCHEMA_VERSION - 1}, {}, {}, "HEALTH_SCHEMA_MISMATCH"),
        ({}, {"sources": 0, "enabled_sources": 0}, {}, "HEALTH_UNCONFIGURED"),
        ({}, {"enabled_sources": 0}, {}, "HEALTH_UNCONFIGURED"),
        ({}, {"unobserved_sources": 1}, {}, "HEALTH_SOURCE_UNOBSERVED"),
        ({}, {"stale_sources": 1}, {}, "HEALTH_SOURCE_STALE"),
        ({}, {"error_sources": 1}, {}, "HEALTH_SOURCE_ERROR"),
        ({}, {"future_source_successes": 1}, {}, "HEALTH_SOURCE_CLOCK_SKEW"),
        ({"running_jobs": 2}, {}, {}, "HEALTH_PENDING_JOBS_EXCEEDED"),
        ({"failed_jobs": 1}, {}, {}, "HEALTH_FAILED_JOBS_EXCEEDED"),
        ({}, {}, {"require_retrieval": True}, "HEALTH_RETRIEVAL_UNAVAILABLE"),
        (
            {"retrieval": "hybrid-exact", "retrieval_state": "migration_required"},
            {},
            {"require_retrieval": True},
            "HEALTH_RETRIEVAL_UNAVAILABLE",
        ),
    ],
)
def test_unconfigured_and_degraded_states_fail_explicitly(status, sources, options, reason):
    service, _ = fixture(status=status, sources=sources)
    result = check(service, **{**LIMITS, **options})
    assert not result["ready"] and result["reasons"] == [reason]


def test_required_retrieval_checks_only_compatible_generation_metadata():
    service, _ = fixture(
        status={
            "retrieval": "hybrid-exact",
            "retrieval_state": "ready",
            "generation_id": "private-generation-canary",
        }
    )
    assert check(service, **LIMITS, require_retrieval=True)["ready"]
    assert "canary" not in json.dumps(check(service, **LIMITS, require_retrieval=True))
    result = check(service, **LIMITS, require_current_index=True)
    assert not result["ready"] and result["reasons"] == ["HEALTH_INDEX_NOT_CURRENT"]
    service, _ = fixture(status={"retrieval": "hybrid-exact", "retrieval_state": "ready"})
    assert check(service, **LIMITS, require_current_index=True)["reasons"] == [
        "HEALTH_INDEX_NOT_CURRENT"
    ]


def test_current_and_complete_are_separate_and_index_policy_is_opt_in():
    status = {
        "retrieval": "hybrid-exact",
        "retrieval_state": "ready",
        "corpus_state": "current",
        "excluded_documents": 1,
    }
    service, _ = fixture(status=status)
    result = check(service, **LIMITS, require_current_index=True)
    assert result["ready"] and result["facts"]["excluded_documents"] == 1
    assert result["thresholds"]["require_retrieval"]
    service, _ = fixture(status={**status, "corpus_state": "changed"})
    assert check(service, **LIMITS, require_retrieval=True)["ready"]
    result = check(service, **LIMITS, require_current_index=True)
    assert not result["ready"] and result["reasons"] == ["HEALTH_INDEX_NOT_CURRENT"]
    service, _ = fixture()
    result = check(service, **LIMITS, require_current_index=True)
    assert result["reasons"] == ["HEALTH_RETRIEVAL_UNAVAILABLE"]


def test_optional_profiles_distinguish_degradation_from_operator_policy():
    service, _ = fixture(sources={"unmatched_attempts": 1})
    result = check(service, **LIMITS, profile_states=True)
    assert result["format"] == 2 and result["ready"] and not result["reasons"]
    assert result["profiles"] == {
        "acquisition": "degraded",
        "jobs": "ready",
        "retrieval": "unconfigured",
    }
    assert result["facts"]["coverage_state"] == "unavailable"
    assert result["facts"]["indexed_documents"] is None
    assert "private" not in json.dumps(result)
    result = check(service, **LIMITS, require_complete_index=True)
    assert result["format"] == 2 and not result["ready"]
    assert result["thresholds"]["require_current_index"]
    assert result["thresholds"]["require_retrieval"]
    assert result["reasons"] == ["HEALTH_RETRIEVAL_UNAVAILABLE"]


def test_unknown_schema_skips_source_aggregates_and_reports_no_ready_components():
    service, calls = fixture(status={"schema_version": SCHEMA_VERSION - 1})
    result = check(service, **LIMITS, profile_states=True)
    assert not calls and not result["ready"]
    assert result["reasons"] == ["HEALTH_SCHEMA_MISMATCH"]
    assert result["facts"]["schema_version"] == SCHEMA_VERSION - 1
    assert set(result["profiles"].values()) == {"unavailable"}


def test_strict_coverage_refuses_empty_or_untrustworthy_counts():
    status = {
        "retrieval": "hybrid-exact",
        "retrieval_state": "ready",
        "corpus_state": "current",
        "active_documents": 0,
        "indexed_documents": 0,
        "excluded_documents": 0,
    }
    service, _ = fixture(status=status)
    result = check(service, **LIMITS, require_complete_index=True)
    assert result["facts"]["coverage_state"] == "empty"
    assert not result["ready"] and result["reasons"] == ["HEALTH_INDEX_INCOMPLETE"]
    for changes in (
        {"indexed_documents": False},
        {"active_documents": 1001, "indexed_documents": 1001},
        {"active_documents": 1, "indexed_documents": 1, "excluded_documents": 1},
        {"excluded_documents": None},
        {"corpus_state": "changed"},
    ):
        service, _ = fixture(status={**status, **changes})
        result = check(service, **LIMITS, require_complete_index=True)
        assert not result["ready"] and result["reasons"] == ["HEALTH_INVALID_STATUS"]
        assert result["facts"]["coverage_state"] == "unavailable"


@pytest.mark.parametrize(
    "sources",
    [
        {"attempted_sources": "private-canary"},
        {"fresh_sources": 2},
        {"attempted_sources": 0, "unmatched_attempts": 1},
        {"partial_sources": 1},
        {"retained_after_error_sources": 1, "error_sources": 1},
    ],
)
def test_profile_counts_fail_closed_without_echoing_malformed_values(sources):
    service, _ = fixture(sources=sources)
    result = check(service, **LIMITS, profile_states=True)
    assert not result["ready"] and result["reasons"] == ["HEALTH_INVALID_STATUS"]
    assert set(result["profiles"].values()) == {"unavailable"}
    assert result["facts"]["attempted_sources"] is None and "canary" not in json.dumps(result)


@pytest.mark.parametrize(
    "status,sources",
    [
        ({"schema_version": True}, {}),
        ({"ready_jobs": -1}, {}),
        ({"running_jobs": "0"}, {}),
        ({"failed_jobs": 0.0}, {}),
        ({"retrieval": "private-canary"}, {}),
        ({"retrieval": "hybrid-exact", "retrieval_state": "private-canary"}, {}),
        ({"corpus_state": "current"}, {}),
        (
            {
                "retrieval": "hybrid-exact",
                "retrieval_state": "ready",
                "corpus_state": "private-canary",
            },
            {},
        ),
        ({"retrieval": "hybrid-exact", "retrieval_state": "ready", "excluded_documents": True}, {}),
        ({}, {"sources": True}),
        ({}, {"enabled_sources": 3}),
        ({}, {"stale_sources": 2}),
    ],
)
def test_malformed_status_never_reports_ready_or_echoes_backend_values(status, sources):
    service, _ = fixture(status=status, sources=sources)
    result = check(service, **LIMITS)
    assert not result["ready"] and result["reasons"] == ["HEALTH_INVALID_STATUS"]
    assert "canary" not in json.dumps(result)


@pytest.mark.parametrize("value", [None, [], "private-health-canary", {}])
@pytest.mark.parametrize("phase", ["status", "sources"])
def test_missing_or_non_object_status_is_a_fixed_failure(value, phase):
    service, _ = fixture()
    if phase == "status":
        service.status = lambda: value
    else:
        service.db.connect = lambda: nullcontext(
            SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: value))
        )
    result = check(service, **LIMITS)
    assert not result["ready"] and result["reasons"] == ["HEALTH_INVALID_STATUS"]
    assert "canary" not in json.dumps(result)


@pytest.mark.parametrize(
    "changes",
    [
        {"max_source_age_seconds": 0},
        {"max_source_age_seconds": -1},
        {"max_source_age_seconds": 31536001},
        {"max_source_age_seconds": True},
        {"max_pending_jobs": -1},
        {"max_pending_jobs": 1000001},
        {"max_pending_jobs": 0.0},
        {"max_failed_jobs": -1},
        {"max_failed_jobs": False},
        {"require_retrieval": 1},
        {"require_current_index": 1},
        {"profile_states": 1},
        {"require_complete_index": 1},
    ],
)
def test_threshold_configuration_fails_before_any_backend_access(changes):
    with pytest.raises(WorkbenchError, match="^INVALID_HEALTH_THRESHOLDS$"):
        check(None, **{**LIMITS, **changes})


@pytest.mark.parametrize("phase", ["status", "sources"])
def test_unavailable_backend_errors_are_fixed_and_private(phase):
    service, _ = fixture()

    def fail(*args):
        raise RuntimeError("private-host.invalid /private/canary")

    if phase == "status":
        service.status = fail
    else:
        service.db.connect = fail
    result = check(service, **LIMITS)
    assert not result["ready"] and result["reasons"] == ["HEALTH_UNAVAILABLE"]
    assert "private" not in json.dumps(result)


@pytest.mark.integration
def test_native_reader_aggregates_disabled_sources_freshness_and_job_thresholds(
    databases, tmp_path
):
    writer, reader, _ = databases
    service = ReadService(
        reader, EvidenceStore(tmp_path / "absent-read-only-store", read_only=True)
    )
    assert check(service, **LIMITS)["reasons"] == ["HEALTH_UNCONFIGURED"]
    with writer.connect() as conn:
        conn.execute("""INSERT INTO ow.sources(source_id,enabled,last_success,freshness_seconds)
            VALUES ('synthetic-fresh',true,clock_timestamp()-interval '10 seconds',60),
              ('synthetic-disabled',false,NULL,60)""")
    result = check(service, **LIMITS)
    assert result["ready"] and result["facts"]["sources"] == 2
    assert result["facts"]["enabled_sources"] == 1
    writer.enqueue("synthetic-health", "synthetic-health", {})
    result = check(service, **{**LIMITS, "max_pending_jobs": 0})
    assert result["reasons"] == ["HEALTH_PENDING_JOBS_EXCEEDED"]
    with writer.connect() as conn:
        conn.execute("UPDATE ow.jobs SET status='failed'")
        conn.execute("""UPDATE ow.sources SET last_success=clock_timestamp()-interval '2 minutes',
            last_error='private-health-canary' WHERE enabled""")
    result = check(service, **LIMITS)
    assert result["reasons"] == [
        "HEALTH_SOURCE_ERROR",
        "HEALTH_FAILED_JOBS_EXCEEDED",
    ]
    assert "canary" not in json.dumps(result)
    with writer.connect() as conn:
        conn.execute("UPDATE ow.sources SET last_error=NULL WHERE enabled")
    # Once not masked by an error, the source view's 60-second stale state
    # also applies when the explicit max is 300.
    assert "HEALTH_SOURCE_STALE" in check(service, **LIMITS)["reasons"]
    with writer.connect() as conn:
        conn.execute("""UPDATE ow.sources SET last_success=clock_timestamp()-interval '6 minutes',
            freshness_seconds=86400,last_error=NULL WHERE enabled""")
    assert "HEALTH_SOURCE_STALE" in check(service, **LIMITS)["reasons"]
    with writer.connect() as conn:
        conn.execute("UPDATE ow.sources SET enabled=false")
    assert check(service, **{**LIMITS, "max_failed_jobs": 1})["reasons"] == ["HEALTH_UNCONFIGURED"]


@pytest.mark.integration
def test_source_attempts_retained_success_partial_and_recovery(databases, tmp_path):
    writer, reader, _ = databases
    service = ReadService(reader, EvidenceStore(tmp_path, read_only=True))

    def sample():
        return check(service, **LIMITS, profile_states=True)

    assert sample()["profiles"]["acquisition"] == "unconfigured"
    with writer.connect() as conn:
        conn.execute("""INSERT INTO ow.sources(source_id, enabled, last_attempt, last_error)
            VALUES ('new', true, NULL, NULL),
                   ('disabled', false, clock_timestamp(), 'API_PARTIAL')""")
    # A source that no collector has attempted has nothing to observe.
    manual = sample()
    assert manual["profiles"]["acquisition"] == "manual" and manual["ready"]
    assert manual["facts"]["uncollected_sources"] == 1
    assert manual["facts"]["unobserved_sources"] == 0
    with writer.connect() as conn:
        conn.execute("UPDATE ow.sources SET last_attempt=clock_timestamp() WHERE enabled")
    assert sample()["profiles"]["acquisition"] == "unobserved"
    assert sample()["reasons"] == ["HEALTH_SOURCE_UNOBSERVED"]
    with writer.connect() as conn:
        conn.execute("""UPDATE ow.sources SET last_attempt=clock_timestamp(),
            last_error='private-canary' WHERE enabled""")
    failed = sample()
    assert failed["profiles"]["acquisition"] == "unavailable"
    assert failed["facts"]["attempted_sources"] == 1
    assert failed["facts"]["successful_sources"] == failed["facts"]["partial_sources"] == 0
    assert "canary" not in json.dumps(failed)
    with writer.connect() as conn:
        conn.execute("""UPDATE ow.sources SET last_success=clock_timestamp()-interval '10 seconds',
            last_error='API_PARTIAL' WHERE enabled""")
    partial = sample()
    assert partial["profiles"]["acquisition"] == "degraded"
    assert partial["reasons"] == ["HEALTH_SOURCE_ERROR"]
    facts = partial["facts"]
    assert facts["partial_sources"] == facts["retained_after_error_sources"] == 1
    assert facts["unmatched_attempts"] == facts["successful_sources"] == 1
    assert facts["fresh_sources"] == 0
    with writer.connect() as conn:
        conn.execute("UPDATE ow.sources SET last_success=clock_timestamp(),last_error=NULL")
    writer.enqueue("synthetic-profile", "synthetic-profile", {})
    result = check(service, **{**LIMITS, "max_pending_jobs": 0}, profile_states=True)
    assert result["profiles"]["acquisition"] == "ready"
    assert result["facts"]["fresh_sources"] == 1 and result["facts"]["unmatched_attempts"] == 0
    assert result["profiles"]["jobs"] == "degraded"
    assert result["facts"]["ready_jobs"] == 1 and result["facts"]["running_jobs"] == 0
    assert result["reasons"] == ["HEALTH_PENDING_JOBS_EXCEEDED"]


@pytest.mark.integration
def test_profile_cli_reports_reader_startup_failure_and_recovery(databases, tmp_path):
    writer, _, roles = databases
    with writer.connect() as conn:
        conn.execute("""INSERT INTO ow.sources(source_id, enabled, last_attempt, last_success)
            VALUES ('private-canary', true, statement_timestamp(), statement_timestamp())""")
    root = tmp_path / "private-canary"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OW_", "PG"))}

    def probe(dsn, option="--profile-states"):
        process = subprocess.run(
            [
                Path(sys.executable).with_name("osint-workbench"),
                "health",
                "--max-source-age-seconds",
                "300",
                "--max-pending-jobs",
                "2",
                "--max-failed-jobs",
                "0",
                option,
            ],
            env={**env, "OW_READER_DSN": dsn, "OW_EVIDENCE_ROOT": str(root)},
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert not process.stderr
        assert not any(private in process.stdout for private in ("canary", dsn))
        assert not root.exists()
        return process.returncode, json.loads(process.stdout)

    # Missing local socket, then reachable PostgreSQL with the wrong authority.
    for dsn in (f"host={root} dbname=ow_test", roles["writer"]):
        code, result = probe(dsn)
        assert code == 1 and result["format"] == 2 and not result["ready"]
        assert result["reasons"] == ["HEALTH_UNAVAILABLE"]
        assert set(result["profiles"].values()) == {"unavailable"}
        assert result["facts"]["attempted_sources"] is None
    code, result = probe(roles["reader"])
    assert code == 0 and result["ready"] and result["profiles"]["acquisition"] == "ready"
    code, result = probe(roles["reader"], "--require-complete-index")
    assert code == 1 and result["reasons"] == ["HEALTH_RETRIEVAL_UNAVAILABLE"]
