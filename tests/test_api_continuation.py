"""Scheduling-independent continuation, with native progress fixtures marked explicitly."""

import copy

import psycopg
import pytest

from osint_workbench import api_acquisition
from osint_workbench.api_acquisition import ApiSource, _continuation_identity
from osint_workbench.database import Database
from osint_workbench.errors import SourceHTTPError, WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from tests.test_api_acquisition import body, configured, make_due, state
from tests.test_api_transport import source
from tests.test_oauth import client


def test_scheduling_changes_preserve_identity_without_changing_serialization():
    original = source()
    legacy = original.model_dump_json()
    changed = original.model_copy(update={"poll_seconds": 60, "freshness_seconds": 120})
    assert _continuation_identity(changed) == _continuation_identity(original)
    assert changed.model_dump_json() != legacy
    assert original.model_dump_json() == legacy
    assert _continuation_identity(original) != digest(legacy.encode())


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_id", "other-fixture"),
        ("endpoint", "https://other.fixture.invalid/records"),
        ("adapter", "cisa-kev/1"),
        ("enabled", False),
        (
            "auth",
            {
                "kind": "api-key",
                "header": "apiKey",
                "context": "fixture",
                "credential": {"kind": "file", "path": "/synthetic/token"},
            },
        ),
    ],
)
def test_non_scheduling_source_fields_remain_part_of_identity(field, value):
    original = source()
    changed = ApiSource.model_validate_json(original.model_dump_json())
    values = changed.model_dump(mode="json")
    values[field] = value
    changed = ApiSource.model_validate(values)
    assert _continuation_identity(changed) != _continuation_identity(original)


@pytest.mark.parametrize(
    "field,value",
    [
        ("context", "other-account"),
        ("credential", {"kind": "file", "path": "/synthetic/other-token"}),
        ("oauth", {**client().model_dump(), "scopes": ["other:read"]}),
    ],
)
def test_authentication_scope_reference_and_oauth_fields_remain_bound(field, value):
    from osint_workbench.api_acquisition import ApiAuth
    from osint_workbench.credentials import CredentialRef

    original = source(
        auth=ApiAuth(
            kind="oauth-client-credentials",
            context="fixture",
            credential=CredentialRef(kind="file", path="/synthetic/token"),
            oauth=client(),
        )
    )
    values = copy.deepcopy(original.model_dump(mode="json"))
    values["auth"][field] = value
    changed = ApiSource.model_validate(values)
    assert _continuation_identity(changed) != _continuation_identity(original)


def _forbidden(*args):
    raise AssertionError("a not-due tick must not dispatch or resolve credentials")


def _legacy_state(roles, configuration):
    legacy = digest(configuration.model_dump_json().encode())
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "UPDATE ow.collection_state SET resource_sha256=%s,api_profile_sha256=%s,"
            "etag='legacy-validator',last_modified='Sat, 17 Oct 2026 10:00:00 GMT' "
            "WHERE source_id=%s",
            (legacy, legacy, configuration.source_id),
        )
        conn.execute("UPDATE ow.sources SET last_success=clock_timestamp()-interval '1 day'")
    return legacy


