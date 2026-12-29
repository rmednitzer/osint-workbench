"""Streamed checkpoints: size, damaged files, concurrent work and remaining ceilings."""

import errno
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from osint_workbench import database, evidence, garbage_collection, lifecycle, recovery
from osint_workbench.database import Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from osint_workbench.vector_index import migrate_retrieval
from osint_workbench.worker import run_once
from tests.test_recovery import _fixture, _input, _rewrite, isolated, policy_arguments
from tests.test_recovery import destination as destination

pytestmark = pytest.mark.integration
RETRIEVAL = os.environ.get("OW_TEST_RETRIEVAL") == "1"
needs_retrieval = pytest.mark.skipif(not RETRIEVAL, reason="retrieval profile not selected")


def table_digests(dsn):
    """Every restored row, as PostgreSQL renders it."""
    out = {}
    with psycopg.connect(dsn) as conn:
        for name in recovery.CORE + recovery.RETRIEVAL:
            if conn.execute("SELECT to_regclass(%s)", ("ow." + name,)).fetchone()[0] is None:
                continue
            value = f"row_to_json(t)::jsonb - '{'enabled' if name == 'sources' else ''}'"
            out[name] = conn.execute(
                f"SELECT count(*), md5(string_agg(md5(({value})::text), '' "
                f"ORDER BY md5(({value})::text))) FROM ow.{name} t"
            ).fetchone()
    return out


def empty(dsn):
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            "SELECT (SELECT count(*) FROM ow.sources)+(SELECT count(*) FROM ow.documents)"
            "+(SELECT revision FROM ow.lifecycle_control)"
        ).fetchone() == (0,)


def files(root):
    return {path.name: digest(path.read_bytes()) for path in root.glob("??/*")}


def test_checkpoint_and_restore_above_every_format2_ceiling(databases, destination, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    writer.ingest(_input(), b"raw", store)
    run_once(writer, store)  # A restore fails unfinished jobs, so none may stay.
    near_limit = [store.put(bytes([value]) * (19 * 1024 * 1024)) for value in range(6)]
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute(
            "INSERT INTO ow.collection_runs(run_id,source_id,status,raw_sha256) "
            "SELECT gen_random_uuid(),'fixture','succeeded',(%s::text[])[1+i%%6] "
            "FROM generate_series(1,101000) i",
            (near_limit,),
        )
        conn.execute(
            "INSERT INTO ow.jobs(job_id,kind,dedup_key,payload,status) "
            "SELECT gen_random_uuid(),'fixture',i::text,"
            "jsonb_build_object('filler',repeat('x',1000000)),'succeeded' "
            "FROM generate_series(1,34) i"
        )
    path = tmp_path / "large.owcp"
    admin = Database(roles["admin"])
    measured = recovery.checkpoint(admin, store, None)
    assert measured["status"] == "measured" and measured["within_limits"]
    assert not path.exists()
    receipt = recovery.checkpoint(admin, store, path)
    with path.open("rb") as stream:
        assert receipt["sha256"] == hashlib.file_digest(stream, "sha256").hexdigest()
    usage = receipt["usage"]
    assert receipt["rows"] == usage["rows"]["used"] > recovery.MAX_FORMAT2_ROWS
    assert receipt["object_bytes"] > recovery.MAX_OBJECT_BYTES
    assert receipt["object_bytes"] + 34_000_000 > recovery.MAX_BUNDLE
    assert usage["file_bytes"]["used"] == path.stat().st_size > recovery.MAX_BUNDLE
    assert {k: v for k, v in usage.items() if k != "file_bytes"} == {
        k: v for k, v in measured["usage"].items() if k != "file_bytes"
    }
    target = tmp_path / "restored"
    policy = policy_arguments(roles, path)
    assert usage["policy_bytes"]["used"] == policy["policy_path"].stat().st_size
    result = recovery.restore(
        Database(destination["admin"]), path, receipt["sha256"], target, **policy
    )
    assert (result["rows"], result["objects"]) == (receipt["rows"], receipt["objects"])
    assert table_digests(destination["admin"]) == table_digests(roles["admin"])
    assert files(target) == files(store.root)
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in target.glob("??/*"))


def blocks(data):
    """The records of a checkpoint; an object record includes its bytes."""
    out, start = [], 0
    while start < len(data):
        end = data.index(b"\n", start) + 1
        if data.startswith(b'["object",', start):
            end += json.loads(data[start:end])[2] + 1
        out.append(data[start:end])
        start = end
    return out


