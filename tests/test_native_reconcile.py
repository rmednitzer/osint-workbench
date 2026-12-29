"""Actual CLI refusals keep the exact private uncertain-work reservation."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from osint_workbench.inference_state import admission
from osint_workbench.local_generation import GeneratorManifest, _process_start, file_digest


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("missing", "INFERENCE_UNAVAILABLE"),
        ("dead", "INFERENCE_UNAVAILABLE"),
        ("unsafe-file", "INFERENCE_SOCKET_UNSAFE"),
    ],
)
def test_native_reconcile_cli_refuses_unusable_socket_without_changing_receipt(
    monkeypatch, kind, expected
):
    # Keep sockaddr_un short. These are test-owned paths and a synthetic manifest,
    # not a native runtime/model qualification or a database-dependent test.
    with tempfile.TemporaryDirectory(prefix="ow-reconcile-", dir="/tmp") as directory:
        root = Path(directory)
        endpoint = root / "synthetic-private-socket-canary"
        if kind == "dead":
            with socket.socket(socket.AF_UNIX) as dead:
                dead.bind(str(endpoint))
            endpoint.chmod(0o600)
        elif kind == "unsafe-file":
            endpoint.write_bytes(b"synthetic-private-file-canary")
            endpoint.chmod(0o600)
        model = root / "synthetic.gguf"
        model.write_bytes(b"synthetic model fixture")
        manifest = GeneratorManifest(
            socket_path=str(endpoint),
            peer_uid=os.getuid(),
            runtime_binary_sha256=file_digest(
                f"/proc/{os.getpid()}/exe", 256 * 1024**2, kernel_link=True
            ),
            runtime_source_revision="a" * 40,
            model_path=str(model),
            model_sha256=file_digest(model, 1024),
            model_alias="synthetic",
            context_tokens=4096,
            timeout_seconds=2,
        )
        configuration = root / "generator.json"
        configuration.write_text(manifest.model_dump_json())
        lock = root / "admission.lock"
        monkeypatch.setenv("OW_INFERENCE_LOCK", str(lock))
        with admission() as held:
            receipt = held.create_marker(
                manifest.identity(), {"pid": os.getpid(), "start": _process_start(os.getpid())}
            )
        marker = root / "admission.lock.unknown"
        before, inode = marker.read_bytes(), marker.stat().st_ino
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "osint_workbench.cli",
                "enrich",
                "reconcile",
                "--manifest",
                str(configuration),
            ],
            env={"PATH": os.environ.get("PATH", ""), "OW_INFERENCE_LOCK": str(lock)},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 1 and result.stdout == ""
        assert marker.read_bytes() == before and marker.stat().st_ino == inode
        # Refusal releases admission without clearing or replacing the reservation.
        with admission(allow_uncertain=True) as held:
            assert held.read_marker() == receipt
        assert "canary" not in result.stderr and str(root) not in result.stderr
        assert json.loads(result.stderr) == {"error": expected}
