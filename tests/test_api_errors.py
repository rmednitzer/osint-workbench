"""Fixed errors across actual parser and CLI boundaries, plus hostile child replies."""

import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from osint_workbench import api_acquisition, api_parser
from osint_workbench.errors import WorkbenchError


@pytest.mark.parametrize(
    "body,expected",
    [
        (b'{"private-response-canary":true}', "API_INVALID_PAGE"),
        (b" " * (api_parser.MAX_INPUT + 1), "SOURCE_TOO_LARGE"),
    ],
    ids=["invalid-page", "input-byte-limit"],
)
def test_actual_parser_process_preserves_fixed_refusal(body, expected):
    with pytest.raises(WorkbenchError) as caught:
        api_acquisition._documents(body, "fixture", time.monotonic() + 10)
    assert caught.value.args == (expected,)


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (1, b'{"error": "API_RESULT_LIMIT"}', "API_RESULT_LIMIT"),
        (2, b'{"error": "API_INVALID_PAGE"}', "API_PARSE_FAILED"),
        (-9, b'{"error": "API_INVALID_PAGE"}', "API_PARSE_FAILED"),
        (1, b'{"error": "private-child-canary"}', "API_PARSE_FAILED"),
        (1, b'{"error": "API_INVALID_PAGE", "extra": "canary"}', "API_PARSE_FAILED"),
        (1, b'{"error": "canary", "error": "API_INVALID_PAGE"}', "API_PARSE_FAILED"),
        (1, b"not-json API_INVALID_PAGE", "API_PARSE_FAILED"),
        (1, b" " * (16 * 1024 * 1024 + 1), "API_PARSE_FAILED"),
        (0, b'{"error": "API_INVALID_PAGE"}', "API_PARSE_FAILED"),
        (0, b"[" * 2000 + b"0" + b"]" * 2000, "API_PARSE_FAILED"),
    ],
    ids=[
        "expanded-result-limit",
        "unexpected-exit",
        "signal-exit",
        "unknown-code",
        "extra-field",
        "duplicate-key",
        "non-json",
        "output-byte-limit",
        "success-with-error",
        "nested-success-output",
    ],
)
def test_child_diagnostics_cannot_supply_a_public_error(monkeypatch, status, payload, expected):
    def reply(*args, stdout, **kwargs):
        stdout.write(payload)
        return SimpleNamespace(returncode=status)

    monkeypatch.setattr(api_acquisition.subprocess, "run", reply)
    with pytest.raises(WorkbenchError) as caught:
        api_acquisition._documents(b"{}", "fixture", time.monotonic() + 10)
    assert caught.value.args == (expected,)


@pytest.mark.parametrize("profile", ["api", "cloud"])
@pytest.mark.parametrize("kind", ["missing", "directory", "oversize", "malformed"])
def test_actual_cli_has_profile_specific_configuration_errors(tmp_path, profile, kind):
    path = tmp_path / "private-path-canary"
    if kind == "directory":
        path.mkdir()
    elif kind == "oversize":
        path.write_bytes(b" " * 65537)
    elif kind == "malformed":
        path.write_bytes(b'{"private-content-canary":')
    arguments = (
        ["collect-api", "--config", str(path)]
        if profile == "api"
        else ["cloud-exposure", "--cloud-policy", str(path)]
    )
    result = subprocess.run(
        [sys.executable, "-I", "-m", "osint_workbench.cli", *arguments],
        capture_output=True,
        text=True,
        timeout=10,
        env={k: v for k, v in os.environ.items() if not k.startswith("OW_")},
    )
    prefix = "API_CONFIGURATION" if profile == "api" else "CLOUD_POLICY"
    suffix = {
        "missing": "UNAVAILABLE",
        "directory": "INVALID",
        "oversize": "TOO_LARGE",
        "malformed": "INVALID",
    }[kind]
    assert result.returncode == 1 and result.stdout == ""
    assert json.loads(result.stderr) == {"error": f"{prefix}_{suffix}"}
