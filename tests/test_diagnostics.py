import concurrent.futures
import contextlib
import json
import os
import subprocess
import sys
import time
from contextlib import nullcontext
from types import SimpleNamespace

import psycopg
import pytest

from osint_workbench import diagnostics, garbage_collection, lifecycle, record_purge, recovery
from osint_workbench.contracts import DocumentInput
from osint_workbench.database import SCHEMA_VERSION, Database
from osint_workbench.evidence import MAX_STORE_OBJECTS, EvidenceStore
from osint_workbench.vector_index import VectorIndex
from osint_workbench.worker import run_once
from tests.test_recovery import _fixture, isolated, legacy_bundle


def test_offline_cli_never_opens_configured_application_files(tmp_path):
    # A FIFO would hang an accidental manifest read; an invalid DSN would fail a probe.
    fifo = tmp_path / "private-canary"
    os.mkfifo(fifo)
    env = {k: v for k, v in os.environ.items() if not k.startswith("OW_")}
    env.update({key: str(fifo) for key in diagnostics._CONFIGURATION})
    result = subprocess.run(
        [sys.executable, "-m", "osint_workbench.cli", "diagnose"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0 and result.stderr == ""
    value = json.loads(result.stdout)
    assert value["reader"]["state"] == "not_checked"
    assert all(value["configuration_present"].values())
    assert "private-canary" not in result.stdout and str(tmp_path) not in result.stdout


@pytest.mark.parametrize(
    "version,state",
    [(SCHEMA_VERSION, "compatible"), (0, "schema_mismatch"), (True, "invalid_status")],
)
def test_reader_authority_precedes_fixed_schema_projection(monkeypatch, version, state):
    calls = []
    monkeypatch.setenv("OW_READER_DSN", "private-canary")

    def validate(*, connection):
        assert connection is conn
        calls.append("authority")

    def execute(query):
        if query == "SELECT version FROM ow.schema_status":
            assert calls == ["authority"]
            calls.append("schema")
            return SimpleNamespace(fetchone=lambda: {"version": version, "private": "canary"})
        assert query == "SELECT extversion FROM pg_extension WHERE extname='vector'"
        assert calls == ["authority", "schema"]
        calls.append("versions")
        return SimpleNamespace(fetchone=lambda: None)

    conn = SimpleNamespace(execute=execute, info=SimpleNamespace(server_version=180007))
    connections = []

    def connect():
        connections.append(conn)
        assert len(connections) == 1
        return nullcontext(conn)

    monkeypatch.setattr(
        diagnostics,
        "Database",
        lambda _: SimpleNamespace(validate_reader=validate, connect=connect),
    )
    result = diagnostics.diagnose(check_reader=True)
    assert result["reader"]["state"] == state
    assert calls == ["authority", "schema"] + (["versions"] if state == "compatible" else [])
    assert connections == [conn]
    assert "canary" not in json.dumps(result)


def test_denied_authority_stops_before_schema_and_sanitizes_exception(monkeypatch):
    monkeypatch.setenv("OW_READER_DSN", "private-canary")

    calls = []

    def denied(*, connection):
        calls.append("authority")
        raise RuntimeError("private-canary")

    monkeypatch.setattr(
        diagnostics,
        "Database",
        lambda _: SimpleNamespace(validate_reader=denied, connect=lambda: nullcontext(object())),
    )
    result = diagnostics.diagnose(check_reader=True)
    assert result["reader"]["state"] == "unavailable_or_unsafe"
    assert result["reader"]["observed_schema_version"] is None
    assert "canary" not in json.dumps(result)
    assert calls == ["authority"]


@pytest.mark.parametrize(
    "postgres,vector,pg_state,vector_state,state",
    [
        (180007, None, "compatible", "not_installed", "compatible"),
        (180007, "0.8.2", "compatible", "compatible", "compatible"),
        (180008, "1.0.0", "compatible", "compatible", "compatible"),
        (180006, "0.8.2", "below_minimum", "compatible", "runtime_mismatch"),
        (180007, "0.8.1", "compatible", "below_minimum", "runtime_mismatch"),
        (170009, None, "unsupported_major", "not_installed", "runtime_mismatch"),
        (190000, None, "unsupported_major", "not_installed", "runtime_mismatch"),
        (90624, None, "unsupported_major", "not_installed", "runtime_mismatch"),
        (True, None, "invalid_status", "not_installed", "runtime_mismatch"),
        ("private-canary", None, "invalid_status", "not_installed", "runtime_mismatch"),
        (180007, "0.8.2+private-canary", "compatible", "invalid_status", "runtime_mismatch"),
        (180007, "00.8.2", "compatible", "invalid_status", "runtime_mismatch"),
    ],
)
def test_cli_reader_version_policy_and_sanitized_catalogue(
    monkeypatch, capsys, postgres, vector, pg_state, vector_state, state
):
    from osint_workbench.cli import main

    monkeypatch.setenv("OW_READER_DSN", "private-canary")
    monkeypatch.setattr(sys, "argv", ["osint-workbench", "diagnose", "--check-reader"])
    calls = []

    def validate(*, connection):
        assert connection is conn
        calls.append("authority")

    def execute(query):
        assert calls and calls[0] == "authority"
        calls.append(query)
        if query == "SELECT version FROM ow.schema_status":
            return SimpleNamespace(fetchone=lambda: {"version": SCHEMA_VERSION})
        assert query == "SELECT extversion FROM pg_extension WHERE extname='vector'"
        return SimpleNamespace(fetchone=lambda: None if vector is None else {"extversion": vector})

    conn = SimpleNamespace(execute=execute, info=SimpleNamespace(server_version=postgres))
    monkeypatch.setattr(
        diagnostics,
        "Database",
        lambda _: SimpleNamespace(validate_reader=validate, connect=lambda: nullcontext(conn)),
    )
    if state == "compatible":
        main()
    else:
        with pytest.raises(SystemExit) as error:
            main()
        assert error.value.code == 1
    output = capsys.readouterr()
    assert output.err == "" and "private-canary" not in output.out
    reader = json.loads(output.out)["reader"]
    assert reader["state"] == state
    assert reader["versions"]["postgresql"]["state"] == pg_state
    assert reader["versions"]["pgvector"]["state"] == vector_state
    if pg_state == "invalid_status":
        assert reader["versions"]["postgresql"]["version"] is None
    if vector_state == "invalid_status":
        assert reader["versions"]["pgvector"]["version"] is None
    assert len(calls) == 3  # Authority, schema and the one read-only catalogue query.


def test_explicit_reader_check_fails_when_unconfigured(monkeypatch, capsys):
    from osint_workbench.cli import main

    monkeypatch.delenv("OW_READER_DSN", raising=False)
    monkeypatch.setattr(sys, "argv", ["osint-workbench", "diagnose", "--check-reader"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out)["reader"]["state"] == "not_configured"


def test_unknown_os_metadata_is_not_echoed_or_qualified(monkeypatch):
    monkeypatch.setattr(
        diagnostics.platform,
        "freedesktop_os_release",
        lambda: {"ID": "ubuntu", "VERSION_ID": "private-canary"},
    )
    value = diagnostics.diagnose()
    assert not value["runtime"]["matches_required_profile"]
    assert "canary" not in json.dumps(value)


@pytest.mark.integration
def test_native_reader_and_writer_authority(databases, monkeypatch):
    _, _, roles = databases
    monkeypatch.setenv("OW_READER_DSN", roles["reader"])
    assert diagnostics.diagnose(check_reader=True)["reader"]["state"] == "compatible"
    monkeypatch.setenv("OW_READER_DSN", roles["writer"])
    assert diagnostics.diagnose(check_reader=True)["reader"]["state"] == "unavailable_or_unsafe"


@pytest.mark.integration
def test_installed_reader_diagnosis_reports_actual_server_and_extension_versions(databases):
    _, reader, roles = databases
    with reader.connect() as conn:
        version = conn.info.server_version
        vector = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname='vector'"
        ).fetchone()
    assert version // 10000 == 18 and version >= 180007
    result = subprocess.run(
        [sys.executable, "-I", "-m", "osint_workbench.cli", "diagnose", "--check-reader"],
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("OW_")},
            "OW_READER_DSN": roles["reader"],
        },
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0 and result.stderr == ""
    observed = json.loads(result.stdout)["reader"]
    assert observed["state"] == "compatible"
    assert observed["versions"]["postgresql"]["version"] == f"18.{version % 10000}"
    assert observed["versions"]["pgvector"]["version"] == (vector["extversion"] if vector else None)
    assert roles["reader"] not in result.stdout


def _capacity_fixture(writer, roles, store, encoder):
    """Every kind of row that the report counts, one of them retired and held."""
    document, *_ = _fixture(writer, store, roles)  # chunk, assertion, briefing, jobs
    retired = writer.ingest(
        DocumentInput(
            source_id="fixture", external_id="two", title="t", text="vulnerability patch"
        ),
        b"second raw",
        store,
    )
    run_once(writer, store)
    writer.ingest(
        DocumentInput(source_id="fixture", external_id="zero", title="t", text="\u2060"),
        b"third raw",
        store,
    )
    if os.environ.get("OW_TEST_RETRIEVAL") == "1":
        index = VectorIndex(writer, encoder)
        index.activate(index.build(store)["generation_id"])
    for number, (action, extra) in enumerate((("retire", {}), ("hold", {"hold_id": "h"}))):
        lifecycle.apply(
            Database(roles["lifecycle"]),
            lifecycle.Change(
                action=action,
                document_id=retired,
                operation_id=f"capacity-{number}",
                actor="fixture-reviewer",
                rationale="Synthetic",
                **extra,
            ),
        )
    return document, retired


@pytest.mark.integration
def test_capacity_bounds_match_a_checkpoint_of_the_same_data(
    databases, tmp_path, monkeypatch, encoder_bundle
):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "private-canary")
    _, retired = _capacity_fixture(writer, roles, store, encoder_bundle)
    exact = recovery.checkpoint(Database(roles["admin"]), store, tmp_path / "exact.owcp")
    tables = legacy_bundle(tmp_path / "exact.owcp")["payload"]["tables"]
    monkeypatch.setenv("OW_READER_DSN", roles["reader"])
    monkeypatch.setenv("OW_EVIDENCE_ROOT", str(store.root))
    monkeypatch.setenv("OW_EVIDENCE_MAX_BYTES", "1000000")
    result = diagnostics.diagnose(check_capacity=True)
    assert result["missing_counts"] == []
    capacity = result["capacity"]
    assert result["reader"]["state"] == "compatible"
    assert "canary" not in json.dumps(result)

    hidden = {r["document_id"] for r in tables["documents"] if r["document_id"] == retired}
    visible = [r for r in tables["documents"] if r["document_id"] not in hidden]

    def readable(name):
        return [r for r in tables.get(name, []) if r.get("document_id") not in hidden]

    retrieval = os.environ.get("OW_TEST_RETRIEVAL") == "1"
    for name in ("chunks", "assertions", "jobs", "lifecycle_holds", "lifecycle_tombstones"):
        assert tables[name], name
    if retrieval:
        assert readable("retrieval_vectors") and readable("retrieval_exclusions")
    counted = sum(
        len(tables[name])
        for name in ("documents", "snapshots", "sources", "chunks", *lifecycle.POLICY_TABLES)
    )
    counted += sum(job["status"] != "succeeded" for job in tables["jobs"])
    counted += len(visible) + len(readable("assertions")) + len(tables["lifecycle_control"])
    if retrieval:
        counted += sum(
            len(readable(name))
            for name in (
                "embedding_spaces",
                "retrieval_generations",
                "retrieval_active",
                "retrieval_members",
                "retrieval_vectors",
                "retrieval_exclusions",
            )
        )
    rows = capacity["checkpoint_rows"]
    assert rows["used"] == "unknown" and rows["at_least"] == counted < exact["rows"]
    # The purge ceilings apply to one deletion, so dataset counts say nothing about them.
    for name, limit in (
        ("purge_rows", record_purge.MAX_ROWS),
        ("purge_metadata_bytes", record_purge.MAX_METADATA),
        ("purge_plan_bytes", record_purge.MAX_PLAN),
    ):
        assert capacity[name] == {
            "limit": limit,
            "used": "unknown",
            "at_least": "unknown",
            "at_most": "unknown",
        }
    text = sum(len(r["body"].encode()) for r in visible + readable("chunks"))
    assert capacity["policy_revision"] == {
        "limit": lifecycle.MAX_REVISION,
        "used": 2,
        "at_least": "unknown",
        "at_most": "unknown",
    }
    policy = sum(len(tables[name]) for name in lifecycle.POLICY_TABLES)
    assert capacity["policy_rows"]["at_least"] == policy

    objects = list(store.root.glob("??/*"))
    total = sum(item.stat().st_size for item in objects)
    assert capacity["evidence_objects"]["used"] == len(objects) == exact["objects"]
    assert capacity["evidence_bytes"] == {
        "limit": 1000000,
        "used": total,
        "at_least": total,
        "at_most": "unknown",
    }
    assert capacity["evidence_staging_files"]["used"] == 0
    assert capacity["gc_store_entries"]["used"] == len(objects) + len(list(store.root.glob("??")))
    named = {
        row[column]
        for row in tables["snapshots"]
        if row["snapshot_id"] in {r["snapshot_id"] for r in visible}
        for column in ("raw_sha256", "text_sha256")
    }
    assert capacity["gc_references"] == {
        "limit": garbage_collection.MAX_REFERENCES,
        "used": "unknown",
        "at_least": len(named),
        "at_most": "unknown",
    }
    size = sum((store.root / sha[:2] / sha).stat().st_size for sha in named)
    assert size < total
    file_bytes = capacity["checkpoint_file_bytes"]
    assert file_bytes["at_least"] == text + size < exact["usage"]["file_bytes"]["used"]
    assert capacity["gc_candidate_bytes"]["at_most"] == total
    assert file_bytes["used"] == "unknown"

    # Another login is refused before anything is counted; the store is still measured.
    monkeypatch.setenv("OW_READER_DSN", roles["writer"])
    refused = diagnostics.diagnose(check_capacity=True)
    assert refused["reader"]["state"] == "unavailable_or_unsafe"
    assert refused["capacity"]["checkpoint_rows"]["at_least"] == "unknown"
    assert refused["capacity"]["policy_revision"]["used"] == "unknown"
    assert refused["capacity"]["evidence_objects"]["used"] == len(objects)
    assert refused["missing_counts"] == list(diagnostics._COUNTS)


