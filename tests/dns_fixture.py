"""Synthetic DNS answers for the spawned resolver. Keep the child independent of pytest."""

import json
import os
import struct
import threading
from pathlib import Path

ANSWERS = {
    "mixed-v4.fixture.invalid": ["93.184.216.34", "127.0.0.1"],
    "mixed-v6.fixture.invalid": ["93.184.216.34", "fc00::1"],
    "mapped-private.fixture.invalid": ["93.184.216.34", "::ffff:10.0.0.1"],
    "malformed.fixture.invalid": ["93.184.216.34", "not-an-address"],
    "empty.fixture.invalid": [],
    "private.fixture.invalid": ["10.0.0.1"],
    "pin.fixture.invalid": ["93.184.216.34", "8.8.8.8", "93.184.216.34"],
    "too-many.fixture.invalid": ["8.8.8.8"] * 65,
    "maximum.fixture.invalid": ["8.8.8.8"] * 64,
    "too-long.fixture.invalid": ["8" * 65],
    "non-list.fixture.invalid": {"addresses": ["8.8.8.8"]},
    "bad-member.fixture.invalid": [8],
    "limit-error.fixture.invalid": {"error": "DNS_LIMIT"},
    "invalid-error.fixture.invalid": {"error": "DNS_INVALID"},
    "unknown-error.fixture.invalid": {"error": "synthetic-secret-error-canary"},
}


def authored_resolver_child(host, port, pipe):
    """Spawn-importable raw resolver substitute, retaining the actual IPC path."""
    try:
        if host.startswith("hang:"):
            Path(host.removeprefix("hang:")).write_text("resolver-entered")
            threading.Event().wait(60)
        elif host == "oversized-packet.fixture.invalid":
            os.write(pipe.fileno(), struct.pack("!i", 4097))
            threading.Event().wait(60)
        elif host == "truncated-packet.fixture.invalid":
            os.write(pipe.fileno(), struct.pack("!i", 100) + b"x")
        elif host == "malformed-json.fixture.invalid":
            pipe.send_bytes(b"[broken-json")
        else:
            pipe.send_bytes(json.dumps(ANSWERS[host], separators=(",", ":")).encode())
    finally:
        pipe.close()


def partial_resolver_child(pipe, control):
    """Publish an incomplete frame before reporting readiness to the parent."""
    try:
        os.write(pipe.fileno(), struct.pack("!i", 100) + b"x")
        os.write(control.fileno(), b"r")
        threading.Event().wait(60)
    finally:
        pipe.close()
        control.close()