def mutations(data):
    """(name, bytes, code) for files that stay wrong under their own digest."""
    parts = blocks(data)
    kind = [json.loads(part.split(b"\n", 1)[0])[0] for part in parts]
    row, obj, end = kind.index("row"), kind.index("object"), len(parts) - 1
    markers = [i for i, k in enumerate(kind) if k == "table"]
    trailer = json.loads(parts[end])[1]

    def closing(**changes):
        return json.dumps(["end", trailer | changes]).encode() + b"\n"

    def join(values):
        return b"".join(values)

    invalid = "INVALID_RECOVERY_BUNDLE"
    for name, cut in {
        "after-header": len(parts[0]),
        "after-marker": len(join(parts[: markers[0] + 1])),
        "inside-row": len(join(parts[:row])) + 12,
        "before-objects": len(join(parts[: kind.index("objects")])),
        "inside-object": len(join(parts[:obj])) + len(parts[obj]) - 2,
        "before-end": len(join(parts[:end])),
        "last-byte": len(data) - 1,
    }.items():
        yield "truncated-" + name, data[:cut], invalid
    yield "trailing-byte", data + b"\n", invalid
    first, second = markers[0], markers[1]
    third = markers[2]
    yield (
        "swapped-sections",
        join(parts[:first] + parts[second:third] + parts[first:second] + parts[third:]),
        invalid,
    )
    yield "duplicated-row", join(parts[: row + 1] + parts[row:]), invalid
    yield "duplicated-object", join(parts[: obj + 1] + parts[obj:]), invalid
    reordered = [*parts[:obj], parts[obj + 1], parts[obj], *parts[obj + 2 :]]
    yield "reordered-objects", join(reordered), invalid
    yield "row-count", join([*parts[:end], closing(rows=trailer["rows"] + 1)]), invalid
    wrong = parts[obj][:-2] + bytes([parts[obj][-2] ^ 1]) + b"\n"
    yield (
        "object-digest",
        join(parts[:obj] + [wrong] + parts[obj + 1 :]),
        "RECOVERY_OBJECT_INTEGRITY_MISMATCH",
    )
    size = json.loads(parts[obj].split(b"\n", 1)[0])[2]
    yield (
        "missing-object",
        join(
            parts[:obj]
            + parts[obj + 1 : end]
            + [closing(objects=trailer["objects"] - 1, object_bytes=trailer["object_bytes"] - size)]
        ),
        "RECOVERY_OBJECT_SET_MISMATCH",
    )
    extra = b"unreferenced"
    added = json.dumps(["object", digest(extra), len(extra)]).encode() + b"\n" + extra + b"\n"
    objects = sorted(
        [p for p, k in zip(parts, kind, strict=True) if k == "object"] + [added],
        key=lambda p: json.loads(p.split(b"\n", 1)[0])[1],
    )
    yield (
        "extra-object",
        join(
            parts[:obj]
            + objects
            + [
                closing(
                    objects=trailer["objects"] + 1,
                    object_bytes=trailer["object_bytes"] + len(extra),
                )
            ]
        ),
        "RECOVERY_OBJECT_SET_MISMATCH",
    )
    yield "first-byte", b"Z" + data[1:], invalid
    yield "empty", b"", invalid
    header = json.loads(parts[0])[1]

    def opening(**changes):
        return json.dumps(["checkpoint", header | changes]).encode() + b"\n" + join(parts[1:])

    schema = "RECOVERY_SCHEMA_MISMATCH"
    history = header["migrations"] | {"1": "0" * 64}
    yield "foreign-history", opening(migrations=history), schema
    yield "foreign-database", opening(database=header["database"] | {"foreign": 1}), schema
    yield "foreign-tables", other_profile(parts, kind, header), schema
    records = join(parts[1:])
    yield "header-kind", json.dumps(["snapshot", header]).encode() + b"\n" + records, invalid
    yield "header-keys", opening(extra=1), invalid
    yield "header-format", opening(format=4), invalid
    extended = [*header["tables"], "migrations"]
    yield "header-tables", other_profile(parts, kind, header, extended), invalid
    # Only PostgreSQL can refuse this value.
    yield "bad-value", data.replace(b'"ordinal":0', b'"ordinal":"x"', 1), invalid
    mismatch = "RECOVERY_PROVENANCE_MISMATCH"
    yield (
        "changed-body",
        data.replace(b'"title":"Synthetic","body":"Stra', b'"title":"Synthetic","body":"Stro', 1),
        mismatch,
    )
    yield (
        "changed-chunk",
        data.replace(b'"ordinal":0,"start_offset":0', b'"ordinal":0,"start_offset":1', 1),
        mismatch,
    )


def other_profile(parts, kind, header, tables=None):
    """The same records under another table list, by default that of the other profile."""
    if tables is None:
        with_retrieval = len(header["tables"]) > len(recovery.CORE)
        tables = list(recovery.CORE if with_retrieval else recovery.CORE + recovery.RETRIEVAL)
    rows, name = {}, None
    for part, what in zip(parts, kind, strict=True):
        if what == "table":
            name = json.loads(part)[1]
            rows[name] = []
        elif what == "row":
            rows[name].append(part)
    out = [json.dumps(["checkpoint", header | {"tables": tables}]).encode() + b"\n"]
    for name in tables:
        out.append(recovery._json(["table", name]) + b"\n")
        out.extend(rows.get(name, []))
    trailer = json.loads(parts[-1])[1]
    counts = {name: len(rows.get(name, [])) for name in tables}
    out.extend(parts[kind.index("objects") : -1])
    end = trailer | {"tables": counts, "rows": sum(counts.values())}
    out.append(json.dumps(["end", end]).encode() + b"\n")
    return b"".join(out)


