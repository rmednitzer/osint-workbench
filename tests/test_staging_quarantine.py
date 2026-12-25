"""Killed writers leave staging files; one command clears them and nothing else."""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys

import pytest

from osint_workbench import evidence
from osint_workbench import garbage_collection as gc
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.text import digest
from tests.test_recovery import _input

# The child stops inside the real writer, next to the real link, and waits to be killed.
WRITER = """
import json, os, pathlib, sys, time
from osint_workbench.database import Database
from osint_workbench.evidence import EvidenceStore
from tests.test_recovery import _input

point, root, shared = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3] == "shared"
real = os.link
def stop(*args, **kwargs):
    if point == "after":
        real(*args, **kwargs)
    print("ready", flush=True)
    time.sleep(60)
os.link = stop
store = EvidenceStore(root, shared_group=os.getegid() if shared else None)
if "OW_CHILD_DSN" in os.environ:
    Database(os.environ["OW_CHILD_DSN"]).ingest(_input("Killed writer."), b"killed raw", store)
else:
    store.put(b"killed raw")
"""

# The child runs the real command and kills itself next to one real step of it.
COMMAND = """
import os, pathlib, signal, sys
from osint_workbench import garbage_collection as gc
from osint_workbench.evidence import EvidenceStore

point, root, journal = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
when, step = point.split("-")
def wrap(module, name, matches):
    real = getattr(module, name)
    def call(*args, **kwargs):
        hit = matches(args)
        if hit and when == "before":
            os.kill(os.getpid(), signal.SIGKILL)
        value = real(*args, **kwargs)
        if hit and when == "after":
            os.kill(os.getpid(), signal.SIGKILL)
        return value
    setattr(module, name, call)
named = lambda name: lambda args: pathlib.Path(args[0]).name == name
staged = lambda args: str(args[0]).startswith(".staging-")
if step == "mkdir":
    wrap(os, "mkdir", lambda args: args[0] == journal)
elif step == "intent":
    wrap(gc, "_write_new", named("intent.json"))
elif step == "copy":
    wrap(gc, "_write_new", lambda args: ".staging-" in args[0].name)
elif step == "unlink":
    wrap(os, "unlink", staged)
elif step == "complete":
    wrap(gc, "_write_new", named("complete.json"))
gc.quarantine_staging(EvidenceStore(root, read_only=True), journal)
"""


