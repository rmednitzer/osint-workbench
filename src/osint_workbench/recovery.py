"""Private checkpoint of one database snapshot and its evidence. Data only, never
executable SQL or external configuration.

Format 3 is a sequence of lines, each one a JSON array. The bytes of an object follow
its line. The operator's digest is the SHA-256 of the whole file. Format 2, one JSON
document, is read and no longer written.
"""

import base64
import errno
import hashlib
import json
import os
import re
import stat
import uuid
from contextlib import closing, contextmanager, nullcontext
from importlib.resources import files
from pathlib import Path

import psycopg
from psycopg import sql

from . import lifecycle, observations
from .database import CAPTURE_LOCK, LIFECYCLE_LOCK, MIGRATIONS, Database
from .errors import WorkbenchError
from .evidence import DEFAULT_MAX_BYTES, MAX_OBJECT, MAX_STORE_OBJECTS, EvidenceStore
from .retrieval_profile import MIGRATIONS as RETRIEVAL_MIGRATIONS
from .text import digest

# Ceilings of format 3. Restore is one database transaction and reads the file twice, so
# rows and bytes stay bounded. A record is one row, which is held in memory.
MAX_ROWS = 5_000_000
MAX_FILE = 16 * 1024 * 1024 * 1024
MAX_RECORD = 16 * 1024 * 1024
# Ceilings of format 2, whose reader holds the whole file in memory.
MAX_BUNDLE = 128 * 1024 * 1024
MAX_METADATA = 32 * 1024 * 1024
MAX_OBJECT_BYTES = 64 * 1024 * 1024
MAX_FORMAT2_ROWS = 100_000
# One verification statement reads a whole table, beyond the timeout of a session.
STATEMENT_TIMEOUT = "600s"
# Rows that one fetch or one insert holds in memory.
FETCH_ROWS = 64
DOCUMENT_ROWS = 4  # A body has up to 1,000,000 characters.
BATCH_ROWS = 500
BATCH_BYTES = 4 * 1024 * 1024
ROW = b'["row",'
DOMAIN_TABLES = ("domain_observations", "domain_acceptances")
CORE = (
    "sources",
    "collection_state",
    "lifecycle_control",
    *lifecycle.POLICY_TABLES,
    "snapshots",
    "documents",
    "document_heads",
    *DOMAIN_TABLES,
    "jobs",
    "job_events",
    "job_acknowledgements",
    "chunks",
    "collection_runs",
    "enrichments",
    "assertions",
    "assertion_reviews",
    "briefings",
    "remote_operations",
)
RETRIEVAL = (
    "embedding_spaces",
    "retrieval_generations",
    "retrieval_members",
    "retrieval_exclusions",
    "retrieval_vectors",
    "retrieval_active",
)
API_STATE_DEFAULTS = {
    "api_cursor": None,
    "api_profile_sha256": None,
    "api_page": 0,
    "api_seen_cursors": [],
}
SEQUENCES = {"job_events": "event_id", "assertion_reviews": "review_id"}
SETTLEMENT_COLUMNS = (
    "settlement_basis",
    "settled_cost",
    "settlement_evidence_sha256",
    "settled_by",
    "settlement_rationale",
    "settled_at",
)


