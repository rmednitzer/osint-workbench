"""Cooperative host-local inference admission and bounded uncertain-work receipts.

The operator owns configuration and the OS account. Directory descriptors anchor
operations; identity checks detect accidental replacement, not a malicious peer
with the same UID or administrative authority. See docs/inference-marker-safety.md.
"""

import fcntl
import json
import os
import re
import stat
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import WorkbenchError

MAX_RECEIPT_BYTES = 4096
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
_FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK


def _unsafe():
    return WorkbenchError("INFERENCE_LOCK_UNSAFE")


def _directory(info):
    # Root-owned sticky ancestors (normally /tmp) protect entries owned by peers.
    sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid not in {0, os.getuid()}
        or (info.st_mode & 0o022 and not sticky_root)
    ):
        raise _unsafe()


def _parent(path):
    """Open every directory component without following symlinks."""
    if not path.is_absolute() or len(str(path)) > 4096 or ".." in path.parts:
        raise _unsafe()
    parts = path.parent.parts[1:]
    if len(parts) > 128 or not path.name or path.name in {".", ".."}:
        raise _unsafe()
    fd = os.open("/", _DIRECTORY_FLAGS)
    try:
        _directory(os.fstat(fd))
        for component in parts:
            child = os.open(component, _DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            _directory(os.fstat(fd))
        info = os.fstat(fd)
        # Reviewed compatibility exception: exact root-owned sticky /tmp only.
        default_parent = path.parent == Path("/tmp") and info.st_uid == 0  # noqa: S108
        if default_parent:
            if stat.S_IMODE(info.st_mode) != 0o1777:
                raise _unsafe()
        elif info.st_uid != os.getuid() or info.st_mode & 0o022 or info.st_mode & 0o700 != 0o700:
            raise _unsafe()
        return fd
    except BaseException:
        os.close(fd)
        raise


def _file(info):
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_nlink != 1
    ):
        raise _unsafe()


def _identity(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_gid,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _receipt(data):
    try:
        if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_RECEIPT_BYTES:
            raise ValueError
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs)
        if not isinstance(value, dict):
            raise ValueError
        api = value.get("format") == "local-api-operation/1"
        expected = (
            {"format", "operation_id", "generator_id", "request_sha256"}
            if api
            else {"operation_id", "generator_id", "pid", "start"}
        )
        if set(value) != expected:
            raise ValueError
        operation = value["operation_id"]
        if not isinstance(operation, str) or str(uuid.UUID(operation)) != operation:
            raise ValueError
        if not isinstance(value["generator_id"], str) or not re.fullmatch(
            "[0-9a-f]{64}", value["generator_id"]
        ):
            raise ValueError
        if api:
            if not isinstance(value["request_sha256"], str) or not re.fullmatch(
                "[0-9a-f]{64}", value["request_sha256"]
            ):
                raise ValueError
        else:
            if type(value["pid"]) is not int or not 1 <= value["pid"] <= 2**31 - 1:
                raise ValueError
            if not isinstance(value["start"], str) or not re.fullmatch(
                "[0-9]{1,32}", value["start"]
            ):
                raise ValueError
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise _unsafe() from None


def _resolution_name(operation_id):
    # A bounded UUID basename is independent of operator-selected lock paths.
    if (
        not isinstance(operation_id, str)
        or re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", operation_id
        )
        is None
    ):
        raise _unsafe()
    return "ow-inference-resolution-" + operation_id + ".json"


@dataclass(frozen=True)
class Receipt:
    identity: tuple
    data: bytes
    value: dict