def flips(data):
    """One changed byte in the header, a row, an object and the trailer."""
    for name, at in {
        "header": data.index(b"captured_at"),
        "row": data.index(b'["row",') + 12,
        "object": data.index(b'["object",') + 90,
        "trailer": data.rindex(b"object_bytes"),
    }.items():
        yield "flipped-" + name, data[:at] + bytes([data[at] ^ 1]) + data[at + 1 :]


@pytest.fixture
def small(databases, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    doc = writer.ingest(_input(), b"synthetic raw", store)
    run_once(writer, store)
    writer.ingest(_input("A second storage report.", "two"), b"second raw", store)
    path = tmp_path / "small.owcp"
    admin = Database(roles["admin"])
    receipt = recovery.checkpoint(admin, store, path)
    return {
        "writer": writer,
        "admin": admin,
        "roles": roles,
        "store": store,
        "document": doc,
        "path": path,
        "sha": receipt["sha256"],
        "receipt": receipt,
        "policy": policy_arguments(roles, path),
        "tmp": tmp_path,
    }


def test_core16_stream_needs_exact_history_and_rebuilds_capacity(small, destination):
    path = small["path"]
    first, rest = path.read_bytes().split(b"\n", 1)
    header = json.loads(first)
    history = header[1]["migrations"]
    del history["17"]
    # Profile 6 is metadata-only, but core16 shipped with profile 5, never 6.
    history.pop("retrieval/6", None)
    valid = history["16"]
    target = Database(destination["admin"])
    root = small["tmp"] / "restored"

    def restore(sha):
        history["16"] = sha
        data = recovery._json(header) + b"\n" + rest
        path.write_bytes(data)
        return recovery.restore(target, path, digest(data), root, **small["policy"])

    with pytest.raises(WorkbenchError, match="^RECOVERY_SCHEMA_MISMATCH$"):
        restore("0" * 64)
    assert not root.exists() and empty(destination["admin"])
    assert restore(valid)["adopted_core_v16"]
    with target.connect() as conn:
        usage = conn.execute("SELECT policy_rows,policy_bytes FROM ow_capacity.policy").fetchone()
        assert usage == {
            "policy_rows": 2,
            "policy_bytes": small["policy"]["policy_path"].stat().st_size,
        }


@needs_retrieval
@pytest.mark.parametrize("format", [2, 3])
def test_current_core17_profile5_checkpoint_upgrades_only_metadata(small, destination, format):
    path, target = small["path"], Database(destination["admin"])
    if format == 2:
        sha = _rewrite(path, lambda payload: payload["migrations"].pop("retrieval/6"))
    else:
        first, rest = path.read_bytes().split(b"\n", 1)
        header = json.loads(first)
        del header[1]["migrations"]["retrieval/6"]
        data = recovery._json(header) + b"\n" + rest
        path.write_bytes(data)
        sha = digest(data)
    root = small["tmp"] / "restored-profile5"
    result = recovery.restore(target, path, sha, root, **small["policy"])
    assert result["adopted_retrieval_v5"] and not result["adopted_core_v16"]
    assert (
        table_digests(destination["admin"])["documents"]
        == table_digests(small["roles"]["admin"])["documents"]
    )
    with target.connect() as conn:
        assert conn.execute("SELECT version FROM ow.retrieval_profile_status").fetchone() == {
            "version": 6
        }
    assert EvidenceStore(root, read_only=True).get(digest(b"synthetic raw")) == b"synthetic raw"


@needs_retrieval
@pytest.mark.parametrize(
    "damage", ["unpublished-core16-profile6", "changed-hash", "missing-profile"]
)
def test_profile6_restore_never_accepts_an_arbitrary_prefix(small, destination, damage):
    path = small["path"]
    first, rest = path.read_bytes().split(b"\n", 1)
    header = json.loads(first)
    if damage == "unpublished-core16-profile6":
        del header[1]["migrations"]["17"]
    else:
        del header[1]["migrations"]["retrieval/6"]
        if damage == "changed-hash":
            header[1]["migrations"]["retrieval/5"] = "0" * 64
        else:
            del header[1]["migrations"]["retrieval/5"]
    data = recovery._json(header) + b"\n" + rest
    path.write_bytes(data)
    root = small["tmp"] / "refused-profile5"
    with pytest.raises(WorkbenchError, match="^RECOVERY_SCHEMA_MISMATCH$"):
        recovery.restore(
            Database(destination["admin"]), path, digest(data), root, **small["policy"]
        )
    assert not root.exists() and empty(destination["admin"])


def test_rebuild_policy_capacity_across_full_and_partial_batches(small, destination):
    with small["admin"].connect() as conn:
        conn.execute(
            "INSERT INTO ow.lifecycle_items(source_id,external_key) "
            "SELECT 'padding',lpad(to_hex(n),64,'0') FROM generate_series(1,%s) n",
            (recovery.BATCH_ROWS * 2 - 1,),
        )
    policy = policy_arguments(small["roles"], small["tmp"] / "larger")
    target = Database(destination["admin"])
    root = small["tmp"] / "restored"
    recovery.restore(target, small["path"], small["sha"], root, **policy)
    with target.connect() as conn:
        usage = conn.execute("SELECT policy_rows,policy_bytes FROM ow_capacity.policy").fetchone()
        assert usage == {
            "policy_rows": recovery.BATCH_ROWS * 2 + 1,
            "policy_bytes": policy["policy_path"].stat().st_size,
        }
        assert (
            usage
            == conn.execute("SELECT policy_rows,policy_bytes FROM ow_capacity.measure()").fetchone()
        )
    after = small["tmp"] / "after.owpolicy"
    lifecycle.export_policy(target, after)
    assert after.stat().st_size == usage["policy_bytes"]


def test_damaged_files_are_refused_before_any_row_or_object_root(small, destination):
    original = small["path"].read_bytes()
    target = Database(destination["admin"])
    root = small["tmp"] / "never"

    def refused(data, sha, code, name):
        small["path"].write_bytes(data)
        with pytest.raises(WorkbenchError) as caught:
            recovery.restore(target, small["path"], sha, root, **small["policy"])
        assert (name, caught.value.code) == (name, code)
        assert not root.exists() and empty(destination["admin"]), name

    for name, data, code in mutations(original):
        assert data != original, name
        refused(data, small["sha"], "RECOVERY_DIGEST_MISMATCH", name)
        refused(data, digest(data), code, name)
    for name, data in flips(original):
        refused(data, small["sha"], "RECOVERY_DIGEST_MISMATCH", name)
    refused(original, "0" * 64, "RECOVERY_DIGEST_MISMATCH", "wrong-digest")
    # A format 2 digest covers a parsed payload, so a file that cannot be parsed has none.
    refused(b"{oops", small["sha"], "INVALID_RECOVERY_BUNDLE", "format2-garbage")
    small["path"].write_bytes(original)
    recovery.restore(target, small["path"], small["sha"], root, **small["policy"])


@pytest.mark.parametrize("where", ["row", "object"])
def test_file_edited_between_the_passes_is_not_accepted(small, destination, monkeypatch, where):
    original = recovery._inspect

    def edit(source, purged):
        found = original(source, purged)
        data = small["path"].read_bytes()
        if where == "row":
            data = data.replace(b'"title":"Synthetic"', b'"title":"Syntheti_"', 1)
        else:
            at = data.index(b'["object",') + 90
            data = data[:at] + bytes([data[at] ^ 1]) + data[at + 1 :]
        # The same open file changes under the reader.
        with small["path"].open("r+b") as stream:
            stream.write(data)
        return found

    monkeypatch.setattr(recovery, "_inspect", edit)
    with pytest.raises(WorkbenchError, match="^RECOVERY_DIGEST_MISMATCH$"):
        recovery.restore(
            Database(destination["admin"]),
            small["path"],
            small["sha"],
            small["tmp"] / "root",
            **small["policy"],
        )
    assert empty(destination["admin"])


def _lifecycle(action, document, operation, **extra):
    return lifecycle.Change(
        action=action,
        document_id=document,
        operation_id=operation,
        actor="fixture",
        rationale="Synthetic decision during a capture",
        **extra,
    )


def test_holds_and_ingestion_proceed_while_a_capture_reads_objects(small, destination, monkeypatch):
    roles, store, tmp = small["roles"], small["store"], small["tmp"]
    # A capture needs read access and nothing else.
    role = "ow_test_capture_" + uuid.uuid4().hex[:12]
    with psycopg.connect(roles["admin"], autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE pg_read_all_data").format(
                sql.Identifier(role), sql.Literal("synthetic")
            )
        )
    reading_login = Database(make_conninfo(roles["admin"], user=role, password="synthetic"))
    planned = garbage_collection.plan(
        small["admin"], store, tmp / "before.owgc", operation_id="before"
    )
    reading, resume = threading.Event(), threading.Event()
    capturing = EvidenceStore(store.root, read_only=True)
    original = capturing.get

    def paused(sha):
        reading.set()
        assert resume.wait(60)
        return original(sha)

    monkeypatch.setattr(capturing, "get", paused)
    path = tmp / "during.owcp"
    with ThreadPoolExecutor(1) as pool:
        capture = pool.submit(recovery.checkpoint, reading_login, capturing, path)
        try:
            assert reading.wait(60)
            lifecycle.apply(
                Database(roles["lifecycle"]),
                _lifecycle("hold", small["document"], "during-hold", hold_id="during"),
            )
            late = small["writer"].ingest(_input("Later content.", "late"), b"late", store)
            migrate(roles["admin"])  # Nothing is pending, so it need not be refused.
            with monkeypatch.context() as patch:
                patch.setattr(database, "MIGRATIONS", (*database.MIGRATIONS, "schema.sql"))
                with pytest.raises(WorkbenchError, match="^RECOVERY_CAPTURE_RUNNING$"):
                    migrate(roles["admin"])
            # Collection refuses at once and holds no lifecycle lock while it waits.
            started = time.monotonic()
            with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_BUSY$"):
                garbage_collection.plan(
                    small["admin"], store, tmp / "gc.owgc", operation_id="during"
                )
            assert time.monotonic() - started < evidence.ADMISSION_SECONDS / 2
            started = time.monotonic()
            with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_BUSY$"):
                garbage_collection.apply(
                    small["admin"], store, tmp / "before.owgc", planned["sha256"], tmp / "journal"
                )
            assert time.monotonic() - started < evidence.ADMISSION_SECONDS / 2
            # Exclusive store admission itself is refused, so no object can go.
            with monkeypatch.context() as patch:
                patch.setattr(evidence, "ADMISSION_SECONDS", 0.1)
                with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_BUSY$"):
                    with store.admission(exclusive=True):
                        pass
            assert not path.exists()
        finally:
            resume.set()
        receipt = capture.result(60)
    assert receipt["rows"] == small["receipt"]["rows"]
    result = recovery.restore(
        Database(destination["admin"]),
        path,
        receipt["sha256"],
        tmp / "restored",
        **policy_arguments(roles, path),
    )
    assert result["policy_revision"] == 1
    with psycopg.connect(destination["admin"]) as conn:
        assert conn.execute("SELECT hold_id FROM ow.lifecycle_holds").fetchall() == [("during",)]
        assert not conn.execute(
            "SELECT 1 FROM ow.documents WHERE document_id=%s", (late,)
        ).fetchone()
    assert garbage_collection.plan(small["admin"], store, tmp / "after.owgc", operation_id="x")
    with psycopg.connect(roles["admin"], autocommit=True) as conn:
        conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_cli_measures_without_writing_a_file(small):
    environment = {
        **os.environ,
        "OW_RECOVERY_DSN": small["roles"]["admin"],
        "OW_EVIDENCE_ROOT": str(small["store"].root),
    }
    command = [sys.executable, "-m", "osint_workbench.cli", "checkpoint"]
    before = sorted(p.name for p in small["tmp"].iterdir())
    result = subprocess.run(
        [*command, "--measure"], env=environment, check=True, capture_output=True, timeout=30
    )
    value = json.loads(result.stdout)
    assert value["status"] == "measured" and "sha256" not in value
    assert value["rows"] == small["receipt"]["rows"]
    assert set(value["usage"]) == set(small["receipt"]["usage"])
    assert sorted(p.name for p in small["tmp"].iterdir()) == before
    both = subprocess.run(
        [*command, "--measure", "--file", str(small["tmp"] / "x")],
        env=environment,
        capture_output=True,
        timeout=30,
    )
    assert both.returncode == 2 and not (small["tmp"] / "x").exists()