def killed(store, point, *, dsn=None, shared=False, while_alive=None):
    env = dict(os.environ, PYTHONPATH=os.getcwd())
    env.pop("OW_CHILD_DSN", None)
    if dsn:
        env["OW_CHILD_DSN"] = dsn
    child = subprocess.Popen(
        [sys.executable, "-c", WRITER, point, str(store.root), "shared" if shared else "private"],
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert child.stdout.readline() == "ready\n"
        if while_alive:
            while_alive()
    finally:
        child.kill()
        assert child.wait(10) == -signal.SIGKILL
        child.stdout.close()


def staged(store):
    return sorted(store.root.glob("*/.staging-*"))


def snapshot(root):
    """Everything an operator could notice as a change, without following links.

    The size of a directory depends on its entries on some filesystems, such as tmpfs.
    """
    return {
        str(path.relative_to(root)): (
            info.st_mode,
            info.st_uid,
            info.st_ino,
            None if stat.S_ISDIR(info.st_mode) else info.st_size,
        )
        for path in root.rglob("*")
        for info in [path.lstat()]
    }


def plant(store, shard="ab", name="1", data=b"partial", mode=0o600):
    directory = store.root / shard
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / (".staging-" + name.rjust(32, "0"))
    path.write_bytes(data)
    path.chmod(mode)
    return path


@pytest.mark.integration
@pytest.mark.parametrize("point", ["before", "after"])
def test_killed_writer_blocks_until_cleared(databases, tmp_path, monkeypatch, point):
    writer, _, roles = databases
    monkeypatch.setattr(evidence, "ADMISSION_SECONDS", 0.2)
    store = EvidenceStore(tmp_path / "objects")
    journal = tmp_path / "journal"

    def live_writer_keeps_its_file():
        before = snapshot(store.root)
        with pytest.raises(WorkbenchError, match="EVIDENCE_STORE_BUSY"):
            gc.quarantine_staging(store, journal)
        assert snapshot(store.root) == before and staged(store) and not journal.exists()

    killed(store, point, dsn=roles["writer"], while_alive=live_writer_keeps_its_file)
    [left] = staged(store)
    content = left.read_bytes()
    assert content == b"killed raw"
    assert left.stat().st_nlink == (1 if point == "before" else 2)
    with pytest.raises(WorkbenchError, match="EVIDENCE_BUDGET_UNAVAILABLE"):
        writer.ingest(_input("After the crash."), b"new raw", store)
    with pytest.raises(WorkbenchError, match="GC_UNEXPECTED_ENTRY|GC_UNSAFE_OBJECT"):
        gc.plan(Database(roles["admin"]), store, tmp_path / "refused", operation_id="refused")

    result = gc.quarantine_staging(store, journal)

    assert result["status"] == "completed" and not result["resumed"]
    assert (result["quarantined"], result["unlinked"]) == ((1, 0) if point == "before" else (0, 1))
    assert not staged(store)
    copy = journal / (left.parent.name + left.name)
    if point == "before":
        assert copy.read_bytes() == content and copy.stat().st_mode & 0o777 == 0o600
        assert result["quarantined_bytes"] == len(content)
    else:
        target = store.root / left.parent.name / digest(content)
        assert target.read_bytes() == content and target.stat().st_nlink == 1
        assert not copy.exists()
    assert journal.stat().st_mode & 0o777 == 0o700
    assert str(tmp_path) not in json.dumps(result)
    writer.ingest(_input("After the crash."), b"new raw", store)
    gc.plan(Database(roles["admin"]), store, tmp_path / "plan", operation_id="resumed")


def test_shared_store_keeps_modes_and_clears_published_mode(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    root.chmod(0o2750)
    store = EvidenceStore(root, shared_group=os.getegid())
    killed(store, "after", shared=True)
    before = {k: v for k, v in snapshot(root).items() if ".staging-" not in k}
    result = gc.quarantine_staging(EvidenceStore(root, read_only=True), tmp_path / "journal")
    assert result["status"] == "completed" and result["unlinked"] == 1
    assert snapshot(root) == before
    assert store.put(b"after the crash")


@pytest.mark.parametrize(
    "point",
    [
        "before-mkdir",
        "after-mkdir",
        "before-intent",
        "after-intent",
        "before-copy",
        "after-copy",
        "before-unlink",
        "after-unlink",
        "before-complete",
        "after-complete",
    ],
)
def test_crash_of_the_command_and_second_start(tmp_path, point):
    store = EvidenceStore(tmp_path / "objects")
    journal = tmp_path / "journal"
    killed(store, "after")
    published = digest(b"killed raw")
    partial = plant(store)
    command = subprocess.run(
        [sys.executable, "-c", COMMAND, point, str(store.root), str(journal)], timeout=60
    )
    assert command.returncode == -signal.SIGKILL
    # No crash point loses bytes: each is still in the store or in the journal.
    copy = journal / ("ab" + partial.name)
    assert partial.exists() or copy.read_bytes() == b"partial"
    assert store.get(published) == b"killed raw"

    if point in ("after-mkdir", "before-intent"):
        # Without a durable intent nothing has changed; a new journal is safe.
        assert len(staged(store)) == 2
        with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_INCOMPLETE"):
            gc.quarantine_staging(store, journal)
        journal = tmp_path / "second"
    result = gc.quarantine_staging(store, journal)

    assert result["status"] == "completed"
    assert result["resumed"] == (point not in ("before-mkdir", "after-mkdir", "before-intent"))
    assert (result["unlinked"], result["quarantined"]) == (1, 1)
    assert (journal / ("ab" + partial.name)).read_bytes() == b"partial"
    assert not staged(store) and store.get(published) == b"killed raw"
    assert store.put(b"after the crash")
    again = gc.quarantine_staging(store, journal)
    assert again["resumed"] and again["intent_sha256"] == result["intent_sha256"]


def test_unsafe_entries_stay_untouched_and_are_reported(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    kept = store.put(b"committed")
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside")
    shard = store.root / "ab"
    shard.mkdir(mode=0o700, exist_ok=True)
    (shard / (".staging-" + "a" * 32)).symlink_to(outside)
    (shard / (".staging-" + "b" * 32)).mkdir()
    os.mkfifo(shard / (".staging-" + "c" * 32))
    (shard / ".staging-short").write_bytes(b"foreign name")
    (store.root / "foreign").write_bytes(b"foreign name")
    (store.root / "cd").symlink_to(tmp_path)
    plant(store, name="d", mode=0o660)
    os.link(plant(store, name="e"), tmp_path / "second-name")  # partner outside
    other = plant(store, name="f", data=b"other shard")
    elsewhere = store.root / "ef"
    elsewhere.mkdir()
    os.link(other, elsewhere / ("ef" + "0" * 62))  # partner in another shard
    wrong = plant(store, name="10", data=b"not that object")
    os.link(wrong, shard / ("ab" + "1" * 62))  # partner name does not match bytes
    owned = plant(store, name="11")
    if os.geteuid() == 0:
        os.chown(owned, 65534, -1)
    else:
        owned.chmod(0o200 | 0o020)  # an unprivileged test cannot give a file away
    safe = plant(store, name="12", data=b"safe")
    before = snapshot(store.root)
    del before["ab/" + safe.name]

    result = gc.quarantine_staging(store, tmp_path / "journal")

    assert result["status"] == "incomplete" and result["quarantined"] == 1
    assert result["remaining"] == 0
    owner = "STAGING_UNEXPECTED_OWNER" if os.geteuid() == 0 else "STAGING_UNEXPECTED_MODE"
    expected = {
        "STAGING_UNEXPECTED_TYPE": 4,
        "STAGING_UNEXPECTED_NAME": 2,
        "STAGING_UNEXPECTED_MODE": 1,
        "STAGING_UNEXPECTED_LINK": 3,
        "STAGING_OBJECT_MISMATCH": 1,
    }
    expected[owner] = expected.get(owner, 0) + 1
    assert result["refused"] == expected
    assert snapshot(store.root) == before
    assert store.get(kept) == b"committed" and outside.read_bytes() == b"outside"


def test_only_the_store_owner_may_run(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    plant(store)
    before = snapshot(store.root)
    other = os.geteuid() + 1
    monkeypatch.setattr(os, "geteuid", lambda: other)
    with pytest.raises(WorkbenchError, match="STAGING_STORE_OWNER_REQUIRED"):
        gc.quarantine_staging(store, tmp_path / "journal")
    assert snapshot(store.root) == before and not (tmp_path / "journal").exists()


def test_bounded_run_reports_what_remains(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    plant(store, name="1")
    plant(store, name="2")
    monkeypatch.setattr(gc, "MAX_STAGING", 1)
    first = gc.quarantine_staging(store, tmp_path / "first")
    assert (first["quarantined"], first["remaining"], first["status"]) == (1, 1, "incomplete")
    second = gc.quarantine_staging(store, tmp_path / "second")
    assert (second["quarantined"], second["status"]) == (1, "completed")


def test_journal_cannot_direct_the_command_at_an_object(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    sha = store.put(b"committed")
    plant(store)
    journal = tmp_path / "journal"
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_INSIDE_STORE"):
        gc.quarantine_staging(store, store.root / "journal")
    gc.quarantine_staging(store, journal)
    (journal / "complete.json").unlink()
    payload = json.loads((journal / "intent.json").read_bytes())["payload"]
    payload["entries"][0].update(name=sha, shard=sha[:2])
    (journal / "intent.json").write_bytes(gc._envelope(payload))
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_MISMATCH"):
        gc.quarantine_staging(store, journal)
    assert store.get(sha) == b"committed"
    (journal / "intent.json").write_bytes(b"{}")
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_MISMATCH"):
        gc.quarantine_staging(store, journal)
    journal.chmod(0o750)
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_UNSAFE"):
        gc.quarantine_staging(store, journal)


def test_entry_that_differs_from_the_intent_stays(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    partial = plant(store)
    command = subprocess.run(
        [sys.executable, "-c", COMMAND, "after-intent", str(store.root), str(tmp_path / "j")],
        timeout=60,
    )
    assert command.returncode == -signal.SIGKILL
    partial.write_bytes(b"replaced")
    with pytest.raises(WorkbenchError, match="STAGING_ENTRY_CHANGED"):
        gc.quarantine_staging(store, tmp_path / "j")
    assert partial.read_bytes() == b"replaced"


def test_resume_keeps_the_last_name_of_an_object_in_the_store(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    killed(store, "after")
    command = subprocess.run(
        [sys.executable, "-c", COMMAND, "after-intent", str(store.root), str(tmp_path / "j")],
        timeout=60,
    )
    assert command.returncode == -signal.SIGKILL
    sha = digest(b"killed raw")
    (store.root / sha[:2] / sha).rename(tmp_path / "moved")
    with pytest.raises(WorkbenchError, match="STAGING_ENTRY_CHANGED"):
        gc.quarantine_staging(store, tmp_path / "j")
    assert staged(store)


def interrupted(store, journal, point):
    command = subprocess.run(
        [sys.executable, "-c", COMMAND, point, str(store.root), str(journal)], timeout=60
    )
    assert command.returncode == -signal.SIGKILL


@pytest.mark.parametrize("change", ["extra-link-pair", "extra-link-single", "other-store"])
def test_resume_refuses_what_differs_from_the_intent(tmp_path, change):
    store = EvidenceStore(tmp_path / "objects")
    if change == "extra-link-pair":
        killed(store, "after")
    else:
        plant(store)
    [left] = staged(store)
    interrupted(store, tmp_path / "j", "after-intent")
    code = "STAGING_ENTRY_CHANGED"
    if change == "other-store":
        store.root.rename(tmp_path / "old")
        shutil.copytree(tmp_path / "old", store.root)
        code = "STAGING_STORE_CHANGED"
    else:
        os.link(left, tmp_path / "extra")
    with pytest.raises(WorkbenchError, match=code):
        gc.quarantine_staging(store, tmp_path / "j")
    assert staged(store) == [left]


@pytest.mark.parametrize(
    ("damage", "code"),
    [("removed", "STAGING_ENTRY_CHANGED"), ("altered", "STAGING_JOURNAL_MISMATCH")],
)
def test_resume_never_reports_bytes_that_are_nowhere(tmp_path, damage, code):
    store = EvidenceStore(tmp_path / "objects")
    left = plant(store)
    journal = tmp_path / "j"
    interrupted(store, journal, "after-unlink")
    copy = journal / ("ab" + left.name)
    if damage == "removed":
        copy.unlink()
    else:
        copy.write_bytes(b"other")
    with pytest.raises(WorkbenchError, match=code):
        gc.quarantine_staging(store, journal)
    assert not (journal / "complete.json").exists()


def test_completion_receipt_must_match_the_intent(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    plant(store)
    journal = tmp_path / "j"
    gc.quarantine_staging(store, journal)
    receipt = json.loads((journal / "complete.json").read_bytes())["payload"]
    receipt["quarantined"] = 2
    (journal / "complete.json").write_bytes(gc._envelope(receipt))
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_MISMATCH"):
        gc.quarantine_staging(store, journal)


@pytest.mark.parametrize("descending", [False, True])
def test_pair_and_link_findings_do_not_depend_on_scan_order(tmp_path, monkeypatch, descending):
    store = EvidenceStore(tmp_path / "objects")
    shard = store.root / "ab"
    shard.mkdir(mode=0o700)
    # A refused pair, and a pair with a third link outside the store.
    os.link(plant(store, name="1", mode=0o660), shard / ("ab" + "1" * 62))
    data = b"three links"
    third = plant(store, shard=digest(data)[:2], name="2", data=data)
    os.link(third, third.parent / digest(data))
    os.link(third, tmp_path / "outside")
    real = os.scandir

    class Ordered(list):
        def __enter__(self):
            return iter(self)

        def __exit__(self, *error):
            return False

    def scandir(path):
        with real(path) as entries:
            return Ordered(sorted(entries, key=lambda e: e.name, reverse=descending))

    monkeypatch.setattr(os, "scandir", scandir)
    before = snapshot(store.root)
    result = gc.quarantine_staging(store, tmp_path / "j")
    assert result["refused"] == {"STAGING_UNEXPECTED_MODE": 1, "STAGING_UNEXPECTED_LINK": 1}
    assert (result["unlinked"], result["quarantined"]) == (0, 0)
    assert snapshot(store.root) == before


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("mode", "STAGING_UNEXPECTED_MODE"),
        ("link", "STAGING_UNEXPECTED_LINK"),
        ("size", "STAGING_UNEXPECTED_SIZE"),
    ],
)
def test_completed_is_not_reported_while_the_lock_blocks_writes(tmp_path, fault, code):
    store = EvidenceStore(tmp_path / "objects")
    store.put(b"committed")
    lock = store.root / evidence.ALLOCATION_LOCK
    if fault == "mode":
        lock.chmod(0o640)
    elif fault == "link":
        os.link(lock, tmp_path / "second")
    else:
        lock.write_bytes(b"x")
    with pytest.raises(WorkbenchError, match="EVIDENCE_BUDGET_UNAVAILABLE"):
        store.put(b"blocked")
    result = gc.quarantine_staging(store, tmp_path / "j")
    assert result["status"] == "incomplete" and result["refused"] == {code: 1}


def test_foreign_owner_of_lock_and_shard_is_refused(tmp_path, monkeypatch):
    store = EvidenceStore(tmp_path / "objects")
    store.put(b"committed")
    root = os.open(store.root, os.O_RDONLY | os.O_DIRECTORY)
    other = os.geteuid() + 1
    # An unprivileged test cannot give files away, so the caller differs instead.
    monkeypatch.setattr(os, "geteuid", lambda: other)
    try:
        assert gc._scan_staging(root) == ([], {"STAGING_UNEXPECTED_OWNER": 2}, 0)
    finally:
        os.close(root)


def test_setgid_parent_of_the_journal(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    plant(store)
    parent = tmp_path / "setgid"
    parent.mkdir()
    parent.chmod(0o2700)
    first = gc.quarantine_staging(store, parent / "j")
    assert (parent / "j").stat().st_mode & 0o7777 == 0o2700
    assert first["status"] == "completed"
    assert gc.quarantine_staging(store, parent / "j")["resumed"]


def test_unreadable_entries_do_not_stop_the_rest(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    unreadable = plant(store, name="1", mode=0o200)
    plant(store, name="2")
    closed = store.root / "cd"
    closed.mkdir()
    closed.chmod(0o000)
    result = gc.quarantine_staging(store, tmp_path / "j")
    assert result["quarantined"] == 1 and staged(store) == [unreadable]
    assert result["refused"] == {"STAGING_UNREADABLE": 1, "STAGING_UNEXPECTED_MODE": 1}


@pytest.mark.parametrize("parent", ["symlink", "absent"])
def test_unusable_journal_parent_leaves_nothing_behind(tmp_path, parent):
    store = EvidenceStore(tmp_path / "objects")
    left = plant(store)
    if parent == "symlink":
        (tmp_path / "real").mkdir()
        (tmp_path / "symlink").symlink_to(tmp_path / "real")
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_PARENT_UNSAFE"):
        gc.quarantine_staging(store, tmp_path / parent / "j")
    assert left.exists() and not list(tmp_path.glob("real/*"))


def test_failed_journal_write_keeps_the_file_and_resumes(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    left = plant(store, data=b"x" * 65536)
    # A real write failure of the copy: the kernel refuses files above the limit.
    limited = (
        "import resource, sys; resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096));"
        "from osint_workbench.cli import main; main()"
    )
    command = subprocess.run(
        [sys.executable, "-c", limited, "staging", "quarantine", "--journal", str(tmp_path / "j")],
        capture_output=True,
        text=True,
        env=dict(os.environ, OW_EVIDENCE_ROOT=str(store.root)),
        timeout=60,
    )
    assert command.returncode == 1
    assert json.loads(command.stderr) == {"error": "STAGING_JOURNAL_WRITE_FAILED"}
    assert left.stat().st_size == 65536
    assert gc.quarantine_staging(store, tmp_path / "j")["status"] == "completed"


def test_journal_of_another_command_is_named(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    journal = tmp_path / "gc-journal"
    gc._journal(journal, "0" * 64)
    with pytest.raises(WorkbenchError, match="STAGING_JOURNAL_MISMATCH"):
        gc.quarantine_staging(store, journal)


def test_command_line_exit_and_output(tmp_path):
    store = EvidenceStore(tmp_path / "objects")
    plant(store)
    env = dict(os.environ, OW_EVIDENCE_ROOT=str(store.root))

    def run(journal):
        return subprocess.run(
            [sys.executable, "-m", "osint_workbench.cli", "staging", "quarantine", "--journal"]
            + [str(tmp_path / journal)],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    done = run("first")
    assert done.returncode == 0 and json.loads(done.stdout)["quarantined"] == 1
    (store.root / "foreign").write_bytes(b"x")
    refused = run("second")
    assert refused.returncode == 1
    assert json.loads(refused.stdout)["refused"] == {"STAGING_UNEXPECTED_NAME": 1}
    assert str(tmp_path) not in done.stdout + refused.stdout + refused.stderr