@pytest.mark.integration
def test_absent_retrieval_profile_is_no_missing_count(roles, monkeypatch):
    monkeypatch.delenv("OW_EVIDENCE_ROOT", raising=False)
    with isolated(roles, retrieval=False) as target:
        monkeypatch.setenv("OW_READER_DSN", target["reader"])
        report = diagnostics.diagnose(check_capacity=True)
    assert report["missing_counts"] == []
    assert report["capacity"]["checkpoint_rows"]["at_least"] == 1  # lifecycle_control


@pytest.mark.integration
def test_slow_or_failing_count_loses_only_itself_and_the_deadline_holds(databases, monkeypatch):
    writer, _, roles = databases
    monkeypatch.setenv("OW_READER_DSN", roles["reader"])
    monkeypatch.delenv("OW_EVIDENCE_ROOT", raising=False)
    monkeypatch.setattr(diagnostics, "_COUNT_MILLISECONDS", 200)

    def capacity():
        started = time.monotonic()
        value = diagnostics.diagnose(check_capacity=True)
        assert value["reader"]["state"] == "compatible"
        return value["capacity"], set(value["missing_counts"]), time.monotonic() - started

    # Each count that names a locked table waits, also through pipeline_status, whose
    # tables are locked together. The others do not wait.
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute("LOCK TABLE ow.assertions, ow.chunks IN ACCESS EXCLUSIVE MODE")
        blocked, missing, elapsed = capacity()
    status = {"sources", "jobs", "documents", "snapshots", "chunks"}
    assert missing == {*status, "assertions", "chunk_bytes"}
    assert blocked["policy_revision"]["used"] == 0
    assert blocked["checkpoint_rows"]["at_least"] == 1  # lifecycle_control alone
    assert blocked["checkpoint_file_bytes"]["at_least"] == 0  # the documents
    assert blocked["gc_references"]["at_least"] == 0
    assert elapsed < 3

    broken = dict(diagnostics._COUNTS, holds="SELECT 1/0 AS n")
    monkeypatch.setattr(diagnostics, "_COUNTS", broken)
    failed, missing, _ = capacity()
    assert missing == {"holds"}
    assert failed["policy_revision"]["used"] == 0 and failed["gc_references"]["at_least"] == 0

    slow = {name: "SELECT pg_sleep(10) AS n" for name in ("a", "b", "c", "d", "e")}
    monkeypatch.setattr(
        diagnostics, "_COUNTS", {"policy_revision": broken["policy_revision"], **slow, **broken}
    )
    monkeypatch.setattr(diagnostics, "_DATABASE_SECONDS", 0.3)
    skipped, missing, elapsed = capacity()
    assert missing == {*slow, *broken} - {"policy_revision"}
    assert skipped["policy_revision"]["used"] == 0
    assert skipped["gc_references"]["at_least"] == "unknown"  # not started any more
    assert elapsed < 1.5


