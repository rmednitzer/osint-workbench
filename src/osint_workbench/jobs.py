"""Database-clock leases and logical cancellation; no remote exactly-once claim."""

import json
import re
import uuid
from contextlib import nullcontext

from psycopg.types.json import Jsonb

from .database import Database
from .errors import WorkbenchError
from .lifecycle import assert_document_visible

MAX_LISTED = 500
# Codes that follow from the stored job, its immutable rows or the definition that its
# kind binds. A second run gives the same result. A code that a fixable cause can also
# raise is left out. So are the codes that judge model output, which a second request
# can change.
_NEVER_SUCCEEDS = frozenset(
    {
        "CHUNK_DOWNSTREAM_MISMATCH",
        "CHUNK_INTEGRITY_MISMATCH",
        "DOCUMENT_INTEGRITY_MISMATCH",
        "ENRICHMENT_DOCUMENT_LIMIT",
        # The kind binds the context size, or the input limit of the route.
        "GENERATION_CONTEXT_EXCEEDED",
        "INCOMPATIBLE_GENERATOR",
        "INVALID_GENERATION_INPUT",
        "INVALID_JOB_PAYLOAD",
        "JOB_PROVENANCE_MISMATCH",
        "LOCAL_API_DATA_CLASS_DENIED",
        "LOCAL_API_INPUT_LIMIT",
        "REMOTE_DATA_CLASS_NOT_ALLOWED",
        "REMOTE_DATA_CLASS_UNKNOWN",
        # "enabled" is part of the route definition that the kind binds.
        "REMOTE_ROUTE_DISABLED",
        "REMOTE_SOVEREIGNTY_NONCONFORMING",
        "REMOTE_SOVEREIGNTY_UNKNOWN",
        "REMOTE_TASK_NOT_ALLOWED",
    }
)
# True while the event that the acknowledgement names is the newest one of its job. A
# row with any other event number, also a larger one, does not count.
_ACKNOWLEDGED = """EXISTS(SELECT 1 FROM ow.job_acknowledgements a WHERE a.job_id=j.job_id
  AND a.event_id=coalesce((SELECT max(e.event_id) FROM ow.job_events e
                           WHERE e.job_id=j.job_id),0))"""


def bounded_json(value: dict) -> Jsonb:
    try:
        if not isinstance(value, dict) or len(json.dumps(value, allow_nan=False).encode()) > 65536:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise WorkbenchError("INVALID_JOB_PAYLOAD") from None
    return Jsonb(value)


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise WorkbenchError("INVALID_JOB_IDENTITY") from None


def _seconds(value):
    if type(value) is not int or not 1 <= value <= 3600:
        raise WorkbenchError("INVALID_LEASE")
    return value


def _code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", value):
        raise WorkbenchError("INVALID_FAILURE_CODE")


def _kinds(value):
    if value is not None and (
        not value or len(value) > 32 or any(not isinstance(k, str) or not k for k in value)
    ):
        raise WorkbenchError("INVALID_JOB_KINDS")


