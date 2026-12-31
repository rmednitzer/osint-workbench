"""Explicit, bounded cleanup of orphan objects and abandoned staging files.

Never purges retained database records.
"""

import heapq
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from .contracts import Digest, Identifier, StrictModel
from .errors import WorkbenchError
from .evidence import ALLOCATION_LOCK, MAX_OBJECT, MAX_STORE_OBJECTS, EvidenceStore
from .lifecycle import _authorize
from .recovery import _history, _json, _read_envelope, _write_new, refuse_during_capture
from .text import digest

MAX_FILES = 10_000
MAX_REFERENCES = 100_000
MAX_BYTES = 64 * 1024 * 1024
MAX_PLAN = 8 * 1024 * 1024
MIN_AGE = 3600
MAX_STAGING = 1000
MAX_STAGING_JOURNAL = 1024 * 1024
STAGING_NAME = r"\.staging-[0-9a-f]{32}"


class Object(StrictModel):
    sha256: Digest
    device: int = Field(ge=0)
    inode: int = Field(ge=0)
    size: int = Field(ge=0, le=MAX_OBJECT)
    mtime_ns: int = Field(ge=0)
    ctime_ns: int = Field(ge=0)


class _Plan(StrictModel):
    kind: Literal["orphan_gc"] = "orphan_gc"
    operation_id: Identifier
    dataset_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    policy_revision: int = Field(ge=0)
    created_ns: int = Field(ge=0)
    minimum_age_seconds: int = Field(ge=MIN_AGE, le=31 * 86400)
    root_device: int = Field(ge=0)
    root_inode: int = Field(ge=0)
    references_sha256: Digest
    objects: list[Object] = Field(max_length=MAX_FILES)


class Plan(_Plan):
    format: Literal[1] = 1


class BatchPlan(_Plan):
    format: Literal[2] = 2
    started_ns: int = Field(ge=0)
    after_plan_sha256: Digest | None
    more: bool


def _identity(info, sha):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise WorkbenchError("GC_UNSAFE_OBJECT")
    return Object(
        sha256=sha,
        device=info.st_dev,
        inode=info.st_ino,
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
        ctime_ns=info.st_ctime_ns,
    )


def _state(conn):
    _authorize(conn)
    _history(conn)  # Unknown schema/profile tables fail closed: references may have changed.
    if conn.execute(
        "SELECT 1 FROM pg_class WHERE oid IN ('ow.snapshots'::regclass, "
        "'ow.collection_runs'::regclass, 'ow.collection_state'::regclass) AND relrowsecurity"
    ).fetchone():
        raise WorkbenchError("GC_UNSUPPORTED_ROW_SECURITY")
    control = conn.execute("SELECT dataset_id,revision FROM ow.lifecycle_control").fetchone()
    rows = conn.execute(
        "SELECT sha FROM (SELECT raw_sha256 AS sha FROM ow.snapshots UNION "
        "SELECT text_sha256 FROM ow.snapshots UNION SELECT raw_sha256 FROM ow.collection_runs "
        "WHERE raw_sha256 IS NOT NULL UNION SELECT raw_sha256 FROM ow.collection_state "
        "WHERE raw_sha256 IS NOT NULL) refs ORDER BY sha LIMIT %s",
        (MAX_REFERENCES + 1,),
    ).fetchall()
    if len(rows) > MAX_REFERENCES:
        raise WorkbenchError("GC_LIMIT_EXCEEDED")
    refs = {row["sha"] for row in rows}
    return str(control["dataset_id"]), control["revision"], refs


def _open_root(store):
    return os.dup(store.admitted_root())


