"""Disposable PostgreSQL profile authority, rollback and old-profile boundaries."""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import uuid
from contextlib import contextmanager
from importlib.resources import files

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from osint_workbench.database import Database, migrate
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from osint_workbench.local_encoder import LocalEncoder
from osint_workbench.retrieval_profile import MIGRATIONS, VERSION, current
from osint_workbench.service import ReadService
from osint_workbench.vector_index import migrate_retrieval

pytestmark = pytest.mark.integration


@contextmanager
def published_profile(roles, version):
    name = "ow_test_ret11_" + uuid.uuid4().hex
    extras = []
    with psycopg.connect(roles["admin"], autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    target = {key: make_conninfo(dsn, dbname=name) for key, dsn in roles.items()}
    try:
        migrate(target["admin"])
        if version:
            with psycopg.connect(target["admin"]) as conn:
                for number, path in enumerate(MIGRATIONS[:version], 1):
                    script = files("osint_workbench").joinpath(path).read_bytes()
                    conn.execute(script.decode())
                    conn.execute(
                        "INSERT INTO ow.retrieval_migrations VALUES (%s,%s)",
                        (number, hashlib.sha256(script).hexdigest()),
                    )
        yield target, name, extras
    finally:
        with psycopg.connect(roles["admin"], autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
            for role in extras:
                conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def restricted_migrator(target, database, extras, *, create_schema=False):
    role, password = "ow_ret11_" + uuid.uuid4().hex[:16], secrets.token_urlsafe(24)
    with psycopg.connect(target["admin"]) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
        extras.append(role)
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA ow TO {}").format(sql.Identifier(role)))
        conn.execute(sql.SQL("GRANT SELECT ON ow.migrations TO {}").format(sql.Identifier(role)))
        if conn.execute("SELECT to_regclass('ow.retrieval_migrations')").fetchone()[0]:
            conn.execute(
                sql.SQL("GRANT SELECT ON ow.retrieval_migrations TO {}").format(
                    sql.Identifier(role)
                )
            )
        if create_schema:
            conn.execute(
                sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(role)
                )
            )
    return make_conninfo(target["admin"], user=role, password=password)


def migration_cli(dsn, cwd):
    environment = dict(os.environ, OW_MIGRATION_DSN=dsn)
    return subprocess.run(
        [sys.executable, "-I", "-m", "osint_workbench.cli", "migrate-retrieval"],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_native_projection_is_one_owner_held_reader_column(databases):
    writer, reader, roles = databases
    reader.validate_reader()
    with reader.connect() as conn:
        assert conn.execute("SELECT version FROM ow.retrieval_profile_status").fetchall() == [
            {"version": VERSION}
        ]
        assert not conn.execute(
            "SELECT has_column_privilege(current_user,"
            "'ow.retrieval_profile_status','version',"
            "'SELECT WITH GRANT OPTION') AS allowed"
        ).fetchone()["allowed"]
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute(
            "SELECT v.relowner=h.relowner FROM pg_class v,pg_class h "
            "WHERE v.oid='ow.retrieval_profile_status'::regclass "
            "AND h.oid='ow.retrieval_migrations'::regclass"
        ).fetchone() == (True,)
    for role in ("writer", "collector", "chunk", "local_enricher", "dispatcher", "reviewer"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with psycopg.connect(roles[role]) as conn:
                conn.execute("SELECT version FROM ow.retrieval_profile_status")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with reader.connect() as conn:
            conn.execute("SELECT version,sha256 FROM ow.retrieval_migrations")


@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO ow.retrieval_profile_status(version) VALUES (6)",
        "UPDATE ow.retrieval_profile_status SET version=7",
        "DELETE FROM ow.retrieval_profile_status",
        "ALTER VIEW ow.retrieval_profile_status RENAME TO unsafe_status",
    ],
)
def test_native_reader_cannot_change_projection_or_delegate(databases, query):
    _, reader, _ = databases
    with pytest.raises(psycopg.Error) as observed:
        with reader.connect() as conn:
            conn.execute(query)
    assert observed.value.sqlstate in ("42501", "55000", "0A000")
    reader.validate_reader()


@pytest.mark.parametrize(
    "version,state,code",
    [
        (0, "unconfigured", "RETRIEVAL_UNCONFIGURED"),
        (3, "migration_required", "RETRIEVAL_MIGRATION_REQUIRED"),
        (4, "migration_required", "RETRIEVAL_MIGRATION_REQUIRED"),
        (5, "migration_required", "RETRIEVAL_MIGRATION_REQUIRED"),
        (6, "unconfigured", "RETRIEVAL_UNCONFIGURED"),
    ],
)
def test_native_published_setup_states_precede_encoder_use(
    roles, encoder_bundle, tmp_path, monkeypatch, version, state, code
):
    def forbidden(*args, **kwargs):
        raise AssertionError("No encoder work before profile/generation admission")

    monkeypatch.setattr(LocalEncoder, "query", forbidden)
    with published_profile(roles, version) as (target, _, _):
        store = EvidenceStore(tmp_path / "objects")
        store.put(b"synthetic unused evidence")
        service = ReadService(
            Database(target["reader"]),
            EvidenceStore(store.root, read_only=True),
            encoder=encoder_bundle,
        )
        assert service.status()["retrieval_state"] == state
        with pytest.raises(WorkbenchError, match="^" + code + "$"):
            service.search("synthetic")
        migrate_retrieval(target["admin"])
        migrate_retrieval(target["admin"])
        assert service.status()["retrieval_state"] == "unconfigured"


@pytest.mark.parametrize("grantee", ["PUBLIC", "ow_reader"])
def test_native_unexpected_default_select_is_refused_without_normalizing(roles, grantee):
    with published_profile(roles, 5) as (target, _, _):
        with psycopg.connect(target["admin"]) as conn:
            conn.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA ow GRANT SELECT ON TABLES TO {}"
                ).format(sql.Identifier(grantee) if grantee != "PUBLIC" else sql.SQL("PUBLIC"))
            )
            before = conn.execute(
                "SELECT defaclrole,defaclnamespace,defaclobjtype,defaclacl "
                "FROM pg_default_acl ORDER BY oid"
            ).fetchall()
        try:
            with pytest.raises(WorkbenchError, match="^RETRIEVAL_DEFAULT_ACL_UNSAFE$"):
                migrate_retrieval(target["admin"])
            with psycopg.connect(target["admin"]) as conn:
                assert conn.execute(
                    "SELECT to_regclass('ow.retrieval_profile_status')"
                ).fetchone() == (None,)
                assert conn.execute(
                    "SELECT max(version) FROM ow.retrieval_migrations"
                ).fetchone() == (5,)
                assert (
                    conn.execute(
                        "SELECT defaclrole,defaclnamespace,defaclobjtype,defaclacl "
                        "FROM pg_default_acl ORDER BY oid"
                    ).fetchall()
                    == before
                )
        finally:
            with psycopg.connect(target["admin"]) as conn:
                conn.execute(
                    sql.SQL(
                        "ALTER DEFAULT PRIVILEGES IN SCHEMA ow REVOKE SELECT ON TABLES FROM {}"
                    ).format(sql.Identifier(grantee) if grantee != "PUBLIC" else sql.SQL("PUBLIC"))
                )
                assert conn.execute("SELECT count(*) FROM pg_default_acl").fetchone() == (0,)
        migrate_retrieval(target["admin"])
        with Database(target["reader"]).connect() as conn:
            assert current(conn)