def test_damaged_object_or_full_disk_leaves_no_file(small, destination, monkeypatch):
    store, tmp = small["store"], small["tmp"]
    path = tmp / "failed.owcp"
    sha = digest(b"synthetic raw")
    item = store.root / sha[:2] / sha
    item.write_bytes(b"damaged")
    with pytest.raises(WorkbenchError, match="^EVIDENCE_INTEGRITY_MISMATCH$"):
        recovery.checkpoint(small["admin"], store, path)
    item.write_bytes(b"synthetic raw")

    def full(_fd):
        raise OSError(errno.ENOSPC, "synthetic full disk")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(WorkbenchError, match="^RECOVERY_NO_SPACE$"):
        recovery.checkpoint(small["admin"], store, path)
    assert not path.exists() and not list(tmp.glob(".checkpoint-*"))
    with pytest.raises(WorkbenchError, match="^RECOVERY_NO_SPACE$"):
        recovery.restore(
            Database(destination["admin"]),
            small["path"],
            small["sha"],
            tmp / "root",
            **small["policy"],
        )
    assert empty(destination["admin"])


@pytest.mark.parametrize(
    "owner,name,usage,code",
    [
        (recovery, "MAX_ROWS", "rows", "RECOVERY_LIMIT_EXCEEDED"),
        (recovery, "MAX_FILE", "file_bytes", "INVALID_RECOVERY_BUNDLE"),
        (recovery, "MAX_RECORD", "record_bytes", "RECOVERY_LIMIT_EXCEEDED"),
        (recovery, "MAX_STORE_OBJECTS", "objects", "RECOVERY_LIMIT_EXCEEDED"),
        (lifecycle, "MAX_POLICY_ROWS", "policy_rows", "LIFECYCLE_POLICY_HISTORY_MISMATCH"),
        (lifecycle, "MAX_POLICY", "policy_bytes", "INVALID_RECOVERY_BUNDLE"),
    ],
)
def test_each_ceiling_is_measured_and_enforced_on_both_sides(
    small, destination, monkeypatch, owner, name, usage, code
):
    used = small["receipt"]["usage"][usage]["used"]
    path = small["tmp"] / "over.owcp"
    monkeypatch.setattr(owner, name, used)
    if name != "MAX_FILE":  # Another capture time can change the length by a few bytes.
        assert recovery.checkpoint(small["admin"], small["store"], path)["usage"][usage] == {
            "used": used,
            "limit": used,
        }
        path.unlink()
    monkeypatch.setattr(owner, name, used // 2)
    with pytest.raises(WorkbenchError, match="^RECOVERY_LIMIT_EXCEEDED$"):
        recovery.checkpoint(small["admin"], small["store"], path)
    assert not path.exists() and not list(small["tmp"].glob(".checkpoint-*"))
    measured = recovery.checkpoint(small["admin"], small["store"], None)
    assert not measured["within_limits"] and measured["usage"][usage]["used"] > used // 2
    # Restore reads its ceilings from the same constants, before it touches the target.
    with pytest.raises(WorkbenchError, match=f"^{code}$"):
        recovery.restore(
            Database(destination["admin"]),
            small["path"],
            small["sha"],
            small["tmp"] / "root",
            **small["policy"],
        )
    assert not (small["tmp"] / "root").exists() and empty(destination["admin"])


def with_policy_rows(data, extra):
    """A file with more lifecycle items than the current policy."""
    parts = blocks(data)
    first = parts.index(recovery._json(["table", "lifecycle_items"]) + b"\n") + 1
    row = json.loads(parts[first])[1]
    added = [
        recovery.ROW + json.dumps(row | {"external_key": digest(b"%d" % i)}).encode() + b"]\n"
        for i in range(extra)
    ]
    trailer = json.loads(parts[-1])[1]
    trailer["rows"] += extra
    trailer["tables"]["lifecycle_items"] += extra
    parts[-1] = json.dumps(["end", trailer]).encode() + b"\n"
    return b"".join(parts[:first] + added + parts[first:])


@pytest.mark.parametrize(
    "ceiling", ["rows", "loaded-rows", "metadata", "objects", "policy-rows", "policy-bytes"]
)
def test_restore_refuses_a_file_over_a_ceiling_of_its_own(small, destination, monkeypatch, ceiling):
    """Ceilings on what the file holds, apart from those on the current policy file."""
    path = small["path"]
    if ceiling.startswith("policy"):
        current = json.loads(small["policy"]["policy_path"].read_bytes())["payload"]
        data = with_policy_rows(path.read_bytes(), 50)
        path.write_bytes(data)
        sha = digest(data)
        if ceiling == "policy-rows":
            rows = sum(len(table) for table in current["tables"].values())
            monkeypatch.setattr(lifecycle, "MAX_POLICY_ROWS", rows)
        else:
            limit = small["policy"]["policy_path"].stat().st_size
            monkeypatch.setattr(lifecycle, "MAX_POLICY", limit)
    else:
        sha = _rewrite(path, lambda payload: None)
        owner, name = {
            "rows": (recovery._Format2, "max_rows"),
            "loaded-rows": (recovery, "MAX_FORMAT2_ROWS"),
            "metadata": (recovery, "MAX_METADATA"),
            "objects": (recovery._Format2, "max_object_bytes"),
        }[ceiling]
        monkeypatch.setattr(owner, name, 1)
    with pytest.raises(WorkbenchError, match="^RECOVERY_LIMIT_EXCEEDED$"):
        recovery.restore(
            Database(destination["admin"]), path, sha, small["tmp"] / "root", **small["policy"]
        )
    assert not (small["tmp"] / "root").exists() and empty(destination["admin"])


def test_restore_keeps_the_evidence_budget_and_fills_only_an_empty_store(small, destination):
    root = small["tmp"] / "root"
    total = small["receipt"]["object_bytes"]
    arguments = (Database(destination["admin"]), small["path"], small["sha"], root)
    with pytest.raises(WorkbenchError, match="^EVIDENCE_BUDGET_EXHAUSTED$"):
        recovery.restore(*arguments, **small["policy"], max_bytes=total - 1)
    assert not root.exists()
    recovery.restore(*arguments, **small["policy"], max_bytes=total)

    store = EvidenceStore(small["tmp"] / "fill", max_bytes=4)
    with pytest.raises(WorkbenchError, match="^EVIDENCE_ADMISSION_UNSAFE$"):
        with store.admission(), store.fill_empty():
            pass
    with store.admission(exclusive=True), store.fill_empty() as add:
        assert add(b"abcd") == digest(b"abcd")
        with pytest.raises(WorkbenchError, match="^EVIDENCE_BUDGET_EXHAUSTED$"):
            add(b"e")
    with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_NOT_EMPTY$"):
        with store.admission(exclusive=True), store.fill_empty():
            pass


@needs_retrieval
def test_pending_retrieval_migration_refuses_during_a_capture(databases):
    admin = databases[2]["admin"]
    migrate_retrieval(admin)
    with psycopg.connect(admin) as capture:
        capture.execute("SELECT pg_advisory_xact_lock_shared(%s)", (database.CAPTURE_LOCK,))
        migrate_retrieval(admin)  # Nothing is pending.
        with psycopg.connect(admin, autocommit=True) as conn:
            last = conn.execute(
                "DELETE FROM ow.retrieval_migrations WHERE version="
                "(SELECT max(version) FROM ow.retrieval_migrations) RETURNING version,sha256"
            ).fetchone()
            try:
                with pytest.raises(WorkbenchError, match="^RECOVERY_CAPTURE_RUNNING$"):
                    migrate_retrieval(admin)
            finally:
                conn.execute("INSERT INTO ow.retrieval_migrations VALUES (%s,%s)", last)


def test_capture_that_starts_before_collection_locks_is_refused_at_once(small, monkeypatch):
    """A check before the lifecycle lock would miss this capture and then wait."""
    admin, store = small["roles"]["admin"], small["store"]
    original = Database.connect
    holding, release = threading.Event(), threading.Event()

    def shared():
        with EvidenceStore(store.root, read_only=True).admission():
            holding.set()
            release.wait(60)

    with psycopg.connect(admin, autocommit=True) as capture, ThreadPoolExecutor(1) as pool:

        def connect(self, *, lifecycle_exclusive=False):
            if lifecycle_exclusive:  # The capture gets its lock first.
                capture.execute("SELECT pg_advisory_lock_shared(%s)", (database.CAPTURE_LOCK,))
            return original(self, lifecycle_exclusive=lifecycle_exclusive)

        held = pool.submit(shared)
        try:
            assert holding.wait(60)
            monkeypatch.setattr(Database, "connect", connect)
            started = time.monotonic()
            with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_BUSY$"):
                garbage_collection.plan(
                    small["admin"], store, small["tmp"] / "race.owgc", operation_id="race"
                )
            assert time.monotonic() - started < evidence.ADMISSION_SECONDS / 2
        finally:
            release.set()
        held.result(60)


def test_cli_restore_applies_the_evidence_budget(small, destination):
    root = small["tmp"] / "root"
    policy = small["policy"]
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "osint_workbench.cli",
            "restore",
            "--file",
            str(small["path"]),
            "--sha256",
            small["sha"],
            "--policy-file",
            str(policy["policy_path"]),
            "--policy-sha256",
            policy["policy_sha"],
            "--minimum-policy-revision",
            str(policy["minimum_revision"]),
        ],
        env={
            **os.environ,
            "OW_RECOVERY_DSN": destination["admin"],
            "OW_EVIDENCE_ROOT": str(root),
            "OW_EVIDENCE_MAX_BYTES": "1",
        },
        capture_output=True,
        timeout=30,
    )
    assert json.loads(result.stderr) == {"error": "EVIDENCE_BUDGET_EXHAUSTED"}
    assert not root.exists()