class Jobs:
    def __init__(self, database: Database):
        self.database = database

    @staticmethod
    def event(conn, row, event, code=None):
        conn.execute(
            "INSERT INTO ow.job_events(job_id,attempt,fence,event,code) VALUES (%s,%s,%s,%s,%s)",
            (row["job_id"], row["attempt"], row["fence"], event, code),
        )

    @staticmethod
    def locked(conn, job_id, fence):
        row = conn.execute(
            "SELECT * FROM ow.jobs WHERE job_id=%s FOR UPDATE", (_uuid(job_id),)
        ).fetchone()
        # Check the database clock after acquiring the lock, including lock wait time.
        live = (
            row
            and conn.execute(
                "SELECT %s > clock_timestamp() AS live", (row["lease_until"],)
            ).fetchone()["live"]
        )
        if not row or row["status"] != "running" or row["fence"] != _uuid(fence) or not live:
            raise WorkbenchError("STALE_JOB_LEASE")
        return row

    def due(self, *, kinds: list[str] | None = None, limit: int = 1) -> list[dict]:
        """Return the payloads of the next due jobs without a lease, attempt or event.

        Condition and order are those of claim(). This is an observation, not a
        reservation: a claim can still find nothing.
        """
        _kinds(kinds)
        with self.database.connect() as conn:
            rows = conn.execute(
                """SELECT payload FROM ow.jobs WHERE
                    ((status='ready' AND available_at<=clock_timestamp()) OR
                     (status='running' AND lease_until<=clock_timestamp()))
                    AND (%s::text[] IS NULL OR kind=ANY(%s::text[]))
                    ORDER BY available_at,created_at,job_id LIMIT %s""",
                (kinds, kinds, limit),
            ).fetchall()
        return [row["payload"] for row in rows]

    def claim(
        self,
        *,
        kinds: list[str] | None = None,
        lease_seconds: int = 30,
        before_claim=None,
        transaction=None,
    ):
        """A supplied transaction owns the provisional claim and its event."""
        _seconds(lease_seconds)
        _kinds(kinds)
        with self.database.connect() if transaction is None else nullcontext(transaction) as conn:
            # Reap a bounded number of exhausted leases, then leave the rest for a later poll.
            for _ in range(64):
                row = conn.execute(
                    """SELECT * FROM ow.jobs WHERE
                    ((status='ready' AND available_at<=clock_timestamp()) OR
                     (status='running' AND lease_until<=clock_timestamp()))
                    AND (%s::text[] IS NULL OR kind=ANY(%s::text[]))
                    ORDER BY available_at,created_at,job_id FOR UPDATE SKIP LOCKED LIMIT 1""",
                    (kinds, kinds),
                ).fetchone()
                if row is None:
                    return None
                if row["status"] == "running":
                    self.event(conn, row, "expired", "LEASE_EXPIRED")
                if row["attempt"] >= row["max_attempts"]:
                    conn.execute(
                        """UPDATE ow.jobs SET status='failed',last_error='ATTEMPTS_EXHAUSTED',
                        lease_until=NULL,fence=NULL,updated_at=clock_timestamp() WHERE job_id=%s""",
                        (row["job_id"],),
                    )
                    self.event(conn, row, "failed", "ATTEMPTS_EXHAUSTED")
                    continue
                if before_claim is not None:
                    # Check the locked candidate after reaping and before spending an attempt.
                    before_claim(conn, row)
                claimed = conn.execute(
                    """UPDATE ow.jobs SET status='running',attempt=attempt+1,fence=%s,
                    lease_until=clock_timestamp()+make_interval(secs=>%s),
                    updated_at=clock_timestamp() WHERE job_id=%s RETURNING *""",
                    (uuid.uuid4(), lease_seconds, row["job_id"]),
                ).fetchone()
                self.event(conn, claimed, "claimed")
                return claimed
        return None

    def finish(self, job_id, fence, result):
        result = bounded_json(result)
        with self.database.connect() as conn:
            row = self.locked(conn, job_id, fence)
            self.finish_locked(conn, row, result)

    def finish_locked(self, conn, row, result):
        accepted = conn.execute(
            """UPDATE ow.jobs SET status='succeeded',result=%s,lease_until=NULL,
            updated_at=clock_timestamp(),last_error=NULL WHERE job_id=%s AND status='running'
            AND fence=%s AND lease_until>clock_timestamp() RETURNING job_id""",
            (result, row["job_id"], row["fence"]),
        ).fetchone()
        if not accepted:
            raise WorkbenchError("STALE_JOB_LEASE")
        self.event(conn, row, "succeeded")

    def renew(self, job_id, fence, lease_seconds=30):
        _seconds(lease_seconds)
        with self.database.connect() as conn:
            row = conn.execute(
                """UPDATE ow.jobs SET lease_until=clock_timestamp()+make_interval(secs=>%s),
                updated_at=clock_timestamp() WHERE job_id=%s AND fence=%s
                AND status='running' AND lease_until>clock_timestamp() RETURNING lease_until""",
                (lease_seconds, _uuid(job_id), _uuid(fence)),
            ).fetchone()
            if not row:
                raise WorkbenchError("STALE_JOB_LEASE")
            return row["lease_until"]

    def fail(self, job_id, fence, code: str, *, retryable=True):
        _code(code)
        with self.database.connect() as conn:
            row = self.locked(conn, job_id, fence)
            retry = retryable and row["attempt"] < row["max_attempts"]
            delay = min(3600, 2 ** min(row["attempt"], 12))
            conn.execute(
                """UPDATE ow.jobs SET status=%s,last_error=%s,fence=NULL,lease_until=NULL,
                available_at=clock_timestamp()+make_interval(secs=>%s),
                updated_at=clock_timestamp() WHERE job_id=%s""",
                ("ready" if retry else "failed", code, delay, row["job_id"]),
            )
            self.event(conn, row, "retry" if retry else "failed", code)

    def cancel(self, job_id):
        with self.database.connect() as conn:
            row = conn.execute(
                "SELECT * FROM ow.jobs WHERE job_id=%s FOR UPDATE", (_uuid(job_id),)
            ).fetchone()
            if row is None:
                raise WorkbenchError("JOB_NOT_FOUND")
            running = row["status"] == "running"
            if row["status"] in {"ready", "running"}:
                conn.execute(
                    """UPDATE ow.jobs SET status='cancelled',fence=NULL,lease_until=NULL,
                    updated_at=clock_timestamp() WHERE job_id=%s""",
                    (row["job_id"],),
                )
                self.event(conn, row, "cancelled")
                status = "cancelled"
            else:
                status = row["status"]
            return {
                "job_id": str(row["job_id"]),
                "status": status,
                "acceptance_revoked": status == "cancelled",
                "execution_stopped": False if running else None,
            }

    def failed(self, *, kind=None, code=None, include_acknowledged=False, limit=100):
        """List failed jobs, oldest first. Acknowledged jobs are left out by default."""
        if type(limit) is not int or not 1 <= limit <= MAX_LISTED:
            raise WorkbenchError("INVALID_LIST_LIMIT")
        if kind is not None:
            _kinds([kind])
        if code is not None:
            _code(code)
        with self.database.connect() as conn:
            # _ACKNOWLEDGED is a fixed SQL predicate. Filters and limit are parameters.
            rows = conn.execute(
                "SELECT j.job_id,j.kind,j.last_error,j.attempt,j.max_attempts,j.updated_at,"  # noqa: S608
                "j.payload->>'document_id' AS document_id,"
                + _ACKNOWLEDGED
                + " AS acknowledged FROM ow.jobs j WHERE j.status='failed'"
                " AND (%s::text IS NULL OR j.kind=%s)"
                " AND (%s::text IS NULL OR j.last_error=%s)"
                " AND (%s OR NOT " + _ACKNOWLEDGED + ") ORDER BY j.updated_at,j.job_id LIMIT %s",
                (kind, kind, code, code, include_acknowledged, limit + 1),
            ).fetchall()
        return {"jobs": rows[:limit], "truncated": len(rows) > limit}

    @staticmethod
    def _failed_row(conn, job_id, attempt):
        """Lock a failed job. The attempt binds the command to the failure that was seen."""
        row = conn.execute(
            "SELECT * FROM ow.jobs WHERE job_id=%s FOR UPDATE", (_uuid(job_id),)
        ).fetchone()
        if row is None:
            raise WorkbenchError("JOB_NOT_FOUND")
        if row["status"] != "failed":
            raise WorkbenchError("JOB_NOT_FAILED")
        if type(attempt) is not int or row["attempt"] != attempt:
            raise WorkbenchError("JOB_ATTEMPT_CHANGED")
        return row

    def acknowledge(self, job_id, attempt, actor, rationale):
        """Record that an operator has handled a failure. The job stays failed."""
        if not all(
            isinstance(text, str) and text.strip() and len(text) <= size and "\0" not in text
            for text, size in ((actor, 96), (rationale, 2000))
        ):
            raise WorkbenchError("INVALID_ACKNOWLEDGEMENT")
        with self.database.connect() as conn:
            row = self._failed_row(conn, job_id, attempt)
            # Only the fixed _ACKNOWLEDGED predicate is spliced in. Bind the job ID.
            recorded = not conn.execute(
                "SELECT " + _ACKNOWLEDGED + " AS yes FROM ow.jobs j WHERE j.job_id=%s",  # noqa: S608
                (row["job_id"],),
            ).fetchone()["yes"]
            if recorded:
                conn.execute(
                    """INSERT INTO ow.job_acknowledgements(job_id,event_id,actor,rationale)
                    SELECT %s,coalesce(max(event_id),0),%s,%s FROM ow.job_events
                    WHERE job_id=%s""",
                    (row["job_id"], actor, rationale, row["job_id"]),
                )
        return {"job_id": str(row["job_id"]), "acknowledged": True, "recorded": recorded}

    def requeue(self, job_id, attempt):
        """Return a failed job to the queue within its attempt budget.

        The attempt count is kept, so a lease from before cannot act on the job and
        the maximum still bounds all claims. Refusals name what makes a repetition
        useless or unsafe.
        """
        with self.database.connect() as conn:
            row = self._failed_row(conn, job_id, attempt)
            kind, code = row["kind"], row["last_error"]
            enrichment = re.fullmatch(r"document\.enrich/[0-9a-f]{64}", kind) is not None
            document = row["payload"].get("document_id") if type(row["payload"]) is dict else None
            if not (enrichment or kind == "document.accepted") or type(document) is not str:
                raise WorkbenchError("JOB_KIND_NOT_REQUEUEABLE")
            if row["attempt"] >= row["max_attempts"]:
                raise WorkbenchError("JOB_ATTEMPTS_EXHAUSTED")
            if code in _NEVER_SUCCEEDS:
                raise WorkbenchError("JOB_CANNOT_SUCCEED")
            # The local generator may still hold this request, or its receipt is resolved
            # and the job would fail again without being sent.
            if code == "INFERENCE_OUTCOME_UNKNOWN":
                raise WorkbenchError("JOB_OUTCOME_UNKNOWN")
            if enrichment:
                # A checkpoint does not show what the dataset did after it, for example
                # a remote request that the restored ledger does not hold.
                if code == "RECOVERY_RECONCILIATION_REQUIRED":
                    raise WorkbenchError("JOB_RECOVERY_UNSAFE")
                # The same condition as the replay check of the cloud ledger.
                if conn.execute(
                    "SELECT 1 FROM ow.remote_operations WHERE operation_id=%s "
                    "AND status NOT IN ('denied','released') AND settlement_basis IS NULL",
                    (str(row["job_id"]),),
                ).fetchone():
                    raise WorkbenchError("JOB_REMOTE_UNSETTLED")
            assert_document_visible(conn, document)
            if (
                enrichment
                and not conn.execute(
                    "SELECT 1 FROM ow.active_documents WHERE document_id=%s", (document,)
                ).fetchone()
            ):
                raise WorkbenchError("STALE_ENRICHMENT_SOURCE")
            conn.execute(
                """UPDATE ow.jobs SET status='ready',last_error=NULL,fence=NULL,
                lease_until=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
                WHERE job_id=%s""",
                (row["job_id"],),
            )
            self.event(conn, row | {"fence": None}, "requeued", code)
        return {
            "job_id": str(row["job_id"]),
            "status": "ready",
            "attempt": row["attempt"],
            "max_attempts": row["max_attempts"],
        }

    def inspect(self, job_id):
        with self.database.connect() as conn:
            row = conn.execute(
                """SELECT job_id,kind,status,attempt,max_attempts,available_at,
                lease_until,last_error,created_at,updated_at FROM ow.jobs WHERE job_id=%s""",
                (_uuid(job_id),),
            ).fetchone()
            if not row:
                raise WorkbenchError("JOB_NOT_FOUND")
            row["events"] = conn.execute(
                """SELECT event_id,attempt,event,code,recorded_at FROM ow.job_events
                WHERE job_id=%s ORDER BY event_id LIMIT 1000""",
                (_uuid(job_id),),
            ).fetchall()
            row["acknowledgements"] = conn.execute(
                """SELECT event_id,actor,rationale,database_principal,acknowledged_at
                FROM ow.job_acknowledgements WHERE job_id=%s ORDER BY event_id LIMIT 1000""",
                (_uuid(job_id),),
            ).fetchall()
            return row