class Admission:
    def __init__(self, path, directory, lock):
        self.path, self.directory, self.lock = path, directory, lock
        self.parent_identity = _identity(os.fstat(directory))[:2]
        self.lock_identity = _identity(os.fstat(lock))[:2]
        self.marker = path.name + ".unknown"

    def _current(self):
        # Reopening detects moved/replaced configured parents; operations still use
        # the original descriptor. This is not an atomic defence against same-UID peers.
        fresh = _parent(self.path)
        try:
            if _identity(os.fstat(fresh))[:2] != self.parent_identity:
                raise _unsafe()
        finally:
            os.close(fresh)
        held = os.fstat(self.lock)
        named = os.stat(self.path.name, dir_fd=self.directory, follow_symlinks=False)
        _file(held)
        _file(named)
        if _identity(held)[:2] != self.lock_identity or _identity(named) != _identity(held):
            raise _unsafe()

    def marker_exists(self):
        try:
            self._current()
            try:
                os.stat(self.marker, dir_fd=self.directory, follow_symlinks=False)
            except FileNotFoundError:
                return False
            return True
        except OSError:
            raise _unsafe() from None

    def read_marker(self):
        fd = None
        try:
            self._current()
            try:
                fd = os.open(self.marker, os.O_RDONLY | _FILE_FLAGS, dir_fd=self.directory)
            except FileNotFoundError:
                return None
            before = os.fstat(fd)
            _file(before)
            if not 1 <= before.st_size <= MAX_RECEIPT_BYTES:
                raise _unsafe()
            with os.fdopen(fd, "rb") as stream:
                fd = None
                data = stream.read(MAX_RECEIPT_BYTES + 1)
                after = os.fstat(stream.fileno())
            named = os.stat(self.marker, dir_fd=self.directory, follow_symlinks=False)
            if (
                len(data) != before.st_size
                or _identity(before) != _identity(after)
                or _identity(before) != _identity(named)
            ):
                raise _unsafe()
            return Receipt(_identity(before), data, _receipt(data))
        except OSError:
            raise _unsafe() from None
        finally:
            if fd is not None:
                os.close(fd)

    def create_marker(self, generator_id, peer):
        # No prompt, model path, socket path or credentials enter the receipt.
        value = {"operation_id": str(uuid.uuid4()), "generator_id": generator_id, **peer}
        return self._create_marker(value)

    def create_api_marker(self, generator_id, operation_id, request_sha256):
        # An operation has one resolution record. If it were sent again and ended
        # uncertain again, new evidence could not resolve it.
        try:
            os.stat(_resolution_name(operation_id), dir_fd=self.directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError:
            raise _unsafe() from None
        else:
            raise WorkbenchError("INFERENCE_OUTCOME_UNKNOWN")
        return self._create_marker(
            {
                "format": "local-api-operation/1",
                "generator_id": generator_id,
                "operation_id": operation_id,
                "request_sha256": request_sha256,
            }
        )

    def _create_marker(self, value):
        data = json.dumps(value, separators=(",", ":")).encode()
        _receipt(data)
        try:
            self._current()
            fd = os.open(
                self.marker,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FILE_FLAGS,
                0o600,
                dir_fd=self.directory,
            )
            with os.fdopen(fd, "wb") as stream:
                _file(os.fstat(stream.fileno()))
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(self.directory)
            result = self.read_marker()
            if result is None or result.data != data:
                raise _unsafe()
            return result
        except OSError:
            # A partially written receipt remains a fail-closed reservation.
            raise _unsafe() from None

    def resolve_api_marker(self, expected, evidence_sha256):
        """Retain an operator termination attestation before releasing admission.

        This records an operator assertion, not a server termination proof. Exact
        bytes make retry after write-before-unlink failure idempotent.
        """
        if (
            expected.value.get("format") != "local-api-operation/1"
            or not isinstance(evidence_sha256, str)
            or re.fullmatch("[0-9a-f]{64}", evidence_sha256) is None
        ):
            raise _unsafe()
        value = {
            "format": "local-api-resolution/1",
            "receipt": expected.value,
            "disposition": "operator-confirmed-terminated",
            "evidence_sha256": evidence_sha256,
        }
        data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        name = _resolution_name(expected.value.get("operation_id"))
        fd = None
        try:
            self._current()
            if self.read_marker() != expected:
                raise _unsafe()
            try:
                fd = os.open(
                    name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FILE_FLAGS,
                    0o600,
                    dir_fd=self.directory,
                )
            except FileExistsError:
                fd = os.open(name, os.O_RDONLY | _FILE_FLAGS, dir_fd=self.directory)
                before = os.fstat(fd)
                _file(before)
                if before.st_size != len(data) or os.read(fd, MAX_RECEIPT_BYTES + 1) != data:
                    raise _unsafe() from None
                named = os.stat(name, dir_fd=self.directory, follow_symlinks=False)
                if _identity(before) != _identity(os.fstat(fd)) or _identity(before) != _identity(
                    named
                ):
                    raise _unsafe() from None
                audit_identity = _identity(before)
                os.fsync(fd)
                if _identity(os.fstat(fd)) != audit_identity:
                    raise _unsafe() from None
            else:
                with os.fdopen(fd, "wb") as stream:
                    fd = None
                    _file(os.fstat(stream.fileno()))
                    stream.write(data)
                    stream.flush()
                    info = os.fstat(stream.fileno())
                    _file(info)
                    if info.st_size != len(data):
                        raise _unsafe()
                    audit_identity = _identity(info)
                    os.fsync(stream.fileno())
                    if _identity(os.fstat(stream.fileno())) != audit_identity:
                        raise _unsafe()
            named = os.stat(name, dir_fd=self.directory, follow_symlinks=False)
            _file(named)
            if _identity(named) != audit_identity:
                raise _unsafe()
            os.fsync(self.directory)
            self.remove_marker(expected)
        except OSError:
            raise _unsafe() from None
        finally:
            if fd is not None:
                os.close(fd)

    def remove_marker(self, expected):
        try:
            current = self.read_marker()
            if (
                current is None
                or current.identity != expected.identity
                or current.data != expected.data
            ):
                raise _unsafe()
            os.unlink(self.marker, dir_fd=self.directory)
            os.fsync(self.directory)
        except OSError:
            raise _unsafe() from None


@contextmanager
def admission(*, allow_uncertain=False):
    # Cooperating profiles need the same configured path or per-user default.
    # For the default, _parent verifies root-owned sticky /tmp and _file checks
    # the lock opened relative to that directory.
    path = Path(os.environ.get("OW_INFERENCE_LOCK", f"/tmp/ow-inference-{os.getuid()}.lock"))  # noqa: S108
    directory = lock = None
    try:
        directory = _parent(path)
        lock = os.open(path.name, os.O_CREAT | os.O_RDWR | _FILE_FLAGS, 0o600, dir_fd=directory)
        _file(os.fstat(lock))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WorkbenchError("INFERENCE_BUSY") from None
        held = Admission(path, directory, lock)
        if held.marker_exists() and not allow_uncertain:
            raise WorkbenchError("INFERENCE_OUTCOME_UNKNOWN")
    except OSError:
        if lock is not None:
            os.close(lock)
        if directory is not None:
            os.close(directory)
        raise _unsafe() from None
    except BaseException:
        if lock is not None:
            os.close(lock)
        if directory is not None:
            os.close(directory)
        raise
    try:
        yield held
    finally:
        os.close(lock)
        os.close(directory)


PARENT_ENV = "OW_INFERENCE_PARENT"


def bind_parent_lifetime():
    """Make an inference child die with the process that holds its admission.

    Admission is a lock held only by the parent. Without this binding a killed
    parent releases admission while its child keeps computing. The child sets
    the Linux parent-death signal itself (no preexec in a threaded parent),
    then confirms the expected parent still exists to close the fork race.
    Signal delivery and admission release are not an atomic scheduler barrier.
    """
    import ctypes
    import signal

    expected = os.environ.get(PARENT_ENV, "")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, int(signal.SIGKILL), 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise WorkbenchError("INFERENCE_PARENT_UNBOUND")
    if not expected.isdigit() or os.getppid() != int(expected):
        raise WorkbenchError("INFERENCE_PARENT_UNBOUND")
