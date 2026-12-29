"""Sanitized operator diagnostics; configuration presence is not verification."""

import contextlib
import os
import platform
import re
import stat
import sys
import sysconfig
import time

from psycopg import errors, sql

from . import __version__, garbage_collection, lifecycle, record_purge, recovery
from .database import SCHEMA_VERSION, Database
from .evidence import ALLOCATION_LOCK, DEFAULT_MAX_BYTES, MAX_STORE_OBJECTS

_CONFIGURATION = (
    "OW_READER_DSN",
    "OW_EVIDENCE_ROOT",
    "OW_ENCODER_MANIFEST",
    "OW_RERANKER_MANIFEST",
)


UNKNOWN = "unknown"
_SCAN_SECONDS = 10.0
# A count holds the shared lifecycle lock, which a hold has to wait for. A lifecycle
# command gives up after 5 s, so each count and all of them together stay well below that.
_COUNT_MILLISECONDS = 1000
_DATABASE_SECONDS = 3.0
_SAMPLE = recovery.MAX_ROWS + 1  # Enough to show that the largest row ceiling is passed.
# Snapshots whose object names are read. The view costs seconds for 100,000 of them.
_SNAPSHOT_SAMPLE = 10_001
_STAGING_NAME = re.compile(r"\.staging-[0-9a-f]{32}")
_EXTENSION_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}")


def _unchecked_versions():
    return {
        "postgresql": {
            "state": "not_checked",
            "version": None,
            "minimum": "18.7",
            "supported_major": 18,
        },
        "pgvector": {"state": "not_checked", "version": None, "minimum": "0.8.2"},
    }


def _reader_versions(conn):
    """Project bounded version values after reader validation; never echo catalogue text.

    The protocol reports PostgreSQL's version. The extension version is catalogue
    metadata, not evidence that the loaded binary or a backport was inspected.
    """
    versions = _unchecked_versions()
    postgres = versions["postgresql"]
    number = conn.info.server_version
    if type(number) is not int or not 1 <= number <= 999999:
        postgres["state"] = "invalid_status"
    else:
        major = number // 10000
        postgres["version"] = (
            f"{major}.{number % 10000}"
            if major >= 10
            else f"{major}.{number // 100 % 100}.{number % 100}"
        )
        postgres["state"] = (
            "unsupported_major"
            if major != 18
            else "below_minimum"
            if number < 180007
            else "compatible"
        )
    vector = versions["pgvector"]
    row = conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
    if row is None:
        vector["state"] = "not_installed"
    else:
        value = row["extversion"]
        if type(value) is not str or _EXTENSION_VERSION.fullmatch(value) is None:
            vector["state"] = "invalid_status"
        else:
            vector["version"] = value
            vector["state"] = (
                "compatible"
                if tuple(int(part) for part in value.split(".")) >= (0, 8, 2)
                else "below_minimum"
            )
    return versions


def _limited(relation):
    query = sql.SQL("SELECT count(*) AS n FROM (SELECT 1 FROM ow.{} LIMIT %(n)s) t")
    return query.format(sql.Identifier(relation))


def _bytes(relation):
    query = sql.SQL(
        "SELECT coalesce(sum(octet_length(body)),0) AS n FROM "
        "(SELECT body FROM ow.{} LIMIT %(n)s) t"
    )
    return query.format(sql.Identifier(relation))


# Rows that the reader may count and that purge and checkpoint count too, so a sum of
# them can be too low but never too high. Briefings are left out: their view reads every
# document once for each briefing.
_ROW_COUNTS = (
    "documents",
    "snapshots",
    "sources",
    "chunks",
    "jobs",
    "assertions",
    "embedding_spaces",
    "retrieval_generations",
    "retrieval_active",
    "retrieval_members",
    "retrieval_vectors",
    "retrieval_exclusions",
)
# The cheap counts come first, because the deadline skips what is left.
_COUNTS = {
    "policy_revision": "SELECT policy_revision AS n FROM ow.lifecycle_status",
    "retired": "SELECT retired_items AS n FROM ow.lifecycle_status",
    "holds": "SELECT active_holds AS n FROM ow.lifecycle_status",
    "sources": "SELECT sources AS n FROM ow.pipeline_status",
    "jobs": "SELECT ready_jobs+running_jobs+failed_jobs+cancelled_jobs AS n "
    "FROM ow.pipeline_status",
    "embedding_spaces": _limited("embedding_spaces"),
    "retrieval_generations": _limited("retrieval_generations"),
    "retrieval_active": _limited("retrieval_active"),
    "documents": "SELECT documents AS n FROM ow.pipeline_status",
    "snapshots": "SELECT snapshots AS n FROM ow.pipeline_status",
    "chunks": "SELECT chunks AS n FROM ow.pipeline_status",
    "heads": _limited("active_documents"),
    "assertions": _limited("visible_assertions"),
    "retrieval_members": _limited("visible_retrieval_members"),
    "retrieval_vectors": _limited("visible_retrieval_vectors"),
    "retrieval_exclusions": _limited("visible_retrieval_exclusions"),
    "chunk_bytes": _bytes("visible_chunks"),
    "document_bytes": _bytes("visible_documents"),
    "referenced": "SELECT raw_sha256,text_sha256 FROM ow.visible_snapshots LIMIT %(snapshots)s",
}