@pytest.fixture
def products(databases, tmp_path):
    """A source with every kind of span: chunk, assertion quote and, if selected, vector."""
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    _fixture(writer, store, roles)
    writer.ingest(_input("Unchunked.", "bare"), b"bare", store)
    if not RETRIEVAL:
        return Database(roles["admin"]), roles, store
    with psycopg.connect(roles["admin"]) as conn:
        document, body = conn.execute(
            "SELECT document_id,body FROM ow.documents JOIN ow.assertions USING (document_id)"
        ).fetchone()
        space, generation = "c" * 64, uuid.uuid4()
        conn.execute("INSERT INTO ow.embedding_spaces VALUES (%s,'{}',2)", (space,))
        conn.execute(
            "INSERT INTO ow.retrieval_generations"
            "(generation_id,space_id,dimensions,corpus_sha256,status) "
            "VALUES (%s,%s,2,%s,'ready')",
            (generation, space, "d" * 64),
        )
        conn.execute("INSERT INTO ow.retrieval_members VALUES (%s,%s)", (generation, document))
        conn.execute(
            "INSERT INTO ow.retrieval_vectors VALUES "
            "(%s,%s,2,%s,0,0,10,%s,'[1,0]'::ow_vector.vector)",
            (generation, space, document, digest(body[:10].encode())),
        )
    return Database(roles["admin"]), roles, store