@pytest.mark.integration
def test_native_partial_cursor_survives_interval_change_and_next_due_tick(
    databases, tmp_path, monkeypatch
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = source()
    requests = []

    def page(_source, cursor, _secret, _deadline):
        requests.append(cursor)
        return body("first", "next") if cursor is None else body("second")

    # Native SQL/CAS and the real disposable parser; TLS has separate transport tests.
    monkeypatch.setattr(api_acquisition, "_page", page)
    assert api_acquisition.collect_api(configuration, collector, store)["status"] == "partial"
    before = state(roles)[0]
    changed = configuration.model_copy(update={"poll_seconds": 60, "freshness_seconds": 120})
    with monkeypatch.context() as patch:
        patch.setattr(api_acquisition, "_page", _forbidden)
        patch.setattr(api_acquisition, "resolve_credential", _forbidden)
        assert api_acquisition.collect_api(changed, collector, store)["status"] == "not_due"
    assert state(roles)[0] == before
    make_due(roles)
    assert api_acquisition.collect_api(changed, collector, store)["status"] == "success"
    progress, _, heads = state(roles)
    assert requests == [None, "next"] and heads == 2
    assert progress["api_page"] == 0 and progress["api_cursor"] is None
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute("SELECT freshness_seconds FROM ow.sources").fetchone() == (120,)
        assert conn.execute(
            "SELECT next_attempt>clock_timestamp()+interval '30 seconds' AND "
            "next_attempt<=clock_timestamp()+interval '60 seconds' FROM ow.collection_state"
        ).fetchone() == (True,)


@pytest.mark.integration
def test_native_interval_edit_preserves_retry_after_and_prevents_dispatch(
    databases, tmp_path, monkeypatch
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = configured(tmp_path)
    monkeypatch.setattr(api_acquisition, "_page", lambda *args: body("first", "next"))
    api_acquisition.collect_api(configuration, collector, store)
    make_due(roles)

    def backoff(*args):
        raise SourceHTTPError(retry_after_seconds=3600)

    monkeypatch.setattr(api_acquisition, "_page", backoff)
    with pytest.raises(WorkbenchError, match="SOURCE_HTTP_ERROR"):
        api_acquisition.collect_api(configuration, collector, store)
    before, source_before, _ = state(roles)
    with psycopg.connect(roles["admin"]) as conn:
        count = conn.execute("SELECT count(*) FROM ow.collection_runs").fetchone()[0]
        assert conn.execute(
            "SELECT next_attempt>clock_timestamp()+interval '59 minutes' FROM ow.collection_state"
        ).fetchone() == (True,)
    monkeypatch.setattr(api_acquisition, "_page", _forbidden)
    monkeypatch.setattr(api_acquisition, "resolve_credential", _forbidden)
    changed = configuration.model_copy(update={"poll_seconds": 60, "freshness_seconds": 120})
    assert api_acquisition.collect_api(changed, collector, store)["status"] == "not_due"
    after, source_after, _ = state(roles)
    assert after == before and source_after == source_before
    assert after["api_cursor"] == "next" and after["failures"] == 1
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute("SELECT count(*) FROM ow.collection_runs").fetchone() == (count,)


@pytest.mark.integration
def test_native_unchanged_legacy_not_due_tick_requalifies_only_both_hashes(
    databases, tmp_path, monkeypatch
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = source()
    monkeypatch.setattr(api_acquisition, "_page", lambda *args: body("first", "next"))
    api_acquisition.collect_api(configuration, collector, store)
    _legacy_state(roles, configuration)
    before, source_before, _ = state(roles)
    monkeypatch.setattr(api_acquisition, "_page", _forbidden)
    monkeypatch.setattr(api_acquisition, "resolve_credential", _forbidden)
    assert api_acquisition.collect_api(configuration, collector, store)["status"] == "not_due"
    after, source_after, _ = state(roles)
    expected = {
        **before,
        "resource_sha256": _continuation_identity(configuration),
        "api_profile_sha256": _continuation_identity(configuration),
    }
    assert after == expected and source_after == source_before
    changed = configuration.model_copy(update={"poll_seconds": 60, "freshness_seconds": 120})
    assert api_acquisition.collect_api(changed, collector, store)["status"] == "not_due"
    assert state(roles)[0] == expected


@pytest.mark.integration
def test_native_unchanged_legacy_due_tick_resumes_cursor(databases, tmp_path, monkeypatch):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = source()
    requests = []

    def page(_source, cursor, _secret, _deadline):
        requests.append(cursor)
        return body("first", "next") if cursor is None else body("second", "later")

    monkeypatch.setattr(api_acquisition, "_page", page)
    api_acquisition.collect_api(configuration, collector, store)
    _legacy_state(roles, configuration)
    make_due(roles)
    assert api_acquisition.collect_api(configuration, collector, store)["status"] == "partial"
    progress, source_state, heads = state(roles)
    assert requests == [None, "next"] and heads == 2
    assert progress["api_cursor"] == "later" and progress["api_page"] == 2
    assert progress["api_seen_cursors"] == [digest(b"next"), digest(b"later")]
    assert progress["etag"] == "legacy-validator"
    assert source_state["last_success"] is not None
    assert (
        progress["resource_sha256"]
        == progress["api_profile_sha256"]
        == _continuation_identity(configuration)
    )


@pytest.mark.integration
def test_native_disabled_legacy_state_waits_for_reenable_before_requalification(
    databases, tmp_path, monkeypatch
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = source()
    monkeypatch.setattr(api_acquisition, "_page", lambda *args: body("first", "next"))
    api_acquisition.collect_api(configuration, collector, store)
    _legacy_state(roles, configuration)
    before = state(roles)[0]
    monkeypatch.setattr(api_acquisition, "_page", _forbidden)
    monkeypatch.setattr(api_acquisition, "resolve_credential", _forbidden)
    assert (
        api_acquisition.collect_api(
            configuration.model_copy(update={"enabled": False}), collector, store
        )["status"]
        == "disabled"
    )
    assert state(roles)[0] == before
    assert api_acquisition.collect_api(configuration, collector, store)["status"] == "not_due"
    assert state(roles)[0] == {
        **before,
        "resource_sha256": _continuation_identity(configuration),
        "api_profile_sha256": _continuation_identity(configuration),
    }


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "mixed-new-legacy",
        "mixed-legacy-new",
        "unknown",
        "missing-profile",
        "interval-edited-first",
        "explicit-restart",
    ],
)
def test_native_unqualified_legacy_or_explicit_restart_resets_conservatively(
    databases, tmp_path, monkeypatch, case
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = source()
    requests = []

    def page(_source, cursor, _secret, _deadline):
        requests.append(cursor)
        return body("first", "old") if len(requests) == 1 else body("second", "fresh")

    monkeypatch.setattr(api_acquisition, "_page", page)
    api_acquisition.collect_api(configuration, collector, store)
    legacy = _legacy_state(roles, configuration)
    stable = _continuation_identity(configuration)
    values = {
        "mixed-new-legacy": (stable, legacy),
        "mixed-legacy-new": (legacy, stable),
        "unknown": (digest(b"unrecognized-profile"), digest(b"unrecognized-profile")),
        "missing-profile": (legacy, None),
    }
    if case in values:
        with psycopg.connect(roles["admin"]) as conn:
            conn.execute(
                "UPDATE ow.collection_state SET resource_sha256=%s,api_profile_sha256=%s",
                values[case],
            )
    changed = (
        configuration.model_copy(update={"poll_seconds": 60})
        if case == "interval-edited-first"
        else configuration
    )
    api_acquisition.collect_api(changed, collector, store, restart=case == "explicit-restart")
    progress, source_state, heads = state(roles)
    assert requests == [None, None] and heads == 2
    assert progress["api_cursor"] == "fresh" and progress["api_page"] == 1
    assert progress["api_seen_cursors"] == [digest(b"fresh")]
    assert (
        progress["resource_sha256"]
        == progress["api_profile_sha256"]
        == _continuation_identity(changed)
    )
    assert progress["etag"] is progress["last_modified"] is None
    assert source_state["last_success"] is None


@pytest.mark.integration
@pytest.mark.parametrize("field", ["endpoint", "auth-context"])
def test_native_real_endpoint_or_auth_scope_changes_still_reset(
    databases, tmp_path, monkeypatch, field
):
    _, _, roles = databases
    collector, store = Database(roles["collector"]), EvidenceStore(tmp_path / "objects")
    configuration = configured(tmp_path)
    requests = []

    def page(_source, cursor, _secret, _deadline):
        requests.append(cursor)
        return body("first", "old") if len(requests) == 1 else body("second", "fresh")

    monkeypatch.setattr(api_acquisition, "_page", page)
    api_acquisition.collect_api(configuration, collector, store)
    changed = (
        configuration.model_copy(update={"endpoint": "https://other.fixture.invalid/records"})
        if field == "endpoint"
        else configuration.model_copy(
            update={"auth": configuration.auth.model_copy(update={"context": "other-account"})}
        )
    )
    api_acquisition.collect_api(changed, collector, store)
    progress, _, _ = state(roles)
    assert requests == [None, None]
    assert progress["api_cursor"] == "fresh" and progress["api_page"] == 1