def _reader_counts(db):
    """What the reader can count in time. A count that fails or is skipped is absent."""
    counts, deadline = {}, time.monotonic() + _DATABASE_SECONDS
    for name, query in _COUNTS.items():
        if time.monotonic() >= deadline:
            break
        # A backend message is never forwarded.
        with contextlib.suppress(Exception):
            try:
                # One session for each count: a waiting lifecycle change gets in between.
                with db.connect() as conn:
                    conn.execute(
                        "SELECT set_config('statement_timeout',%s,true)",
                        (str(_COUNT_MILLISECONDS),),
                    )
                    rows = conn.execute(
                        query, {"n": _SAMPLE, "snapshots": _SNAPSHOT_SAMPLE}
                    ).fetchall()
            except errors.UndefinedTable:
                # The schema is compatible, so only the retrieval profile can be absent.
                rows = [{"n": 0}]
            counts[name] = (
                {sha for row in rows for sha in (row["raw_sha256"], row["text_sha256"])}
                if name == "referenced"
                else int(rows[0]["n"])
            )
    return counts


def _store_usage(root):
    """Entry names and sizes only: no object is opened and no store lock is taken.

    Returns None if the store cannot be measured.
    """
    if not root:
        return None
    deadline, shard_count, sizes, staging = time.monotonic() + _SCAN_SECONDS, 0, {}, 0
    complete = True

    def usage():
        return {
            "complete": complete,
            "entries": shard_count + len(sizes),
            "sizes": sizes,
            "staging": staging,
        }

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(root, flags)
        try:
            with os.scandir(fd) as shards:
                for shard in shards:
                    if shard.name == ALLOCATION_LOCK:
                        continue
                    if not re.fullmatch(r"[0-9a-f]{2}", shard.name):
                        return None
                    shard_count += 1
                    child = os.open(shard.name, flags, dir_fd=fd)
                    try:
                        with os.scandir(child) as objects:
                            for entry in objects:
                                if len(sizes) >= MAX_STORE_OBJECTS or time.monotonic() > deadline:
                                    complete = False
                                    return usage()
                                # The names that a new object accepts, and staging names.
                                named = re.fullmatch(shard.name + r"[0-9a-f]{62}", entry.name)
                                if not named and not _STAGING_NAME.fullmatch(entry.name):
                                    return None
                                try:
                                    info = entry.stat(follow_symlinks=False)
                                except FileNotFoundError:
                                    # A writer or a collection removed it after the listing.
                                    complete = False
                                    continue
                                if not stat.S_ISREG(info.st_mode):
                                    return None
                                if named:
                                    sizes[entry.name] = info.st_size
                                else:
                                    staging += 1
                    finally:
                        os.close(child)
        finally:
            os.close(fd)
    except OSError:
        return None
    return usage()


def _evidence_budget():
    value = os.environ.get("OW_EVIDENCE_MAX_BYTES")
    if value is None:
        return DEFAULT_MAX_BYTES
    if value.isascii() and value.isdecimal() and 1 <= int(value) <= 2**63 - 1:
        return int(value)
    return UNKNOWN  # The store refuses such a budget.


def _capacity(database, store):
    """One entry for each ceiling. `used` is exact; `at_least` and `at_most` bound it."""

    def entry(limit, used=UNKNOWN, at_least=UNKNOWN, at_most=UNKNOWN):
        return {"limit": limit, "used": used, "at_least": at_least, "at_most": at_most}

    def total_of(*names):
        found = [counts[name] for name in names if name in counts]
        return sum(found) if found else UNKNOWN

    counts = database or {}
    referenced = counts.get("referenced")
    revision = counts.get("policy_revision", UNKNOWN)
    # Events (one for each revision), holds, tombstones and items. A visible head and a
    # retired item are different items, so both add to the items.
    policy = [
        counts[name] * times
        for name, times in (("policy_revision", 1), ("holds", 1), ("retired", 2), ("heads", 1))
        if name in counts
    ]
    policy_rows = sum(policy) if policy else UNKNOWN
    visible = [counts[name] for name in (*_ROW_COUNTS, "heads") if name in counts]
    # The one row of lifecycle_control exists beside whatever else was counted.
    rows = sum(visible) + sum(policy) + 1 if visible or policy else UNKNOWN
    # A checkpoint holds these texts, escaped, and each referenced object.
    file_bytes = total_of("document_bytes", "chunk_bytes")
    references = staged = at_least_staged = UNKNOWN
    if referenced is not None:
        references = len(referenced)
    total = entries = objects = at_least_entries = at_least_objects = at_least_total = UNKNOWN
    if store:
        sizes = store["sizes"]
        at_least_entries, at_least_objects = store["entries"], len(sizes)
        at_least_total, at_least_staged = sum(sizes.values()), store["staging"]
        if store["complete"]:
            entries, objects, total = at_least_entries, at_least_objects, at_least_total
            staged = at_least_staged
        if referenced is not None:
            found = sum(sizes.get(sha, 0) for sha in referenced)
            file_bytes = found + (0 if file_bytes == UNKNOWN else file_bytes)
    return {
        # The purge ceilings apply to the rows of one deletion, which the reader cannot count.
        "purge_rows": entry(record_purge.MAX_ROWS),
        "purge_metadata_bytes": entry(record_purge.MAX_METADATA),
        "purge_plan_bytes": entry(record_purge.MAX_PLAN),
        "checkpoint_rows": entry(recovery.MAX_ROWS, at_least=rows),
        "checkpoint_file_bytes": entry(recovery.MAX_FILE, at_least=file_bytes),
        "policy_revision": entry(lifecycle.MAX_REVISION, used=revision),
        "policy_rows": entry(lifecycle.MAX_POLICY_ROWS, at_least=policy_rows),
        "policy_bytes": entry(lifecycle.MAX_POLICY),
        "gc_store_entries": entry(
            garbage_collection.MAX_FILES, used=entries, at_least=at_least_entries
        ),
        "gc_candidate_bytes": entry(garbage_collection.MAX_BYTES, at_most=total),
        "gc_plan_bytes": entry(garbage_collection.MAX_PLAN),
        "gc_references": entry(garbage_collection.MAX_REFERENCES, at_least=references),
        "evidence_objects": entry(MAX_STORE_OBJECTS, used=objects, at_least=at_least_objects),
        "evidence_bytes": entry(_evidence_budget(), used=total, at_least=at_least_total),
        # One staging file blocks every new object; a write has one only for a moment.
        "evidence_staging_files": entry(0, used=staged, at_least=at_least_staged),
    }