def _json(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def _history(conn):
    expected = {
        str(i): digest(files("osint_workbench").joinpath(p).read_bytes())
        for i, p in enumerate(MIGRATIONS, 1)
    }
    observed = {
        str(r["version"]): r["sha256"]
        for r in conn.execute("SELECT version,sha256 FROM ow.migrations").fetchall()
    }
    if observed != expected:
        raise WorkbenchError("RECOVERY_SCHEMA_MISMATCH")
    if conn.execute("SELECT to_regclass('ow.retrieval_migrations') AS t").fetchone()["t"]:
        rows = conn.execute(
            "SELECT version,sha256 FROM ow.retrieval_migrations ORDER BY version"
        ).fetchall()
        hashes = {
            i: digest(files("osint_workbench").joinpath(p).read_bytes())
            for i, p in enumerate(RETRIEVAL_MIGRATIONS, 1)
        }
        if rows != [{"version": i, "sha256": sha} for i, sha in hashes.items()]:
            raise WorkbenchError("RECOVERY_SCHEMA_MISMATCH")
        expected.update({"retrieval/" + str(i): sha for i, sha in hashes.items()})
    names = set(CORE) | {"migrations", "worker_kinds"}
    if "retrieval/1" in expected:
        names.update((*RETRIEVAL, "retrieval_migrations"))
    observed_tables = {
        r["relname"]
        for r in conn.execute(
            "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='ow' AND c.relkind IN ('r','p','f','m')"
        ).fetchall()
    }
    if observed_tables != names:
        raise WorkbenchError("RECOVERY_SCHEMA_MISMATCH")
    lifecycle.require_capacity_guard(conn)
    return expected


def _require_restore_owner(conn, tables):
    # Only inserted rows invoke the provenance triggers. They check the exact
    # table owner, even for a login with full grants. _history checks for missing tables.
    if not tables:
        return
    if not conn.execute(
        """SELECT 1 FROM pg_catalog.pg_roles r
           WHERE r.rolname=current_user AND (r.rolsuper OR NOT EXISTS (
               SELECT 1 FROM pg_catalog.pg_class c
               JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='ow' AND c.relname=ANY(%s) AND c.relowner<>r.oid
           ))""",
        (sorted(tables),),
    ).fetchone():
        raise WorkbenchError("RECOVERY_OWNER_REQUIRED")


def _full_visibility(conn):
    # A SELECT grant alone does not establish a complete backup under row filtering.
    # This reference profile has no supported RLS policy; reject even owner bypass.
    if conn.execute(
        "SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='ow' AND c.relrowsecurity LIMIT 1"
    ).fetchone():
        raise WorkbenchError("RECOVERY_ROW_SECURITY_UNSUPPORTED")


def _columns(conn, table):
    return [
        r["attname"]
        for r in conn.execute(
            "SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass "
            "AND attnum>0 AND NOT attisdropped AND attgenerated='' ORDER BY attnum",
            ("ow." + table,),
        ).fetchall()
    ]


def _database_identity(conn, history):
    major = conn.execute(
        "SELECT current_setting('server_version_num')::int / 10000 AS v"
    ).fetchone()["v"]
    version = None
    if "retrieval/1" in history:
        row = conn.execute(
            "SELECT extversion,n.nspname FROM pg_extension e JOIN pg_namespace n "
            "ON n.oid=e.extnamespace WHERE extname='vector'"
        ).fetchone()
        if not row or row["nspname"] != "ow_vector":
            raise WorkbenchError("RECOVERY_SCHEMA_MISMATCH")
        version = row["extversion"]
    return {"postgres_major": major, "pgvector": version}


@contextmanager
def _new_file(path):
    """No overwrite; a partial write is never promoted to the requested filename."""
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = ".checkpoint-" + uuid.uuid4().hex
    try:
        fd = os.open(
            temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                yield stream
                stream.flush()
                os.fsync(stream.fileno())
            os.link(
                temp, path.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False
            )
            os.fsync(directory)
        finally:
            os.unlink(temp, dir_fd=directory)
    finally:
        os.close(directory)


def _write_new(path, data):
    with _new_file(path) as stream:
        stream.write(data)


@contextmanager
def _faults():
    """A full disk and a statement over its time limit have codes of their own."""
    try:
        yield
    except psycopg.errors.QueryCanceled:
        raise WorkbenchError("RECOVERY_TIMEOUT") from None
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise WorkbenchError("RECOVERY_NO_SPACE") from None
        raise


@contextmanager
def _bundle_errors():
    try:
        yield
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
        raise WorkbenchError("INVALID_RECOVERY_BUNDLE") from None


def _check_row(table, row):
    """The rules that one row can show on its own."""
    if table == "briefings" and digest(_json(row["content"])) != row["briefing_id"]:
        raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")
    if table in ("chunks", "assertions", "retrieval_vectors"):
        if type(row["start_offset"]) is not int or type(row["end_offset"]) is not int:
            raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")


# A query returns a row if a stored text does not match its snapshot. It reads each body
# once. Spans are not compared in SQL: that reads the whole body again for every span.
_DOCUMENTS = """
    SELECT 1 FROM ow.documents d JOIN ow.snapshots s USING (snapshot_id)
    WHERE encode(sha256(convert_to(d.body,'UTF8')),'hex') IS DISTINCT FROM s.text_sha256
    LIMIT 1"""
# Each table in the order of an index that starts with its document, so that PostgreSQL
# needs no sort and one fetched body serves all spans that the table holds for a document.
# A vector index starts with the generation, so a document is read once for each generation.
_SPANS = {
    "chunks": "SELECT document_id,start_offset,end_offset,body AS part,text_sha256 "
    "FROM ow.chunks ORDER BY document_id",
    "assertions": "SELECT document_id,start_offset,end_offset,quote AS part,"
    "NULL AS text_sha256 FROM ow.assertions ORDER BY document_id",
    "retrieval_vectors": "SELECT document_id,start_offset,end_offset,NULL AS part,"
    "text_sha256 FROM ow.retrieval_vectors ORDER BY generation_id,document_id",
}


def _verify_spans(conn, table):
    """Compare each span, in code points as PostgreSQL counts them, with its document."""
    # A sort of the table would spill to disk. The index gives the order.
    conn.execute("SET LOCAL enable_sort = off")
    with conn.cursor(name="checkpoint_spans_" + table) as cursor:
        cursor.itersize = FETCH_ROWS
        cursor.execute(_SPANS[table])
        current, body = None, ""
        for row in cursor:
            if row["document_id"] != current:
                current = row["document_id"]
                body = conn.execute(
                    "SELECT body FROM ow.documents WHERE document_id=%s", (current,)
                ).fetchone()["body"]
            start, end = row["start_offset"], row["end_offset"]
            if not 0 <= start < end <= len(body):
                raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")
            part = body[start:end]
            if (row["part"] is not None and row["part"] != part) or (
                row["text_sha256"] is not None and row["text_sha256"] != digest(part.encode())
            ):
                raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")
    conn.execute("SET LOCAL enable_sort TO DEFAULT")


def _verify_provenance(conn, names):
    """Whole-table checks on the rows that this transaction sees."""
    if conn.execute(_DOCUMENTS).fetchone():
        raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH")
    for table in _SPANS:
        if table in names:
            _verify_spans(conn, table)
    observations.verify_history(conn)


def _references(conn):
    """Each referenced object once, in digest order."""
    with conn.cursor(name="checkpoint_references") as cursor:
        cursor.itersize = BATCH_ROWS
        cursor.execute(
            "SELECT sha FROM (SELECT raw_sha256 AS sha FROM ow.snapshots "
            "UNION SELECT text_sha256 FROM ow.snapshots "
            "UNION SELECT raw_sha256 FROM ow.collection_runs "
            "UNION SELECT raw_sha256 FROM ow.collection_state) r "
            'WHERE sha IS NOT NULL ORDER BY sha COLLATE "C"'
        )
        for row in cursor:
            yield row["sha"]


class _Writer:
    """Counts and hashes what a checkpoint holds. Without a stream it only measures."""

    def __init__(self, stream):
        self.stream = stream
        self.sha = hashlib.sha256()
        self.size = 0

    def check(self, value, limit):
        """A measurement reports a passed ceiling. A checkpoint stops at it."""
        if self.stream is not None and value > limit:
            raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")

    def write(self, data):
        self.size += len(data)
        self.check(self.size, MAX_FILE)
        self.sha.update(data)
        if self.stream is not None:
            self.stream.write(data)


class _Policy:
    """The lifecycle tables of one snapshot, with their size as a policy export."""

    def __init__(self):
        self.control = None
        self.tables = {name: [] for name in lifecycle.POLICY_TABLES}
        self.counts = dict.fromkeys(lifecycle.POLICY_TABLES, 0)
        self.rows = self.size = 0

    def add(self, writer, table, row):
        if table == "lifecycle_control":
            self.control = row
            return
        self.size += len(_json(row)) + (2 if self.counts[table] else 0)
        self.counts[table] += 1
        self.rows += 1
        writer.check(self.rows, lifecycle.MAX_POLICY_ROWS)
        writer.check(self.size, lifecycle.MAX_POLICY)
        # A measurement past a ceiling counts on and keeps no more rows.
        if self.rows <= lifecycle.MAX_POLICY_ROWS and self.size <= lifecycle.MAX_POLICY:
            self.tables[table].append(row)

    def encoded(self):
        """The size of the file that `lifecycle export-policy` would write."""
        payload = {
            "format": 1,
            "kind": "lifecycle_policy",
            "control": self.control,
            "tables": {name: [] for name in lifecycle.POLICY_TABLES},
        }
        return self.size + len(_json({"payload": payload, "sha256": "0" * 64}))

    def validate(self):
        lifecycle.validate_policy(
            {
                "format": 1,
                "kind": "lifecycle_policy",
                "control": self.control,
                "tables": self.tables,
            }
        )


def _capture(conn, store, writer, names):
    """Write the rows and objects of the established snapshot, and return the usage."""
    policy, counts, largest = _Policy(), {}, 0
    for name in names:
        writer.write(_json(["table", name]) + b"\n")
        columns = sql.SQL(",").join(map(sql.Identifier, _columns(conn, name)))
        query = sql.SQL("SELECT row_to_json(t)::text AS value FROM (SELECT {} FROM ow.{}) t")
        counts[name] = 0
        with conn.cursor(name="checkpoint_" + name) as cursor:
            cursor.itersize = DOCUMENT_ROWS if name == "documents" else FETCH_ROWS
            cursor.execute(query.format(columns, sql.Identifier(name)))
            for item in cursor:
                value = item["value"]
                if "\n" in value:
                    value = json.dumps(json.loads(value))
                line = ROW + value.encode() + b"]\n"
                counts[name] += 1
                largest = max(largest, len(line))
                writer.check(sum(counts.values()), MAX_ROWS)
                writer.check(len(line), MAX_RECORD)
                if name == "lifecycle_control" or name in lifecycle.POLICY_TABLES:
                    policy.add(writer, name, json.loads(value))
                elif name == "briefings":
                    with _bundle_errors():
                        _check_row(name, json.loads(value))
                writer.write(line)
    policy_bytes = policy.encoded()
    if policy.rows <= lifecycle.MAX_POLICY_ROWS and policy_bytes <= lifecycle.MAX_POLICY:
        policy.validate()
    writer.check(policy_bytes, lifecycle.MAX_POLICY)
    if conn.execute(
        "SELECT 1 FROM ow.documents d JOIN ow.lifecycle_events e "
        "USING (source_id,external_key) WHERE e.action='purge' LIMIT 1"
    ).fetchone():
        raise WorkbenchError("RECOVERY_PURGED_CONTENT_PRESENT")
    _verify_provenance(conn, names)
    # A database commit is accepted only after its immutable evidence is durable, and
    # store admission keeps collection away until the last object has been read.
    writer.write(b'["objects"]\n')
    objects = object_bytes = 0
    for sha in _references(conn):
        data = store.get(sha)
        objects += 1
        object_bytes += len(data)
        writer.check(objects, MAX_STORE_OBJECTS)
        writer.write(_json(["object", sha, len(data)]) + b"\n")
        writer.write(data)
        writer.write(b"\n")
    rows = sum(counts.values())
    trailer = {"rows": rows, "objects": objects, "object_bytes": object_bytes, "tables": counts}
    writer.write(_json(["end", trailer]) + b"\n")
    usage = {
        "rows": (rows, MAX_ROWS),
        "file_bytes": (writer.size, MAX_FILE),
        "record_bytes": (largest, MAX_RECORD),
        "objects": (objects, MAX_STORE_OBJECTS),
        "policy_rows": (policy.rows, lifecycle.MAX_POLICY_ROWS),
        "policy_bytes": (policy_bytes, lifecycle.MAX_POLICY),
    }
    return {
        "rows": rows,
        "objects": objects,
        "object_bytes": object_bytes,
        "usage": {name: {"used": used, "limit": limit} for name, (used, limit) in usage.items()},
    }


def checkpoint(db: Database, store: EvidenceStore, path: Path | None):
    """Write one consistent state to a new file. Without a path, only measure it."""
    if path is not None and os.path.lexists(path):
        raise FileExistsError(errno.EEXIST, "checkpoint exists")
    with _faults(), nullcontext() if path is None else _new_file(path) as stream:
        writer = _Writer(stream)
        with store.transaction(db) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.execute("SELECT set_config('statement_timeout',%s,true)", (STATEMENT_TIMEOUT,))
            # A migration that has work to do refuses while this lock is held.
            conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (CAPTURE_LOCK,))
            history = _history(conn)  # Validate the already-established MVCC snapshot.
            _full_visibility(conn)
            database = _database_identity(conn, history)
            captured = conn.execute("SELECT transaction_timestamp()::text AS t").fetchone()["t"]
            names = CORE + (RETRIEVAL if "retrieval/1" in history else ())
            conn.execute(
                sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE").format(
                    sql.SQL(",").join(sql.Identifier("ow", name) for name in names)
                )
            )
            # The snapshot exists. Holds, purge and ingestion need not wait for the rest.
            conn.execute("SELECT pg_advisory_unlock_shared(%s)", (LIFECYCLE_LOCK,))
            payload = {
                "format": 3,
                "captured_at": captured,
                "migrations": history,
                "database": database,
                "tables": list(names),
            }
            writer.write(_json(["checkpoint", payload]) + b"\n")
            found = _capture(conn, store, writer, names)
    if path is None:
        within = all(entry["used"] <= entry["limit"] for entry in found["usage"].values())
        return {**found, "captured_at": captured, "within_limits": within, "status": "measured"}
    return {
        "sha256": writer.sha.hexdigest(),
        **found,
        "captured_at": captured,
        "classification": "private_checkpoint",
    }


