"""Packaged retrieval history and its owner-published, reader-only version."""

import psycopg

from .errors import WorkbenchError

MIGRATIONS = (
    "retrieval.sql",
    "migrations/retrieval_002_lifecycle.sql",
    "migrations/retrieval_003_purge_role.sql",
    "migrations/retrieval_004_member_exclusions.sql",
    "migrations/retrieval_005_writer_updates.sql",
    "migrations/retrieval_006_profile_status.sql",
)
VERSION = len(MIGRATIONS)


def current(conn):
    """Unknown legacy history needs migration, never a structure-derived version.

    Only the supported reader status/search path uses this projection. Writers
    retain their existing build/activate contract and receive no new grant.
    """
    relation = conn.execute(
        "SELECT to_regclass('ow.retrieval_profile_status') AS relation"
    ).fetchone()["relation"]
    if relation is None:
        return False
    try:
        rows = conn.execute("SELECT version FROM ow.retrieval_profile_status").fetchmany(2)
    except psycopg.errors.InsufficientPrivilege:
        raise WorkbenchError("RETRIEVAL_STATUS_UNAVAILABLE") from None
    except psycopg.errors.UndefinedTable:
        raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH") from None
    if len(rows) != 1 or type(rows[0]["version"]) is not int:
        raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH")
    version = rows[0]["version"]
    if not 1 <= version <= VERSION:
        raise WorkbenchError("RETRIEVAL_MIGRATION_MISMATCH")
    return version == VERSION
