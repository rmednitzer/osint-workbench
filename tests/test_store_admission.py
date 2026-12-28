"""Real local inode exclusion, ownership and connection-exit ordering."""

import os
import threading

import pytest

from osint_workbench import evidence
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest


def test_same_instance_thread_does_not_inherit_exclusive_admission(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    sha = store.put(b"synthetic evidence")
    monkeypatch.setattr(evidence, "ADMISSION_SECONDS", 0.03)
    errors = []

    def read():
        try:
            store.get(sha)
        except WorkbenchError as exc:
            errors.append(exc.code)

    with store.admission(exclusive=True):
        # A nested call in this thread uses the pinned root rather than locking
        # another descriptor against its own exclusive admission.
        assert store.get(sha) == b"synthetic evidence"
        thread = threading.Thread(target=read)
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive() and errors == ["EVIDENCE_STORE_BUSY"]
    assert store.get(sha) == b"synthetic evidence"


def test_independent_instance_and_alias_share_the_directory_inode(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    other = EvidenceStore(store.root / ".")
    monkeypatch.setattr(evidence, "ADMISSION_SECONDS", 0.03)
    with store.admission(exclusive=True):
        with pytest.raises(WorkbenchError, match="^EVIDENCE_STORE_BUSY$"):
            other.put(b"not admitted")
    assert other.get(other.put(b"admitted")) == b"admitted"


def test_one_readable_object_shows_a_usable_store_whatever_its_position(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    kept, lost = store.put(b"synthetic evidence"), digest(b"never stored")
    store.require_any([kept, lost])
    store.require_any([lost, kept])
    with pytest.raises(WorkbenchError, match="^EVIDENCE_UNAVAILABLE$"):
        store.require_any([lost, lost])


def test_upgrade_and_unowned_acceptance_fail_closed(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    with pytest.raises(WorkbenchError, match="^EVIDENCE_ADMISSION_REQUIRED$"):
        store.require_transaction(object())
    with store.admission():
        with pytest.raises(WorkbenchError, match="^EVIDENCE_ADMISSION_UNSAFE$"):
            with store.admission(exclusive=True):
                pass
        with pytest.raises(WorkbenchError, match="^EVIDENCE_ACCEPTANCE_REQUIRED$"):
            store.require_transaction(object())


@pytest.mark.parametrize("commit_failure", [False, True])
def test_connection_exit_precedes_release_and_failure_releases_root(tmp_path, commit_failure):
    store = EvidenceStore(tmp_path / "objects")
    events = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            store.require_transaction(self)
            events.append("connection-exit-with-store-admitted")
            if commit_failure:
                raise RuntimeError("synthetic commit acknowledgement failure")

        def close(self):
            store.require_transaction(self)
            events.append("connection-close-with-store-admitted")

    try:
        with store.acceptance(Connection()) as conn:
            store.require_transaction(conn)
    except RuntimeError:
        assert commit_failure
    assert events == [
        "connection-exit-with-store-admitted",
        "connection-close-with-store-admitted",
    ]
    with pytest.raises(WorkbenchError, match="^EVIDENCE_ADMISSION_REQUIRED$"):
        store.admitted_root()
    with EvidenceStore(store.root).admission(exclusive=True):
        pass


def test_cumulative_budget_preserves_dedup_and_refuses_new_bytes(tmp_path):
    store = EvidenceStore(tmp_path / "objects", max_bytes=6)
    sha = store.put(b"abc")
    store.put(b"def")
    assert store.put(b"abc") == sha
    with pytest.raises(WorkbenchError, match="^EVIDENCE_BUDGET_EXHAUSTED$"):
        store.put(b"g")
    assert store.get(sha) == b"abc"


def test_reuse_after_allocation_race_syncs_both_directories(tmp_path, monkeypatch):
    data = b"one object"
    store = EvidenceStore(tmp_path / "objects", max_bytes=len(data))
    other = EvidenceStore(store.root, max_bytes=len(data))
    allocate = store._allocation
    fsync = os.fsync
    synced = []
    published = []

    def observe(fd):
        fsync(fd)
        synced.append(os.fstat(fd))

    def publish_before_lock(size, sha):
        # A second writer wins between the first lookup and taking the lock.
        published.append(other.put(data))
        synced.clear()
        return allocate(size, sha)

    monkeypatch.setattr(store, "_allocation", publish_before_lock)
    monkeypatch.setattr(os, "fsync", observe)
    sha = store.put(data)
    assert published == [sha]
    shard = store.root / sha[:2]
    assert any(os.path.samestat(info, shard.stat()) for info in synced)
    assert any(os.path.samestat(info, store.root.stat()) for info in synced)
    assert store.get(sha) == data


@pytest.mark.parametrize("same", [False, True])
def test_independent_writers_cannot_overbook_budget(tmp_path, same):
    root = tmp_path / "objects"
    stores = [EvidenceStore(root, max_bytes=3), EvidenceStore(root, max_bytes=3)]
    barrier, results = threading.Barrier(2), []

    def write(store, value):
        barrier.wait(timeout=5)
        try:
            store.put(value)
            results.append("stored")
        except WorkbenchError as error:
            results.append(error.code)

    threads = [
        threading.Thread(target=write, args=(s, v))
        for s, v in zip(stores, (b"abc", b"abc" if same else b"def"), strict=True)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    expected = ["stored", "stored"] if same else ["EVIDENCE_BUDGET_EXHAUSTED", "stored"]
    assert sorted(results) == expected