def refuse_during_capture(conn):
    """For a command that holds the exclusive lifecycle lock and needs the whole store.

    A capture cannot start while that lock is held, so a free lock stays free. It is not
    kept, so that it refuses no migration.
    """
    free = conn.execute("SELECT pg_try_advisory_lock(%s) AS free", (CAPTURE_LOCK,))
    if not free.fetchone()["free"]:
        raise WorkbenchError("EVIDENCE_STORE_BUSY")
    conn.execute("SELECT pg_advisory_unlock(%s)", (CAPTURE_LOCK,))


def _open(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        os.close(fd)
        raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
    return os.fdopen(fd, "rb")


def _read_envelope(path, expected_sha, *, limit=None):
    limit = MAX_BUNDLE if limit is None else limit
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise WorkbenchError("INVALID_RECOVERY_DIGEST")
    with _open(path, limit) as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
    bundle = json.loads(raw)
    if set(bundle) != {"payload", "sha256"}:
        raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
    payload = bundle["payload"]
    if digest(_json(payload)) != expected_sha or bundle["sha256"] != expected_sha:
        raise WorkbenchError("RECOVERY_DIGEST_MISMATCH")
    return payload


def _read(path, expected_sha):
    payload = _read_envelope(path, expected_sha)
    if (
        set(payload) != {"format", "captured_at", "migrations", "database", "tables", "objects"}
        or type(payload["format"]) is not int
        or payload["format"] != 2
    ):
        raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
    return payload


class _Format2:
    """One JSON document, held in memory. Legacy layouts are normalised in `tables`."""

    format = 2
    max_rows = MAX_FORMAT2_ROWS
    max_object_bytes = MAX_OBJECT_BYTES

    def __init__(self, payload):
        self.header = payload
        self.tables = payload["tables"]

    def records(self):
        """(table, row, text) for each row, then (None, digest, bytes) for each object."""
        with _bundle_errors():
            for name in CORE + RETRIEVAL:
                if name in self.tables:
                    if not isinstance(self.tables[name], list):
                        raise ValueError
                    for row in self.tables[name]:
                        if not isinstance(row, dict):
                            raise ValueError
                        yield name, row, json.dumps(row)
            for sha, encoded in sorted(self.header["objects"].items()):
                yield None, sha, base64.b64decode(encoded, validate=True)


class _Format3:
    """Lines of one open file. Each pass checks the whole file against the digest."""

    format = 3
    max_rows = MAX_ROWS
    max_object_bytes = MAX_FILE

    def __init__(self, stream, expected_sha):
        self.stream = stream
        self.expected_sha = expected_sha
        self.header = None
        for _ in self.records():
            break

    def records(self):
        """(table, row, text) for each row, then (None, digest, bytes) for each object.

        Only a pass that ends without an error has read the file of the digest.
        """
        with _bundle_errors():
            yield from self._scan()

    def _scan(self):
        sha, size = hashlib.sha256(), 0

        def read(count, line=False):
            nonlocal size
            data = self.stream.readline(count) if line else self.stream.read(count)
            size += len(data)
            if size > MAX_FILE:
                raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
            sha.update(data)
            return data

        def line():
            data = read(MAX_RECORD + 1, line=True)
            if len(data) > MAX_RECORD:
                raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
            if not data.endswith(b"\n"):
                raise ValueError
            return data

        self.stream.seek(0)
        kind, header = json.loads(line())
        if (
            kind != "checkpoint"
            or set(header) != {"format", "captured_at", "migrations", "database", "tables"}
            or type(header["format"]) is not int
            or header["format"] != 3
            or header["tables"] not in (list(CORE), list(CORE + RETRIEVAL))
        ):
            raise ValueError
        self.header = header
        rows, counts, pending = 0, {}, line()
        for name in header["tables"]:
            if pending != _json(["table", name]) + b"\n":
                raise ValueError
            counts[name] = 0
            while (pending := line()).startswith(ROW):
                text = pending[len(ROW) : -2].decode()
                row = json.loads(text)
                if not pending.endswith(b"]\n") or not isinstance(row, dict):
                    raise ValueError
                counts[name] += 1
                rows += 1
                if rows > MAX_ROWS:
                    raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
                yield name, row, text
        if pending != b'["objects"]\n':
            raise ValueError
        previous, objects, object_bytes = "", 0, 0
        while (marker := json.loads(line()))[0] == "object":
            _, name, length = marker
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[0-9a-f]{64}", name)
                or name <= previous  # Digest order, so that no object occurs twice.
                or type(length) is not int
                or not 0 <= length <= MAX_OBJECT
            ):
                raise ValueError
            previous, objects, object_bytes = name, objects + 1, object_bytes + length
            if objects > MAX_STORE_OBJECTS:
                raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
            data = read(length + 1)
            if len(data) != length + 1 or not data.endswith(b"\n"):
                raise ValueError
            yield None, name, data[:-1]
        trailer = {"rows": rows, "objects": objects, "object_bytes": object_bytes, "tables": counts}
        if marker != ["end", trailer] or read(1):
            raise ValueError
        if sha.hexdigest() != self.expected_sha:
            raise WorkbenchError("RECOVERY_DIGEST_MISMATCH")


