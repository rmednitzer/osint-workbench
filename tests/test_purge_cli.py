"""Installed CLI acceptance uses only a disposable fixture's scoped purge login."""

import json
import os
import subprocess
import sys

import pytest

from tests.test_record_purge import context as context
from tests.test_record_purge import retired_document, state

pytestmark = pytest.mark.integration


def test_installed_cli_plan_apply_and_explicit_receipt_replay(context):
    document = retired_document(context)
    path = context["tmp"] / "cli.owpurge"
    env = {**os.environ, "OW_PURGE_DSN": context["purger"]._dsn}

    def run(*args, error=None):
        process = subprocess.run(
            [sys.executable, "-m", "osint_workbench.cli", "purge", *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if error is not None:
            assert process.returncode == 1 and not process.stdout
            assert json.loads(process.stderr) == {"error": error}
            return
        assert process.returncode == 0 and not process.stderr
        assert "password" not in process.stdout.casefold()
        return json.loads(process.stdout)

    planned = run(
        "plan",
        "--file",
        str(path),
        "--document-id",
        document,
        "--operation-id",
        "cli-purge",
        "--actor",
        "synthetic-operator",
        "--rationale",
        "Synthetic CLI acceptance",
    )
    assert planned["counts"]["documents"] == 1
    args = ("--file", str(path), "--sha256", planned["sha256"])
    before = state(context)
    run("receipt", "--file", str(path), error="PURGE_PLAN_DIGEST_REQUIRED")
    run("receipt", *args, error="PURGE_RECEIPT_NOT_FOUND")
    assert state(context) == before
    result = run("apply", *args)
    assert result["sql_deleted"] and not result["replayed"]
    assert not result["physical_erasure"] and result["cas_objects_deleted"] == 0
    assert run("apply", *args) == {**result, "replayed": True}
    after = state(context)
    run("receipt", *args[:-1], "0" * 64, error="RECOVERY_DIGEST_MISMATCH")
    run("receipt", *args, "--operation-id", "other", error="INVALID_PURGE_REQUEST")
    result.pop("replayed")
    assert run("receipt", *args) == {"status": "recorded", "receipt": result}
    assert state(context) == after