# Each statement leaves its row valid for the constraints and wrong for its document.
DAMAGE = {
    # No chunk or quote covers this document, so only its own digest can show the change.
    "documents": "UPDATE ow.documents SET body='Changed.' WHERE body='Unchunked.'",
    "chunks": "UPDATE ow.chunks SET body=overlay(body placing '#' from 1 for 1)",
    "chunk-digest": "UPDATE ow.chunks SET text_sha256=repeat('0',64)",
    "outside": "UPDATE ow.chunks SET start_offset=start_offset+1000,end_offset=end_offset+1000",
    "assertions": "UPDATE ow.assertions SET quote=overlay(quote placing '#' from 1 for 1)",
    "retrieval_vectors": "UPDATE ow.retrieval_vectors SET text_sha256=repeat('0',64)",
    # The digest of what a slice past the end would return.
    "vector-outside": "UPDATE ow.retrieval_vectors v SET end_offset=char_length(d.body)+5,"
    "start_offset=0,text_sha256=encode(sha256(convert_to(d.body,'UTF8')),'hex') "
    "FROM ow.documents d WHERE d.document_id=v.document_id",
}


@pytest.mark.parametrize("damage", DAMAGE)
def test_capture_refuses_a_value_that_does_not_match_its_document(products, tmp_path, damage):
    if not RETRIEVAL and "vector" in damage:
        pytest.skip("retrieval profile not selected")
    admin, roles, store = products
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute(DAMAGE[damage]).rowcount
    for path in (tmp_path / "bad.owcp", None):
        with pytest.raises(WorkbenchError, match="^RECOVERY_PROVENANCE_MISMATCH$"):
            recovery.checkpoint(admin, store, path)
    assert not (tmp_path / "bad.owcp").exists()