def _file_digest(stream):
    stream.seek(0)
    sha, size = hashlib.sha256(), 0
    while block := stream.read(1024 * 1024):
        size += len(block)
        if size > MAX_FILE:
            raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
        sha.update(block)
    return sha.hexdigest()


@contextmanager
def _source(path, expected_sha):
    """Open a checkpoint of either format. A wrong digest is reported before anything else."""
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise WorkbenchError("INVALID_RECOVERY_DIGEST")
    with _open(path, MAX_FILE) as stream:
        first = stream.read(1)
        if first != b"[":
            # Neither format starts so. A damaged or empty file is first a wrong digest.
            if first != b"{" and _file_digest(stream) != expected_sha:
                raise WorkbenchError("RECOVERY_DIGEST_MISMATCH")
            with _bundle_errors():
                payload = _read(path, expected_sha)
            yield _Format2(payload)
            return
        try:
            yield _Format3(stream, expected_sha)
        except WorkbenchError:
            if _file_digest(stream) != expected_sha:
                raise WorkbenchError("RECOVERY_DIGEST_MISMATCH") from None
            raise


class _Inspection:
    """What a first pass learns in bounded memory, before the target is touched."""

    def __init__(self):
        self.policy = {name: [] for name in ("lifecycle_control", *lifecycle.POLICY_TABLES)}
        self.rows = self.objects = self.object_bytes = 0
        self.object_set = hashlib.sha256()
        self.purged = False
        self.provenance_tables = set()