@pytest.mark.parametrize("create_schema", [False, True])
def test_native_provisioning_denial_is_typed_through_cli(roles, tmp_path, create_schema):
    with published_profile(roles, 0) as (target, name, extras):
        dsn = restricted_migrator(target, name, extras, create_schema=create_schema)
        result = migration_cli(dsn, tmp_path)
        assert result.returncode == 1 and result.stdout == ""
        assert json.loads(result.stderr) == {"error": "RETRIEVAL_PROVISIONING_DENIED"}
        with psycopg.connect(target["admin"]) as conn:
            assert conn.execute("SELECT to_regnamespace('ow_vector')").fetchone() == (None,)
            assert conn.execute("SELECT max(version) FROM ow.migrations").fetchone() == (17,)


def test_native_wrong_owner_refuses_without_repair_through_cli(roles, tmp_path):
    with published_profile(roles, 5) as (target, name, extras):
        dsn = restricted_migrator(target, name, extras)
        result = migration_cli(dsn, tmp_path)
        assert result.returncode == 1 and result.stdout == ""
        assert json.loads(result.stderr) == {"error": "RETRIEVAL_MIGRATION_OWNER_REQUIRED"}
        with psycopg.connect(target["admin"]) as conn:
            assert conn.execute("SELECT to_regclass('ow.retrieval_profile_status')").fetchone() == (
                None,
            )
            assert conn.execute("SELECT max(version) FROM ow.retrieval_migrations").fetchone() == (
                5,
            )


def test_native_missing_projection_grant_is_not_uninstalled(databases):
    _, reader, roles = databases
    with psycopg.connect(roles["admin"]) as conn:
        conn.execute("REVOKE SELECT(version) ON ow.retrieval_profile_status FROM ow_reader")
    try:
        reader.validate_reader()
        with reader.connect() as conn:
            with pytest.raises(WorkbenchError, match="^RETRIEVAL_STATUS_UNAVAILABLE$"):
                current(conn)
    finally:
        with psycopg.connect(roles["admin"]) as conn:
            conn.execute("GRANT SELECT(version) ON ow.retrieval_profile_status TO ow_reader")
    reader.validate_reader()


@pytest.mark.parametrize(
    "mutation",
    [
        "DELETE FROM ow.retrieval_migrations WHERE version=5",
        "INSERT INTO ow.retrieval_migrations VALUES (7,repeat('0',64))",
    ],
)
def test_native_gap_or_future_history_cannot_report_ready(roles, mutation):
    with published_profile(roles, 6) as (target, _, _):
        with psycopg.connect(target["admin"]) as conn:
            conn.execute(mutation)
        with Database(target["reader"]).connect() as conn:
            with pytest.raises(WorkbenchError, match="^RETRIEVAL_MIGRATION_MISMATCH$"):
                current(conn)
