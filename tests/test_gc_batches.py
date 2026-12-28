"""Private, separately reviewed batches of old orphan objects."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from osint_workbench import garbage_collection as gc
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from tests.test_garbage_collection import orphan
from tests.test_lifecycle import change
from tests.test_recovery import _input

pytestmark = pytest.mark.integration


def test_cli_batch_in_store_above_whole_inventory_limit(databases, tmp_path):
    writer, _, roles = databases
    store = EvidenceStore(tmp_path / "objects")
    kept = writer.ingest(_input(), b"retained", store)
    change(Database(roles["lifecycle"]), kept, "hold", hold_id="keep")
    for f in store.root.glob("*/*"):
        os.utime(f, ns=(1, 1))
    # Populate young objects directly to avoid a whole-store budget scan per put.
    for i in range(10_001):
        data = str(i).encode()
        key = digest(data)
        shard = store.root / key[:2]
        shard.mkdir(mode=0o700, exist_ok=True)
        (shard / key).write_bytes(data)
    _, old = orphan(store)
    path = tmp_path / "batch.owgc"
    env = dict(os.environ, OW_GC_DSN=roles["admin"], OW_EVIDENCE_ROOT=str(store.root))
    command = [sys.executable, "-m", "osint_workbench.cli", "gc"]

    def run(*args):
        return subprocess.run(command + list(args), env=env, capture_output=True, text=True)

    args = ["plan", "--file", str(path), "--operation-id", "one"]
    assert run(*args).returncode == 1 and not path.exists()
    result = run(*args, "--batch")
    assert result.returncode == 0 and not result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["objects"] == 1 and receipt["more"] is False
    assert old.exists()
    applied = run(
        "apply",
        "--file",
        str(path),
        "--sha256",
        receipt["sha256"],
        "--journal",
        str(tmp_path / "journal"),
    )
    assert applied.returncode == 0 and json.loads(applied.stdout)["objects"] == 1
    assert not old.exists()
    assert len(list(store.root.glob("*/*"))) == 10_003


def test_pages_can_be_reviewed_first_and_applied_independently(databases, tmp_path, monkeypatch):
    _, _, roles = databases
    admin, store = Database(roles["admin"]), EvidenceStore(tmp_path / "objects")
    keys = sorted(orphan(store, bytes([i]) * 5)[0] for i in range(5))
    # The next item would exceed the byte limit. Do not lose that item or
    # depend on scandir order. Keep the original age cutoff across batches.
    monkeypatch.setattr(gc, "MAX_BYTES", 10)
    pages = []
    after = {}
    for i in range(3):
        path = tmp_path / f"part-{i}.owgc"
        result = gc.plan(admin, store, path, operation_id=f"part-{i}", batch=True, **after)
        payload = json.loads(path.read_bytes())["payload"]
        assert [o["sha256"] for o in payload["objects"]] == keys[2 * i : 2 * i + 2]
        assert result["more"] == payload["more"] == (i < 2)
        assert payload["after_plan_sha256"] == after.get("previous_sha")
        if not i:
            started = payload["started_ns"]
        assert payload["started_ns"] == started
        pages.append((path, result["sha256"], tmp_path / f"journal-{i}"))
        after = dict(after_plan=path, previous_sha=result["sha256"])
    assert len(list(store.root.glob("*/*"))) == 5
    with pytest.raises(WorkbenchError, match="GC_INVALID_CONTINUATION"):
        gc.plan(admin, store, tmp_path / "extra", operation_id="extra", batch=True, **after)
    for path, sha, journal in reversed(pages):
        assert not gc.apply(admin, store, path, sha, journal)["resumed"]
        assert gc.apply(admin, store, path, sha, journal)["resumed"]
    assert not list(store.root.glob("*/*"))


def test_entry_bound_and_continuation_recheck_prior_context(databases, tmp_path, monkeypatch):
    writer, _, roles = databases
    admin, store = Database(roles["admin"]), EvidenceStore(tmp_path / "objects")
    doc = writer.ingest(_input(), b"kept", store)
    for key in (b"first", b"second", b"third"):
        orphan(store, key)
    monkeypatch.setattr(gc, "MAX_FILES", 2)  # one shard and one file
    first = tmp_path / "first.owgc"
    receipt = gc.plan(admin, store, first, operation_id="one", batch=True)
    assert receipt["more"] and receipt["objects"] == 1
    args = dict(operation_id="two", batch=True, after_plan=first, previous_sha=receipt["sha256"])
    out = tmp_path / "second.owgc"
    for overrides, code in (
        ({"batch": False}, "GC_INVALID_CONTINUATION"),
        ({"previous_sha": None}, "GC_INVALID_CONTINUATION"),
        ({"minimum_age_seconds": 3600}, "GC_INVALID_CONTINUATION"),
        ({"previous_sha": "0" * 64}, "RECOVERY_DIGEST_MISMATCH"),
    ):
        with pytest.raises(WorkbenchError, match=code):
            gc.plan(admin, store, out, **{**args, **overrides})
    with pytest.raises(WorkbenchError, match="GC_STORE_CHANGED"):
        gc.plan(admin, EvidenceStore(tmp_path / "other"), out, **args)
    assert not out.exists()
    gc.apply(admin, store, first, receipt["sha256"], tmp_path / "journal")
    second = gc.plan(admin, store, out, **args)
    assert second["more"] and second["objects"] == 1
    change(Database(roles["lifecycle"]), doc, "hold", hold_id="new")
    with pytest.raises(WorkbenchError, match="GC_STALE_PLAN"):
        gc.plan(
            admin,
            store,
            tmp_path / "third",
            operation_id="three",
            batch=True,
            after_plan=out,
            previous_sha=second["sha256"],
        )
    journal = tmp_path / "second-journal"
    with pytest.raises(WorkbenchError, match="GC_STALE_PLAN"):
        gc.apply(admin, store, out, second["sha256"], journal)
    assert not journal.exists()


def test_partial_plan_cannot_hide_unsafe_or_oversized_inventory(databases, tmp_path, monkeypatch):
    _, _, roles = databases
    admin, store = Database(roles["admin"]), EvidenceStore(tmp_path / "objects")
    files = sorted(orphan(store, key) for key in (b"a", b"b", b"c"))
    monkeypatch.setattr(gc, "MAX_BYTES", 1)
    path = tmp_path / "page"
    last = files[-1][1]
    hardlink = tmp_path / "linked"
    os.link(last, hardlink)
    with pytest.raises(WorkbenchError, match="GC_UNSAFE_OBJECT"):
        gc.plan(admin, store, path, operation_id="part", batch=True)
    hardlink.unlink()
    with monkeypatch.context() as cap:
        cap.setattr(gc, "MAX_STORE_OBJECTS", 2)
        with pytest.raises(WorkbenchError, match="GC_LIMIT_EXCEEDED"):
            gc.plan(admin, store, path, operation_id="part", batch=True)
    assert not path.exists()
    first = gc.plan(admin, store, path, operation_id="part", batch=True)
    assert first["more"] and first["bytes"] == 1


def test_fixed_cutoff_and_new_reference_without_a_revision_change(databases, tmp_path, monkeypatch):
    writer, _, roles = databases
    admin, store = Database(roles["admin"]), EvidenceStore(tmp_path / "objects")
    values = sorted((b"a", b"b", b"c"), key=digest)
    for data in values[:2]:
        orphan(store, data)
    young = store.put(values[-1])
    monkeypatch.setattr(gc, "MAX_BYTES", 1)
    first, second = tmp_path / "first", tmp_path / "second"
    receipt = gc.plan(admin, store, first, operation_id="one", batch=True)
    started = json.loads(first.read_bytes())["payload"]["started_ns"]
    monkeypatch.setattr(gc, "time", SimpleNamespace(time_ns=lambda: started + 2 * 86400 * 10**9))
    args = dict(batch=True, after_plan=first, previous_sha=receipt["sha256"])
    result = gc.plan(admin, store, second, operation_id="two", **args)
    payload = json.loads(second.read_bytes())["payload"]
    assert payload["created_ns"] > payload["started_ns"]
    assert [o["sha256"] for o in payload["objects"]] == [digest(values[1])]
    assert not result["more"]  # The youngest file has aged into a fresh scan only.
    writer.ingest(_input(), values[1], store)
    with pytest.raises(WorkbenchError, match="GC_STALE_PLAN"):
        gc.plan(admin, store, tmp_path / "repeat", operation_id="repeat", **args)
    with pytest.raises(WorkbenchError, match="GC_STALE_PLAN"):
        gc.apply(admin, store, second, result["sha256"], tmp_path / "journal")
    assert store.get(young) == values[-1]
    assert store.get(digest(values[1])) == values[1]