def _check_file(directory, obj):
    """Anchor reads to the already opened shard, never a caller-controlled filename."""
    fd = os.open(obj.sha256, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if _identity(os.fstat(stream.fileno()), obj.sha256) != obj:
            raise WorkbenchError("GC_OBJECT_CHANGED")
        data = stream.read(MAX_OBJECT + 1)
        if len(data) != obj.size or digest(data) != obj.sha256:
            raise WorkbenchError("GC_OBJECT_CHANGED")
        if _identity(os.fstat(stream.fileno()), obj.sha256) != obj:
            raise WorkbenchError("GC_OBJECT_CHANGED")


def _inventory(root, device, batch):
    """Stream checked metadata. Never trust a sorted or stable scandir order."""
    entries = files = 0
    with os.scandir(root) as shards:
        for shard in shards:
            if shard.name == ALLOCATION_LOCK:
                lock_info = shard.stat(follow_symlinks=False)
                if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_size != 0:
                    raise WorkbenchError("GC_UNEXPECTED_ENTRY")
                continue
            entries += 1
            if not batch and entries > MAX_FILES:
                raise WorkbenchError("GC_LIMIT_EXCEEDED")
            if not re.fullmatch(r"[0-9a-f]{2}", shard.name):
                raise WorkbenchError("GC_UNEXPECTED_ENTRY")
            child = os.open(shard.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
            try:
                with os.scandir(child) as children:
                    for entry in children:
                        entries += 1
                        files += 1
                        if files > MAX_STORE_OBJECTS or (not batch and entries > MAX_FILES):
                            raise WorkbenchError("GC_LIMIT_EXCEEDED")
                        if not re.fullmatch(shard.name + r"[0-9a-f]{62}", entry.name):
                            raise WorkbenchError("GC_UNEXPECTED_ENTRY")
                        obj = _identity(entry.stat(follow_symlinks=False), entry.name)
                        if obj.device != device:
                            raise WorkbenchError("GC_CROSS_DEVICE_OBJECT")
                        yield obj
            finally:
                os.close(child)


def _select(root, device, refs, cutoff, after, batch):
    # Check every name, type and link count even beyond this page. Only
    # retain enough eligible identities for one page and one lookahead.
    eligible = (
        obj
        for obj in _inventory(root, device, batch)
        if obj.sha256 > after and obj.sha256 not in refs and obj.mtime_ns <= cutoff
    )
    candidates = heapq.nsmallest(MAX_FILES + 1, eligible, key=lambda o: o.sha256)
    objects: list[Object] = []
    total, shards = 0, 0
    for obj in candidates:
        if not objects or obj.sha256[:2] != objects[-1].sha256[:2]:
            shards += 1
        if len(objects) + shards + 1 > MAX_FILES or total + obj.size > MAX_BYTES:
            if not batch or not objects:
                raise WorkbenchError("GC_LIMIT_EXCEEDED")
            break
        total += obj.size
        objects.append(obj)
    for shard, group in groupby(objects, key=lambda o: o.sha256[:2]):
        child = os.open(shard, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        try:
            for obj in group:
                _check_file(child, obj)
        finally:
            os.close(child)
    return objects, total, len(objects) < len(candidates)


def _check_binding(value, dataset, revision, references_sha256, info):
    if (dataset, revision, references_sha256) != (
        value.dataset_id,
        value.policy_revision,
        value.references_sha256,
    ):
        raise WorkbenchError("GC_STALE_PLAN")
    if (info.st_dev, info.st_ino) != (value.root_device, value.root_inode):
        raise WorkbenchError("GC_STORE_CHANGED")


def plan(
    db,
    store: EvidenceStore,
    path: Path,
    *,
    operation_id,
    minimum_age_seconds=86400,
    batch=False,
    after_plan=None,
    previous_sha=None,
):
    # Validate bounds before any filesystem/database work.
    IdentifierCheck.model_validate(
        {"operation_id": operation_id, "minimum_age_seconds": minimum_age_seconds}
    )
    previous = None
    if after_plan is not None or previous_sha is not None:
        if not batch or after_plan is None or previous_sha is None:
            raise WorkbenchError("GC_INVALID_CONTINUATION")
        previous, _ = _read_plan(after_plan, previous_sha)
        if (
            not isinstance(previous, BatchPlan)
            or not previous.more
            or previous.minimum_age_seconds != minimum_age_seconds
        ):
            raise WorkbenchError("GC_INVALID_CONTINUATION")
    with store.transaction(
        db, lifecycle_exclusive=True, exclusive=True, before=refuse_during_capture
    ) as conn:
        dataset, revision, refs = _state(conn)
        references_sha256 = digest(_json(sorted(refs)))
        root = _open_root(store)
        try:
            info, now = os.fstat(root), time.time_ns()
            started, after = now, ""
            if previous is not None:
                _check_binding(previous, dataset, revision, references_sha256, info)
                if now < previous.created_ns:
                    raise WorkbenchError("GC_INVALID_CONTINUATION")
                started, after = previous.started_ns, previous.objects[-1].sha256
            objects, total, more = _select(
                root, info.st_dev, refs, started - minimum_age_seconds * 10**9, after, batch
            )
            fields = dict(
                operation_id=operation_id,
                dataset_id=dataset,
                policy_revision=revision,
                created_ns=now,
                minimum_age_seconds=minimum_age_seconds,
                root_device=info.st_dev,
                root_inode=info.st_ino,
                references_sha256=references_sha256,
                objects=objects,
            )
            value = (
                BatchPlan(**fields, started_ns=started, after_plan_sha256=previous_sha, more=more)
                if batch
                else Plan(**fields)
            )
            payload = value.model_dump(mode="json")
            sha = digest(_json(payload))
            encoded = _json({"payload": payload, "sha256": sha})
            if len(encoded) > MAX_PLAN:
                raise WorkbenchError("GC_LIMIT_EXCEEDED")
            _write_new(path, encoded)
        finally:
            os.close(root)
    return {
        "sha256": sha,
        "objects": len(objects),
        "bytes": total,
        "classification": "private_gc_plan",
        "physical_record_erasure": False,
        **({"more": more} if batch else {}),
    }


class IdentifierCheck(StrictModel):
    operation_id: Identifier
    minimum_age_seconds: int = Field(ge=MIN_AGE, le=31 * 86400)


def _journal(path, plan_sha):
    """Durable intent precedes every unlink. A missing/partial intent never authorizes resume."""
    expected = {"format": 1, "kind": "orphan_gc_intent", "plan_sha256": plan_sha}
    existed = path.exists()
    if not existed:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.mkdir(path.name, 0o700, dir_fd=parent)
            os.fsync(parent)
        finally:
            os.close(parent)
        _write_new(
            path / "intent.json", _json({"payload": expected, "sha256": digest(_json(expected))})
        )
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        actual = _read_envelope(path / "intent.json", digest(_json(expected)), limit=4096)
        if actual != expected:
            raise WorkbenchError("GC_JOURNAL_MISMATCH")
        # A previous promotion may be visible after a failed directory fsync.
        # Re-establish intent durability on resume before authorizing any unlink.
        intent = os.open("intent.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
        try:
            os.fsync(intent)
        finally:
            os.close(intent)
        os.fsync(directory)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        os.close(directory)
    return existed


def _read_plan(path, expected_sha):
    payload = _read_envelope(path, expected_sha, limit=MAX_PLAN)
    model = BatchPlan if isinstance(payload, dict) and payload.get("format") == 2 else Plan
    value = model.model_validate_json(_json(payload))
    keys = [o.sha256 for o in value.objects]
    if len(set(keys)) != len(keys):
        raise WorkbenchError("GC_INVALID_PLAN")
    started = value.created_ns
    if isinstance(value, BatchPlan):
        if (
            value.started_ns > value.created_ns
            or keys != sorted(keys)
            or (value.more and not keys)
            or len(keys) + len({k[:2] for k in keys}) > MAX_FILES
        ):
            raise WorkbenchError("GC_INVALID_PLAN")
        started = value.started_ns
    total = sum(o.size for o in value.objects)
    if (
        total > MAX_BYTES
        or any(started - o.mtime_ns < value.minimum_age_seconds * 10**9 for o in value.objects)
        or value.created_ns > time.time_ns()
    ):
        raise WorkbenchError("GC_INVALID_PLAN")
    return value, total


def apply(db, store: EvidenceStore, path: Path, expected_sha: str, journal: Path):
    value, total = _read_plan(path, expected_sha)
    # A plan is data, never filesystem authority outside fixed digest/shard paths.
    with store.transaction(
        db, lifecycle_exclusive=True, exclusive=True, before=refuse_during_capture
    ) as conn:
        dataset, revision, refs = _state(conn)
        if any(o.sha256 in refs for o in value.objects):
            raise WorkbenchError("GC_STALE_PLAN")
        root = _open_root(store)
        directories = {}
        try:
            _check_binding(value, dataset, revision, digest(_json(sorted(refs))), os.fstat(root))
            # Open every shard once, then re-use anchored descriptors throughout deletion.
            for shard in sorted({o.sha256[:2] for o in value.objects}):
                directories[shard] = os.open(
                    shard, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root
                )
            # Validate existing journal before allowing any absent object.
            resume = journal.exists()
            if resume:
                _journal(journal, expected_sha)
            for obj in value.objects:
                try:
                    _check_file(directories[obj.sha256[:2]], obj)
                except FileNotFoundError:
                    if not resume:
                        raise WorkbenchError("GC_OBJECT_MISSING") from None
            _journal(journal, expected_sha)
            for obj in value.objects:
                directory = directories[obj.sha256[:2]]
                try:
                    _check_file(directory, obj)
                    os.unlink(obj.sha256, dir_fd=directory)
                except FileNotFoundError:
                    if not resume:
                        raise WorkbenchError("GC_OBJECT_MISSING") from None
                # Also fsync on resume: prior unlink may have happened before its directory fsync.
                os.fsync(directory)
            result = {
                "format": 1,
                "kind": "orphan_gc_completion",
                "plan_sha256": expected_sha,
                "objects": len(value.objects),
                "bytes": total,
                "physical_record_erasure": False,
            }
            encoded = _json(result)
            try:
                _write_new(
                    journal / "complete.json", _json({"payload": result, "sha256": digest(encoded)})
                )
            except FileExistsError:
                if _read_envelope(journal / "complete.json", digest(encoded), limit=4096) != result:
                    raise WorkbenchError("GC_JOURNAL_MISMATCH") from None
            return {**result, "resumed": resume}
        finally:
            for fd in directories.values():
                os.close(fd)
            os.close(root)


class Staging(StrictModel):
    """One staging name. The patterns stop a changed journal from naming an object."""

    shard: str = Field(pattern=r"^[0-9a-f]{2}$")
    name: str = Field(pattern=rf"^{STAGING_NAME}$")
    action: Literal["unlink", "quarantine"]
    device: int = Field(ge=0)
    inode: int = Field(ge=0)
    size: int = Field(ge=0, le=MAX_OBJECT)
    mtime_ns: int = Field(ge=0)
    sha256: Digest


class StagingIntent(StrictModel):
    format: Literal[1] = 1
    kind: Literal["staging_intent"] = "staging_intent"
    root_device: int = Field(ge=0)
    root_inode: int = Field(ge=0)
    entries: list[Staging] = Field(max_length=MAX_STAGING)


def _directory_at(name, parent=None):
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)


def _content(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OBJECT:
            raise WorkbenchError("STAGING_ENTRY_CHANGED")
        return info, stream.read(MAX_OBJECT + 1)


def _unsafe_staging(info, device):
    """Return why no cooperative writer can have left this entry, or None."""
    if not stat.S_ISREG(info.st_mode):
        return "STAGING_UNEXPECTED_TYPE"
    if info.st_uid != os.geteuid():
        return "STAGING_UNEXPECTED_OWNER"
    # A writer creates 0600 and shares as 0640; a umask only removes bits.
    if stat.S_IMODE(info.st_mode) & ~0o640:
        return "STAGING_UNEXPECTED_MODE"
    if info.st_dev != device:
        return "STAGING_CROSS_DEVICE"
    if info.st_size > MAX_OBJECT:
        return "STAGING_UNEXPECTED_SIZE"
    if not info.st_mode & stat.S_IRUSR:
        return "STAGING_UNREADABLE"
    return None


def _unsafe_lock(info):
    """Return why EvidenceStore._allocation would refuse its lock file, or None."""
    if not stat.S_ISREG(info.st_mode):
        return "STAGING_UNEXPECTED_TYPE"
    if info.st_uid != os.geteuid():
        return "STAGING_UNEXPECTED_OWNER"
    if stat.S_IMODE(info.st_mode) != 0o600:
        return "STAGING_UNEXPECTED_MODE"
    if info.st_nlink != 1:
        return "STAGING_UNEXPECTED_LINK"
    if info.st_size != 0:
        return "STAGING_UNEXPECTED_SIZE"
    return None


def _scan_shard(directory, shard, device, take, refuse):
    pending: list[tuple[str, os.stat_result]] = []
    linked: dict[int, list[str]] = {}
    explained: set[int] = set()
    seen = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            seen += 1
            if seen > 2 * MAX_STORE_OBJECTS:
                raise WorkbenchError("STAGING_LIMIT_EXCEEDED")
            info = entry.stat(follow_symlinks=False)
            if re.fullmatch(shard + r"[0-9a-f]{62}", entry.name):
                if not stat.S_ISREG(info.st_mode):
                    refuse("STAGING_UNEXPECTED_TYPE")
                elif info.st_nlink != 1:
                    linked.setdefault(info.st_ino, []).append(entry.name)
            elif not re.fullmatch(STAGING_NAME, entry.name):
                refuse("STAGING_UNEXPECTED_NAME")
            elif code := _unsafe_staging(info, device):
                refuse(code)
                explained.add(info.st_ino)
            elif info.st_nlink == 1:
                take(directory, shard, entry.name, info, "quarantine")
            else:
                pending.append((entry.name, info))
    # The object of a refused pair needs no second finding, in either scan order.
    for inode in explained:
        linked.pop(inode, None)
    # The only hard link a writer makes joins one staging name to one object
    # in the same shard.
    for name, info in pending:
        partners = linked.pop(info.st_ino, [])
        if info.st_nlink != 2 or len(partners) != 1:
            refuse("STAGING_UNEXPECTED_LINK")
            continue
        found, data = _content(directory, partners[0])
        if found.st_ino != info.st_ino or digest(data) != partners[0]:
            refuse("STAGING_OBJECT_MISMATCH")
        else:
            take(directory, shard, name, info, "unlink")
    for names in linked.values():
        for _ in names:
            refuse("STAGING_UNEXPECTED_LINK")


def _scan_staging(root):
    """Sort what blocks the store into safe entries, further safe ones and refusals."""
    device = os.fstat(root).st_dev
    entries: list[Staging] = []
    refused: dict[str, int] = {}
    remaining = 0

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    def take(directory, shard, name, info, action):
        nonlocal remaining
        if len(entries) >= MAX_STAGING:
            remaining += 1
            return
        found, data = _content(directory, name)
        entries.append(
            Staging(
                shard=shard,
                name=name,
                action=action,
                device=found.st_dev,
                inode=found.st_ino,
                size=found.st_size,
                mtime_ns=found.st_mtime_ns,
                sha256=digest(data),
            )
        )

    with os.scandir(root) as shards:
        for count, shard in enumerate(shards):
            # Foreign names must not make the scan unbounded.
            if count > MAX_STORE_OBJECTS:
                raise WorkbenchError("STAGING_LIMIT_EXCEEDED")
            info = shard.stat(follow_symlinks=False)
            if shard.name == ALLOCATION_LOCK:
                if code := _unsafe_lock(info):
                    refuse(code)
            elif not re.fullmatch(r"[0-9a-f]{2}", shard.name):
                refuse("STAGING_UNEXPECTED_NAME")
            elif not stat.S_ISDIR(info.st_mode):
                refuse("STAGING_UNEXPECTED_TYPE")
            elif info.st_uid != os.geteuid():
                refuse("STAGING_UNEXPECTED_OWNER")
            elif info.st_mode & stat.S_IRWXU != stat.S_IRWXU:
                refuse("STAGING_UNEXPECTED_MODE")
            else:
                child = _directory_at(shard.name, root)
                try:
                    _scan_shard(child, shard.name, device, take, refuse)
                finally:
                    os.close(child)
    return entries, refused, remaining


def _envelope(payload):
    return _json({"payload": payload, "sha256": digest(_json(payload))})


def _own_envelope(path):
    """Read a journal file that this command wrote; its digest is its own."""
    try:
        _, data = _content(None, path)
    except FileNotFoundError:
        # Files appear whole or not at all, so the run stopped before this one.
        raise WorkbenchError("STAGING_JOURNAL_INCOMPLETE") from None
    try:
        value = json.loads(data[: MAX_STAGING_JOURNAL + 1])
        if len(data) > MAX_STAGING_JOURNAL or value["sha256"] != digest(_json(value["payload"])):
            raise ValueError
        return value["payload"]
    except (ValueError, KeyError, TypeError):
        raise WorkbenchError("STAGING_JOURNAL_MISMATCH") from None


def _sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _journal_write():
    """A full or read-only journal filesystem is the operator's to fix, not bad input."""
    try:
        yield
    except OSError:
        raise WorkbenchError("STAGING_JOURNAL_WRITE_FAILED") from None


def _journal_custody(journal):
    info = journal.lstat()
    # A setgid parent adds the setgid bit, which grants no access.
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o777 != 0o700
    ):
        raise WorkbenchError("STAGING_JOURNAL_UNSAFE")


def _journal_parent(journal):
    """Refuse before mkdir what a later sync could not open without following links."""
    try:
        info = journal.parent.lstat()
    except OSError:
        info = None
    if info is None or not stat.S_ISDIR(info.st_mode):
        raise WorkbenchError("STAGING_JOURNAL_PARENT_UNSAFE")


def _copy_matches(journal, entry):
    try:
        _, data = _content(None, journal / (entry.shard + entry.name))
    except FileNotFoundError:
        return False
    if digest(data) != entry.sha256:
        raise WorkbenchError("STAGING_JOURNAL_MISMATCH")
    return True


def _release(directory, entry, journal, resume):
    """Remove one staging name after its bytes are durable under another name."""
    try:
        info = os.stat(entry.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        if not resume or (entry.action == "quarantine" and not _copy_matches(journal, entry)):
            raise WorkbenchError("STAGING_ENTRY_CHANGED") from None
        os.fsync(directory)
        return
    found, data = _content(directory, entry.name)
    if (
        (info.st_dev, info.st_ino) != (found.st_dev, found.st_ino)
        or (found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns)
        != (entry.device, entry.inode, entry.size, entry.mtime_ns)
        or found.st_nlink != (2 if entry.action == "unlink" else 1)
        or digest(data) != entry.sha256
    ):
        raise WorkbenchError("STAGING_ENTRY_CHANGED")
    if entry.action == "quarantine":
        # A copy works across filesystems and never replaces an earlier one.
        if not _copy_matches(journal, entry):
            with _journal_write():
                _write_new(journal / (entry.shard + entry.name), data)
        with _journal_write():
            _sync(journal / (entry.shard + entry.name))
            _sync(journal)
    else:
        # The second link must still be the object, and the killed writer may
        # not have synced that name yet.
        try:
            kept = os.stat(entry.sha256, dir_fd=directory, follow_symlinks=False).st_ino
        except FileNotFoundError:
            kept = None
        if kept != entry.inode:
            raise WorkbenchError("STAGING_ENTRY_CHANGED")
        os.fsync(directory)
    os.unlink(entry.name, dir_fd=directory)
    os.fsync(directory)


def quarantine_staging(store: EvidenceStore, journal: Path):
    """Clear the staging files that killed writers left, without deleting any bytes.

    A writer creates and removes its staging file while it holds shared store
    admission. Exclusive admission therefore proves that every staging file is
    abandoned. No database state takes part: an object is never touched.
    """
    if journal.resolve().is_relative_to(store.root.resolve()):
        raise WorkbenchError("STAGING_JOURNAL_INSIDE_STORE")
    with store.admission(exclusive=True) as root:
        info = os.fstat(root)
        if info.st_uid != os.geteuid():
            raise WorkbenchError("STAGING_STORE_OWNER_REQUIRED")
        _journal_parent(journal)
        resume = os.path.lexists(journal)
        if resume:
            _journal_custody(journal)
            try:
                intent = StagingIntent.model_validate(_own_envelope(journal / "intent.json"))
            except ValidationError:
                raise WorkbenchError("STAGING_JOURNAL_MISMATCH") from None
            if (intent.root_device, intent.root_inode) != (info.st_dev, info.st_ino):
                raise WorkbenchError("STAGING_STORE_CHANGED")
        else:
            entries, _, _ = _scan_staging(root)
            intent = StagingIntent(root_device=info.st_dev, root_inode=info.st_ino, entries=entries)
            with _journal_write():
                os.mkdir(journal, 0o700)
                _sync(journal.parent)
            _journal_custody(journal)
            with _journal_write():
                _write_new(journal / "intent.json", _envelope(intent.model_dump(mode="json")))
        # An earlier run can have left the intent visible but not durable.
        with _journal_write():
            _sync(journal / "intent.json")
            _sync(journal)
            _sync(journal.parent)
        quarantined = [e for e in intent.entries if e.action == "quarantine"]
        receipt = {
            "format": 1,
            "kind": "staging_completion",
            "intent_sha256": digest(_json(intent.model_dump(mode="json"))),
            "unlinked": len(intent.entries) - len(quarantined),
            "quarantined": len(quarantined),
            "quarantined_bytes": sum(e.size for e in quarantined),
            "physical_record_erasure": False,
        }
        if os.path.lexists(journal / "complete.json"):
            if _own_envelope(journal / "complete.json") != receipt:
                raise WorkbenchError("STAGING_JOURNAL_MISMATCH")
        else:
            for entry in intent.entries:
                directory = _directory_at(entry.shard, root)
                try:
                    _release(directory, entry, journal, resume)
                finally:
                    os.close(directory)
            with _journal_write():
                _write_new(journal / "complete.json", _envelope(receipt))
        with _journal_write():
            _sync(journal)
        entries, refused, remaining = _scan_staging(root)
        remaining += len(entries)
    return {
        **receipt,
        "resumed": resume,
        "remaining": remaining,
        "refused": refused,
        "status": "incomplete" if remaining or refused else "completed",
    }