def test_restore_refuses_an_edited_body_quote_or_vector_span(products, tmp_path):
    admin, roles, store = products
    path = tmp_path / "products.owcp"
    recovery.checkpoint(admin, store, path)
    original = path.read_bytes()
    policy = policy_arguments(roles, path)
    edits = [("documents", "body"), ("assertions", "quote")]
    if RETRIEVAL:
        edits.append(("retrieval_vectors", "start_offset"))
    with isolated(roles, retrieval=RETRIEVAL) as target:
        for table, column in edits:
            parts = blocks(original)
            marker = parts.index(recovery._json(["table", table]) + b"\n")
            at = marker + 1
            if table == "documents":  # The one without chunks.
                while json.loads(parts[at])[1]["body"] != "Unchunked.":
                    at += 1
            row = json.loads(parts[at])[1]
            row[column] = row[column] + 1 if column == "start_offset" else "#" + row[column][1:]
            parts[at] = recovery.ROW + json.dumps(row).encode() + b"]\n"
            path.write_bytes(b"".join(parts))
            with pytest.raises(WorkbenchError, match="^RECOVERY_PROVENANCE_MISMATCH$"):
                recovery.restore(
                    Database(target["admin"]),
                    path,
                    digest(b"".join(parts)),
                    tmp_path / "never",
                    **policy,
                )
        path.write_bytes(original)
        recovery.restore(
            Database(target["admin"]), path, digest(original), tmp_path / "root", **policy
        )