def _inspect(source, purged):
    found = _Inspection()
    policy_rows = policy_bytes = 0
    records = source.records()
    with _bundle_errors():
        for table, first, second in records:
            if table is None:
                if digest(second) != first:
                    raise WorkbenchError("RECOVERY_OBJECT_INTEGRITY_MISMATCH")
                found.objects += 1
                found.object_bytes += len(second)
                found.object_set.update(first.encode())
                if found.object_bytes > source.max_object_bytes:
                    raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
                continue
            found.rows += 1
            if found.rows > source.max_rows:
                raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
            if table in found.policy:
                policy_rows += 1
                policy_bytes += len(_json(first))
                if (
                    policy_rows > lifecycle.MAX_POLICY_ROWS + 1
                    or policy_bytes > lifecycle.MAX_POLICY
                ):
                    raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
                found.policy[table].append(first)
            elif table == "documents":
                found.purged |= (first["source_id"], first["external_key"]) in purged
            else:
                _check_row(table, first)
                if table == "assertion_reviews" or table in DOMAIN_TABLES:
                    found.provenance_tables.add(table)
        if len(found.policy["lifecycle_control"]) != 1:
            raise ValueError
    return found


# Published core version -> the optional retrieval profiles it shipped with.
PUBLISHED_PAIRS = {
    4: (2,),
    5: (2,),
    6: (2,),
    7: (3,),
    8: (3, 4),
    9: (4,),
    10: (4,),
    11: (4,),
    12: (5,),
    13: (5,),
    14: (5,),
    15: (5,),
    16: (5,),
}