def diagnose(*, check_reader=False, check_capacity=False):
    """Inspect this process; optionally validate reader authority, schema and versions.

    Never return environment values, paths, role names or exception messages.
    The default does not open application files, connect or execute inference.
    The capacity check also reads the reader's counts and the names and sizes
    in the evidence store. A matching runtime profile is not a qualification receipt.
    """
    try:
        release = platform.freedesktop_os_release()
    except (OSError, UnicodeError):
        release = {}
    ubuntu = release.get("VERSION_ID") if release.get("ID") == "ubuntu" else None
    ubuntu = ubuntu if ubuntu in ("24.04", "26.04") else "other_or_unknown"
    machine = platform.machine()
    architecture = machine if machine in ("x86_64", "aarch64") else "other_or_unknown"
    minor = sys.version_info[:2]
    standard_gil_build = sysconfig.get_config_var("Py_GIL_DISABLED") not in (1, "1")
    required_profile = (
        architecture == "x86_64"
        and standard_gil_build
        and platform.python_implementation() == "CPython"
        and ((ubuntu == "24.04" and minor == (3, 12)) or (ubuntu == "26.04" and minor == (3, 14)))
    )
    result = {
        "format": 1,
        "kind": "runtime_diagnostics",
        "application_version": __version__,
        "runtime": {
            "python": ".".join(str(n) for n in sys.version_info[:3]),
            "cpython": platform.python_implementation() == "CPython",
            "ubuntu_profile": ubuntu,
            "architecture": architecture,
            "standard_gil_build": standard_gil_build,
            "matches_required_profile": required_profile,
        },
        "configuration_present": {key: bool(os.environ.get(key)) for key in _CONFIGURATION},
        "reader": {
            "state": "not_checked",
            "expected_schema_version": SCHEMA_VERSION,
            "observed_schema_version": None,
            "versions": _unchecked_versions(),
        },
    }
    if not (check_reader or check_capacity):
        return result
    reader = result["reader"]
    dsn = os.environ.get("OW_READER_DSN")
    if check_capacity:
        store = _store_usage(os.environ.get("OW_EVIDENCE_ROOT"))
        result["capacity"] = _capacity(None, store)
        result["missing_counts"] = list(_COUNTS)
    if not dsn:
        reader["state"] = "not_configured"
        return result
    try:
        db = Database(dsn)
        with db.connect() as conn:
            db.validate_reader(connection=conn)
            row = conn.execute("SELECT version FROM ow.schema_status").fetchone()
            version = row["version"]
            if type(version) is not int or not 0 <= version <= 2**31 - 1:
                reader["state"] = "invalid_status"
            else:
                reader["observed_schema_version"] = version
                reader["state"] = "compatible" if version == SCHEMA_VERSION else "schema_mismatch"
            if reader["state"] == "compatible":
                reader["versions"] = _reader_versions(conn)
                if reader["versions"]["postgresql"]["state"] != "compatible" or reader["versions"][
                    "pgvector"
                ]["state"] not in ("compatible", "not_installed"):
                    reader["state"] = "runtime_mismatch"
        if check_capacity and reader["state"] == "compatible":
            counts = _reader_counts(db)
            result["capacity"] = _capacity(counts, store)
            result["missing_counts"] = [name for name in _COUNTS if name not in counts]
    except Exception:
        # Even WorkbenchError codes are not forwarded from a backend boundary.
        reader["state"] = "unavailable_or_unsafe"
    return result