@pytest.mark.integration
def test_hold_succeeds_while_a_report_counts(databases, tmp_path, monkeypatch):
    writer, _, roles = databases
    document = writer.ingest(
        DocumentInput(source_id="fixture", external_id="one", title="t", text="body"),
        b"raw",
        EvidenceStore(tmp_path / "objects"),
    )
    monkeypatch.setenv("OW_READER_DSN", roles["reader"])
    monkeypatch.delenv("OW_EVIDENCE_ROOT", raising=False)
    # Eight counts that run into their timeout, far longer together than a hold waits.
    monkeypatch.setattr(
        diagnostics, "_COUNTS", {str(i): "SELECT pg_sleep(30) AS n" for i in range(8)}
    )
    monkeypatch.setattr(diagnostics, "_DATABASE_SECONDS", 7.5)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        report = pool.submit(diagnostics.diagnose, check_capacity=True)
        with psycopg.connect(roles["admin"], autocommit=True) as conn:
            while not conn.execute(
                "SELECT 1 FROM pg_stat_activity WHERE datname=current_database() "
                "AND wait_event='PgSleep'"
            ).fetchone():
                time.sleep(0.02)
        started = time.monotonic()
        lifecycle.apply(
            Database(roles["lifecycle"]),
            lifecycle.Change(
                action="hold",
                document_id=document,
                operation_id="during-report",
                actor="fixture-reviewer",
                rationale="Synthetic",
                hold_id="h",
            ),
        )
        assert time.monotonic() - started < 3 and not report.done()
        report.result(timeout=30)