def _known_profile5_upgrade(observed, current, core):
    """Only the two named format-3 histories gain a metadata-only profile 6.

    Format 2 also uses this predicate for the previously current core17/profile5
    pair, without running a legacy data-layout normalizer. Exact current history
    was independently validated against packaged bytes before this comparison.
    A future core/profile is not implicitly qualified by an arbitrary prefix.
    """
    target = {str(i) for i in range(1, 18)} | {f"retrieval/{i}" for i in range(1, 7)}
    if core not in (16, 17) or set(current) != target:
        return False
    expected = {
        key: value
        for key, value in current.items()
        if key != "retrieval/6" and not (core == 16 and key == "17")
    }
    return observed == expected


def _known_legacy_history(observed, current, version):
    """Only exact published core/profile pairs older than the current history.

    The current target history has already been checked against every packaged
    migration. Do not treat an arbitrary prefix, missing profile or unknown hash
    as proof of a compatible earlier data contract.
    """
    if version not in PUBLISHED_PAIRS:
        return False
    for profile in PUBLISHED_PAIRS[version]:
        keys = {str(i) for i in range(1, version + 1)}
        keys |= {f"retrieval/{i}" for i in range(1, profile + 1)}
        if not keys.issubset(current):
            continue
        expected = {key: current[key] for key in keys}
        if observed == expected and observed != current:
            return True
    return False


def _adopt(payload, tables, history, names):
    """Normalise a published older format 2 layout in place, and report which one it was."""

    # V6/V7/V8 change defaults, grants and allowed lifecycle actions only.
    # Exact known v5-v8 retain the same core layout; v4 needs an empty schedule.
    # Profiles before 4 have no exclusion table: no generation excluded anything.
    # No schema3/format1 inference or mixed migration history is accepted.
    # Tables introduced after a legacy pair are empty at adoption: no older
    # release recorded remote attempts or retrieval exclusions.
    def latest(prefix):
        return max(
            (
                int(k.removeprefix(prefix))
                for k in payload["migrations"]
                if k.startswith(prefix)
                and k.removeprefix(prefix).isascii()
                and k.removeprefix(prefix).isdigit()
            ),
            default=0,
        )

    core, profile = latest(""), latest("retrieval/")
    absent = ({"remote_operations"} if core < 9 else set()) | (
        {"retrieval_exclusions"} if profile < 4 else set()
    )
    if core < 14:
        absent.update(DOMAIN_TABLES)
    if core < 16:
        absent.add("job_acknowledgements")
    legacy = set(names) - absent
    adopted = {
        version: _known_legacy_history(payload["migrations"], history, version)
        and set(tables) == (legacy - {"collection_state"} if version == 4 else legacy)
        for version in PUBLISHED_PAIRS
    }
    adopted_v4 = adopted[4]
    # Core-only checkpoints shipped at 11 through 16 as well.
    core_only_legacy = (
        core in (11, 12, 13, 14, 15, 16)
        and profile == 0
        and "retrieval/1" not in history
        and payload["migrations"]
        == {k: v for k, v in history.items() if k.isdigit() and int(k) <= core}
        and set(tables) == legacy
    )
    if core_only_legacy:
        adopted[core] = True
    if any(adopted.values()):
        for name in absent & set(names):
            tables[name] = []
        # Core 9 predates settlement; core 10 already preserves settlements.
        if core < 10:
            attempts = tables["remote_operations"]
            if not isinstance(attempts, list) or not all(isinstance(r, dict) for r in attempts):
                raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
            for row in attempts:
                if set(SETTLEMENT_COLUMNS) & set(row):
                    raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
                row.update(dict.fromkeys(SETTLEMENT_COLUMNS))
        if not adopted_v4 and core < 11:
            state = tables["collection_state"]
            if not isinstance(state, list) or not all(isinstance(r, dict) for r in state):
                raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
            for row in state:
                if set(API_STATE_DEFAULTS) & set(row):
                    raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
                row.update({**API_STATE_DEFAULTS, "api_seen_cursors": []})
        if core < 12:
            reviews = tables["assertion_reviews"]
            if not isinstance(reviews, list) or not all(isinstance(row, dict) for row in reviews):
                raise WorkbenchError("INVALID_RECOVERY_BUNDLE")
            for row in reviews:
                if "authority" in row or "database_principal" in row:
                    raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
                row.update(authority="legacy_writer", database_principal=None)
        if core < 13:
            for table, column in (
                ("jobs", "claimed_by"),
                ("remote_operations", "database_principal"),
            ):
                for row in tables[table]:
                    if column in row:
                        raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
                    row[column] = None
        # Before core 15 an item that could not be stored failed its run.
        if core < 15:
            for row in tables["collection_runs"]:
                if "refused_documents" in row:
                    raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
                row["refused_documents"] = 0
    if adopted_v4:
        tables["collection_state"] = []
        if any("http_status" in row for row in tables["collection_runs"]):
            raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
        for row in tables["collection_runs"]:
            row["http_status"] = None
    return adopted