def test_bodies_are_fetched_once_and_a_slow_statement_has_its_own_code(
    databases, destination, tmp_path, monkeypatch
):
    """Long documents with three chunks each: one fetch of a body serves all of them."""
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    for number in range(4):
        text = f"Länge {number} " + "Störung im Speicher. " * 48_000
        writer.ingest(_input(text[:1_000_000], str(number)), b"long %d" % number, store)
    with psycopg.connect(roles["admin"]) as conn:
        for document, body in conn.execute("SELECT document_id,body FROM ow.documents").fetchall():
            for ordinal in range(3):
                start, end = ordinal * 400, (ordinal + 1) * 400
                part = body[start:end]
                conn.execute(
                    "INSERT INTO ow.chunks(chunk_id,document_id,chunker,ordinal,start_offset,"
                    "end_offset,text_sha256,body) VALUES (%s,%s,'fixture:size=400',%s,%s,%s,%s,%s)",
                    (
                        digest(f"{document}{ordinal}".encode()),
                        document,
                        ordinal,
                        start,
                        end,
                        digest(part.encode()),
                        part,
                    ),
                )
    fetched = []
    execute = psycopg.Connection.execute

    def counting(self, query, *args, **kwargs):
        if str(query).startswith("SELECT body FROM ow.documents"):
            fetched.append(args[0])
        return execute(self, query, *args, **kwargs)

    monkeypatch.setattr(psycopg.Connection, "execute", counting)
    admin = Database(roles["admin"])
    path = tmp_path / "long.owcp"
    assert recovery.checkpoint(admin, store, None)["within_limits"]
    receipt = recovery.checkpoint(admin, store, path)
    recovery.restore(
        Database(destination["admin"]),
        path,
        receipt["sha256"],
        tmp_path / "root",
        **policy_arguments(roles, path),
    )
    # A measurement, a capture and a restore, each with one fetch for each document.
    assert len(fetched) == 3 * len(set(fetched)) == 12
    monkeypatch.setattr(recovery, "STATEMENT_TIMEOUT", "1ms")
    for target in (tmp_path / "slow.owcp", None):
        with pytest.raises(WorkbenchError, match="^RECOVERY_TIMEOUT$"):
            recovery.checkpoint(admin, store, target)
    assert not (tmp_path / "slow.owcp").exists()
    with isolated(roles, retrieval=RETRIEVAL) as target:
        with pytest.raises(WorkbenchError, match="^RECOVERY_TIMEOUT$"):
            recovery.restore(
                Database(target["admin"]),
                path,
                receipt["sha256"],
                tmp_path / "timed-out",
                **policy_arguments(roles, tmp_path / "long2.owcp"),
            )
    assert not (tmp_path / "timed-out").exists()
