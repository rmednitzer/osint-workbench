"""Privilege guards and diagnostics; ordinary pytest never starts service units."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _helper():
    script = Path(__file__).resolve().parents[1] / "scripts/test_service_credentials.py"
    spec = importlib.util.spec_from_file_location("credential_service_fixture_test", script)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


@pytest.mark.parametrize(
    "uid,github,runner,code",
    [
        (1000, "true", "github-hosted", "ROOT_REQUIRED"),
        (0, "false", "github-hosted", "GITHUB_ACTIONS_REQUIRED"),
        (0, "true", "self-hosted", "HOSTED_RUNNER_REQUIRED"),
        (0, "true", "github-hosted", "EXECUTABLE_RUNTIME_MOUNT_REQUIRED"),
    ],
)
def test_harness_refuses_unguarded_execution_before_acceptance(
    monkeypatch, capsys, uid, github, runner, code
):
    helper = _helper()
    monkeypatch.setattr(helper.os, "geteuid", lambda: uid)
    monkeypatch.setenv("GITHUB_ACTIONS", github)
    monkeypatch.setenv("RUNNER_ENVIRONMENT", runner)
    noexec = SimpleNamespace(f_flag=os.ST_NOEXEC)
    monkeypatch.setattr(helper.os, "statvfs", lambda path: noexec)
    monkeypatch.setattr(sys, "argv", ["fixture", "--core-venv", "/tmp/ow-reference-core"])

    def forbidden(*args, **kwargs):
        raise AssertionError("privileged mutation before guard acceptance")

    monkeypatch.setattr(helper, "acceptance", forbidden)
    assert helper.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err) == {"accepted": False, "error": code}


def test_actual_child_failure_does_not_publish_stdout_stderr_or_arguments(capsys):
    helper = _helper()
    canary = "synthetic-service-credential-canary"
    with pytest.raises(helper.Rejected, match="^FIXTURE_COMMAND_FAILED$"):
        helper.run(
            [
                sys.executable,
                "-c",
                "import sys;print(sys.argv[1]);print(sys.argv[1],file=sys.stderr);sys.exit(1)",
                canary,
            ]
        )
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


@pytest.mark.parametrize(
    "marker,expected",
    [
        ("RESOLVE:CREDENTIAL_UNSAFE", "DELIVERY_PROBE_RESOLVE_CREDENTIAL_UNSAFE"),
        ("IMPORT:UNEXPECTED", "DELIVERY_PROBE_IMPORT_UNEXPECTED"),
        ("RESOLVE:synthetic-private-canary", "DELIVERY_SERVICE_FAILED"),
        ("synthetic-private-canary:CREDENTIAL_UNSAFE", "DELIVERY_SERVICE_FAILED"),
    ],
)
def test_actual_failed_producer_exposes_only_authored_fixed_diagnostic(marker, expected, capsys):
    helper = _helper()
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys;print('private-canary');"
            "print('CREDENTIAL_PROBE_FAILURE='+sys.argv[1],file=sys.stderr);sys.exit(1)",
            marker,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    process.wait(timeout=5)
    assert helper.producer_failure(process) == expected
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


def test_structural_diagnostic_accepts_only_bounded_metadata(capsys):
    helper = _helper()
    entry = {
        "index": 4,
        "kind": "file",
        "owner": "self",
        "mode": 0o400,
        "single_link": True,
        "bounded_size": True,
    }
    helper.report_structure("CREDENTIAL_PROBE_STRUCTURE=" + json.dumps([entry]))
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.startswith("PUBLIC_CREDENTIAL_STRUCTURE=")
    assert json.loads(captured.out.removeprefix("PUBLIC_CREDENTIAL_STRUCTURE=")) == [entry]


@pytest.mark.parametrize(
    "changed",
    [
        {"path": "/private-canary"},
        {"owner": "private-canary"},
        {"index": 1000},
        {"kind": {"private-canary": True}},
        {"mode": "0400"},
        {"single_link": 1},
    ],
)
def test_structural_diagnostic_rejects_extra_sensitive_or_malformed_data(changed, capsys):
    helper = _helper()
    entry = {
        "index": 4,
        "kind": "file",
        "owner": "self",
        "mode": 0o400,
        "single_link": True,
        "bounded_size": True,
        **changed,
    }
    helper.report_structure("CREDENTIAL_PROBE_STRUCTURE=" + json.dumps([entry]))
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