def test_store_names_follow_what_a_new_object_accepts(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    sha = store.put(b"abc")
    shard = store.root / sha[:2]
    staging = shard / (".staging-" + "0" * 32)
    staging.write_bytes(b"x" * 100)
    usage = diagnostics._store_usage(str(store.root))
    assert usage["complete"] and usage["staging"] == 1
    assert usage["sizes"] == {sha: 3} and usage["entries"] == 2
    entry = diagnostics._capacity(None, usage)["evidence_staging_files"]
    assert (entry["limit"], entry["used"]) == (0, 1)
    staging.unlink()
    for name in (".staging-0000", "f" * 64 if sha[:2] != "ff" else "0" * 64, sha + ".bak"):
        (shard / name).write_bytes(b"x")
        assert diagnostics._store_usage(str(store.root)) is None, name
        (shard / name).unlink()


def test_name_removed_during_a_scan_gives_lower_bounds(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    sha = store.put(b"abc")
    staging = store.root / sha[:2] / (".staging-" + "1" * 32)
    staging.write_bytes(b"x")
    real = os.scandir

    @contextlib.contextmanager
    def listed_then_removed(path):
        with real(path) as entries:
            found = list(entries)
        if any(e.name == staging.name for e in found):
            staging.unlink()  # after the listing, before the stat
        yield found

    monkeypatch.setattr(diagnostics.os, "scandir", listed_then_removed)
    usage = diagnostics._store_usage(str(store.root))
    assert not usage["complete"] and usage["sizes"] == {sha: 3} and usage["staging"] == 0
    capacity = diagnostics._capacity(None, usage)
    assert capacity["evidence_objects"] == {
        "limit": MAX_STORE_OBJECTS,
        "used": "unknown",
        "at_least": 1,
        "at_most": "unknown",
    }


def test_capacity_without_a_measurable_store_is_unknown(tmp_path, monkeypatch, capsys):
    from osint_workbench.cli import main

    monkeypatch.delenv("OW_READER_DSN", raising=False)
    monkeypatch.setenv("OW_EVIDENCE_ROOT", str(tmp_path / "private-canary"))
    monkeypatch.setattr(sys, "argv", ["osint-workbench", "diagnose", "--check-capacity"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    output = capsys.readouterr().out
    assert "canary" not in output
    value = json.loads(output)
    assert value["reader"]["state"] == "not_configured"
    for name, entry in value["capacity"].items():
        assert entry["used"] == entry["at_least"] == entry["at_most"] == "unknown", name
    assert value["missing_counts"] == list(diagnostics._COUNTS)
    assert value["capacity"]["checkpoint_rows"]["limit"] == recovery.MAX_ROWS


@pytest.mark.parametrize(
    "ubuntu,minor,machine,implementation,matches",
    [
        ("24.04", 12, "x86_64", "CPython", True),
        ("26.04", 14, "x86_64", "CPython", True),
        ("24.04", 12, "aarch64", "CPython", False),
        ("26.04", 14, "aarch64", "CPython", False),
        ("24.04", 13, "x86_64", "CPython", False),
        ("24.04", 12, "x86_64", "PyPy", False),
        ("24.04", 12, "private-canary", "CPython", False),
    ],
)
def test_required_profile_matches_only_supported_native_triples(
    monkeypatch, ubuntu, minor, machine, implementation, matches
):
    monkeypatch.setattr(
        diagnostics.platform,
        "freedesktop_os_release",
        lambda: {"ID": "ubuntu", "VERSION_ID": ubuntu},
    )
    monkeypatch.setattr(diagnostics.platform, "machine", lambda: machine)
    monkeypatch.setattr(diagnostics.platform, "python_implementation", lambda: implementation)
    monkeypatch.setattr(diagnostics.sys, "version_info", (3, minor, 0))
    monkeypatch.setattr(diagnostics.sysconfig, "get_config_var", lambda _: None)
    value = diagnostics.diagnose()
    assert value["runtime"]["matches_required_profile"] is matches
    assert "private-canary" not in json.dumps(value)


def test_free_threaded_build_does_not_match_required_profile(monkeypatch):
    monkeypatch.setattr(
        diagnostics.platform,
        "freedesktop_os_release",
        lambda: {"ID": "ubuntu", "VERSION_ID": "26.04"},
    )
    monkeypatch.setattr(diagnostics.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(diagnostics.platform, "python_implementation", lambda: "CPython")
    monkeypatch.setattr(diagnostics.sys, "version_info", (3, 14, 0))
    monkeypatch.setattr(diagnostics.sysconfig, "get_config_var", lambda _: 1)
    runtime = diagnostics.diagnose()["runtime"]
    assert not runtime["standard_gil_build"] and not runtime["matches_required_profile"]


@pytest.mark.parametrize(
    "error",
    [OSError("private-canary"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "private-canary")],
)
def test_unreadable_os_metadata_remains_diagnosable(monkeypatch, error):
    def fail():
        raise error

    monkeypatch.setattr(diagnostics.platform, "freedesktop_os_release", fail)
    value = diagnostics.diagnose()
    assert value["runtime"]["ubuntu_profile"] == "other_or_unknown"
    assert not value["runtime"]["matches_required_profile"]
    assert "canary" not in json.dumps(value)


@pytest.mark.integration
def test_reader_validation_reuses_caller_owned_native_connection(databases, monkeypatch):
    _, reader, _ = databases
    with reader.connect() as connection:

        def refuse_new_connection():
            raise AssertionError("a second backend must not be contacted")

        monkeypatch.setattr(reader, "connect", refuse_new_connection)
        reader.validate_reader(connection=connection)
        assert (
            connection.execute("SELECT version FROM ow.schema_status").fetchone()["version"]
            == SCHEMA_VERSION
        )
        assert not connection.closed