def restore(
    db: Database,
    path: Path,
    expected_sha: str,
    root: Path,
    *,
    policy_path: Path,
    policy_sha: str,
    minimum_revision: int,
    max_bytes: int = DEFAULT_MAX_BYTES,
):
    """Only an empty migrated target and an absent object root. Never executes bundle SQL."""
    policy = _read_envelope(policy_path, policy_sha, limit=lifecycle.MAX_POLICY)
    lifecycle.validate_policy(policy)
    with _source(path, expected_sha) as source:
        found = _inspect(source, lifecycle.purged_keys(policy))
        replaced = lifecycle.reconcile_policy(found.policy, policy, minimum_revision)
        if found.purged:
            raise WorkbenchError("RECOVERY_PURGED_CONTENT_PRESENT")
        # The new store takes the operator's budget, so refuse before anything is created.
        if found.object_bytes > max_bytes:
            raise WorkbenchError("EVIDENCE_BUDGET_EXHAUSTED")
        with _faults():
            with closing(db.connect()) as conn:
                conn.execute("SELECT pg_advisory_xact_lock(418287405)")
                conn.execute("SELECT set_config('statement_timeout',%s,true)", (STATEMENT_TIMEOUT,))
                _require_restore_owner(conn, found.provenance_tables)
                history = _history(conn)
                _full_visibility(conn)
                names = CORE + (RETRIEVAL if "retrieval/1" in history else ())
                header = source.header
                profile5_upgrade = any(
                    _known_profile5_upgrade(header["migrations"], history, core)
                    for core in (16, 17)
                )
                if source.format == 2:
                    adopted = _adopt(header, source.tables, history, names)
                    compatible = set(source.tables) == set(names) and (
                        history == header["migrations"] or any(adopted.values()) or profile5_upgrade
                    )
                else:
                    # Preserve the published core-only pair and the exact 16/5
                    # pair. Core16/profile6 never shipped and is not inferred.
                    adopted = dict.fromkeys(PUBLISHED_PAIRS, False)
                    adopted[16] = (
                        "retrieval/1" not in history
                        and header["migrations"] == {k: v for k, v in history.items() if k != "17"}
                    ) or _known_profile5_upgrade(header["migrations"], history, 16)
                    compatible = header["tables"] == list(names) and (
                        header["migrations"] == history or adopted[16] or profile5_upgrade
                    )
                if not compatible or _database_identity(conn, history) != header["database"]:
                    raise WorkbenchError("RECOVERY_SCHEMA_MISMATCH")
                conn.execute(
                    sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
                        sql.SQL(",").join(sql.Identifier("ow", name) for name in names)
                    )
                )
                _require_empty(conn, names)
                records = source.records()
                try:
                    with lifecycle.capacity_errors():
                        count, pending = _load(conn, records, names, replaced, source.format)
                    with _bundle_errors():
                        _verify_provenance(conn, names)
                # A constraint refuses a broken reference or span before the checks above.
                except psycopg.IntegrityError:
                    raise WorkbenchError("RECOVERY_PROVENANCE_MISMATCH") from None
                except psycopg.DataError:
                    raise WorkbenchError("INVALID_RECOVERY_BUNDLE") from None
                referenced = hashlib.sha256()
                for sha in _references(conn):
                    referenced.update(sha.encode())
                if referenced.digest() != found.object_set.digest():
                    raise WorkbenchError("RECOVERY_OBJECT_SET_MISMATCH")
                # Exclusive creation prevents mixing snapshots or overwriting another store.
                parent = os.open(root.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.mkdir(root.name, mode=0o700, dir_fd=parent)
                    os.fsync(parent)  # The new root entry must survive before acceptance.
                finally:
                    os.close(parent)
                store = EvidenceStore(root, max_bytes=max_bytes)
                with store.acceptance(conn, exclusive=True):
                    with store.fill_empty() as add:
                        # The end of the records checks the digest, before the commit.
                        while pending is not None:
                            _, sha, data = pending
                            if digest(data) != sha or add(data) != sha:
                                raise WorkbenchError("RECOVERY_OBJECT_INTEGRITY_MISMATCH")
                            pending = next(records, None)
                    quarantined = _quarantine(conn, history)
    return {
        "sha256": expected_sha,
        "rows": count,
        "objects": found.objects,
        "quarantined_jobs": quarantined,
        "sources_enabled": False,
        "status": "restored_requires_operator_reconciliation",
        "policy_sha256": policy_sha,
        "policy_revision": policy["control"]["revision"],
        "adopted_retrieval_v5": (
            "retrieval/6" in history
            and "retrieval/5" in header["migrations"]
            and "retrieval/6" not in header["migrations"]
        ),
        **{f"adopted_core_v{version}": value for version, value in adopted.items()},
    }


def _require_empty(conn, names):
    for name in names:
        if name == "lifecycle_control":
            control = conn.execute("SELECT revision FROM ow.lifecycle_control").fetchone()
            if not control or control["revision"] != 0:
                raise WorkbenchError("RECOVERY_TARGET_NOT_EMPTY")
        elif conn.execute(
            sql.SQL("SELECT 1 FROM ow.{} LIMIT 1").format(sql.Identifier(name))
        ).fetchone():
            raise WorkbenchError("RECOVERY_TARGET_NOT_EMPTY")


def _insert_batch(conn, query, batch, policy):
    if policy:
        # The policy trigger accounts for all inserted rows in one statement.
        # Repeated singleton updates otherwise accumulate a long version chain
        # inside the restore transaction. Bind one array of validated records.
        conn.execute(query, ("[" + ",".join(text for (text,) in batch) + "]",))
    else:
        conn.cursor().executemany(query, batch)


def _load(conn, records, names, replaced, form):
    """Insert the rows with fixed table names and bound values.

    The policy tables come from the reconciled policy. Returns the number of rows and
    the first record after them.
    """
    count = metadata = 0
    pending = next(records, None)
    for name in names:
        columns = _columns(conn, name)
        identifiers = sql.SQL(",").join(map(sql.Identifier, columns))
        policy = name in lifecycle.POLICY_TABLES
        populate = "jsonb_populate_recordset" if policy else "jsonb_populate_record"
        query = sql.SQL(
            "INSERT INTO ow.{} ({}) OVERRIDING SYSTEM VALUE "
            "SELECT {} FROM {}(NULL::ow.{},%s::jsonb)"
        ).format(
            sql.Identifier(name),
            identifiers,
            identifiers,
            sql.Identifier("pg_catalog", populate),
            sql.Identifier(name),
        )
        batch, size = [], 0
        rows = ((row, json.dumps(row)) for row in replaced.get(name, []))
        while True:
            if (item := next(rows, None)) is not None:
                row, text = item
            elif pending is not None and pending[0] == name:
                _, row, text = pending
                pending = next(records, None)
                if name in replaced:
                    continue
            else:
                break
            count += 1
            if set(row) != set(columns):
                raise WorkbenchError("RECOVERY_COLUMNS_MISMATCH")
            if form == 2:
                metadata += len(_json(row))
                if count > MAX_FORMAT2_ROWS or metadata > MAX_METADATA:
                    raise WorkbenchError("RECOVERY_LIMIT_EXCEEDED")
            if name == "lifecycle_control":
                conn.execute(
                    "UPDATE ow.lifecycle_control SET dataset_id=%s,revision=%s",
                    (row["dataset_id"], row["revision"]),
                )
                continue
            batch.append((text,))
            size += len(text)
            if len(batch) >= BATCH_ROWS or size >= BATCH_BYTES:
                _insert_batch(conn, query, batch, policy)
                batch, size = [], 0
        if batch:
            _insert_batch(conn, query, batch, policy)
    return count, pending


def _quarantine(conn, history):
    """Do not revive work or external effects from a historical checkpoint."""
    quarantined = conn.execute("""UPDATE ow.jobs SET status='failed',fence=NULL,
        lease_until=NULL,last_error='RECOVERY_RECONCILIATION_REQUIRED',
        updated_at=clock_timestamp() WHERE status IN ('ready','running') RETURNING job_id,
        attempt""").fetchall()
    for name, column in SEQUENCES.items():
        conn.execute(
            sql.SQL(
                "SELECT setval(pg_get_serial_sequence(%s,%s),"
                "coalesce(max({}),1),max({}) IS NOT NULL) FROM ow.{}"
            ).format(sql.Identifier(column), sql.Identifier(column), sql.Identifier(name)),
            ("ow." + name, column),
        )
    conn.cursor().executemany(
        "INSERT INTO ow.job_events(job_id,attempt,event,code) "
        "VALUES (%s,%s,'failed','RECOVERY_RECONCILIATION_REQUIRED')",
        [(row["job_id"], row["attempt"]) for row in quarantined],
    )
    conn.execute("UPDATE ow.sources SET enabled=false")
    conn.execute(
        "UPDATE ow.collection_state SET etag=NULL,last_modified=NULL,"
        "raw_sha256=NULL,failures=0,next_attempt=clock_timestamp(),"
        "api_cursor=NULL,api_profile_sha256=NULL,api_page=0,api_seen_cursors='[]'::jsonb"
    )
    conn.execute("""UPDATE ow.collection_runs SET status='interrupted',
        error_code='RECOVERY_RECONCILIATION_REQUIRED',finished_at=clock_timestamp()
        WHERE status='running'""")
    if "retrieval/1" in history:
        conn.execute("""UPDATE ow.retrieval_generations SET status='failed',
            error_code='RECOVERY_RECONCILIATION_REQUIRED' WHERE status='building'""")
    return len(quarantined)
