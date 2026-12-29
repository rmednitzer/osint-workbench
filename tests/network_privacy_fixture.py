"""Authored resolver answers and observations around the unchanged CLI module.

No peer, process or application operation starts when this helper is imported.
Only validated numeric lower-backend dials can reach a declared owned peer.
"""

import argparse
import functools
import ipaddress
import json
import multiprocessing
import os
import runpy
import ssl
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import httpcore
import httpcore._sync.connection as http_connection

import osint_workbench
from osint_workbench import fetch

PINS = ("93.184.216.34", "93.184.216.35", "93.184.216.36")


def authored_resolver_child(host, port, pipe, *, phase, events, mixed):
    """Replace only OS/NSS answer production; retain real spawn and bounded IPC."""
    try:
        value = Path(phase).read_text()
        assert value in {"initial", "terminal"}
        assert port in {80, 443}
        if host == "feed.fixture.invalid":
            answers = [PINS[0] if value == "initial" else PINS[2]]
            if value == "terminal" and mixed:
                answers.append("127.0.0.1")
        elif host == "auth.fixture.invalid" and value == "initial":
            answers = [PINS[1]]
        else:
            answers = {"error": "DNS_INVALID"}
        packet = json.dumps(answers, separators=(",", ":")).encode()
        assert len(packet) < fetch.MAX_DNS_PACKET
        record = {
            "pid": os.getpid(),
            "at": time.monotonic_ns(),
            "host": host,
            "port": port,
            "phase": value,
            "answers": answers,
            "packet_bytes": len(packet),
            "start_method": multiprocessing.get_start_method(),
        }
        target = Path(events) / f"resolver-{os.getpid()}.json"
        with target.open("x") as output:
            output.write(json.dumps(record))
        pipe.send_bytes(packet)
    finally:
        pipe.close()


def resolver_events(directory):
    records = [json.loads(path.read_text()) for path in Path(directory).glob("resolver-*.json")]
    assert len(records) <= 6
    return sorted(records, key=lambda value: value["at"])


def receiver_threads():
    return {
        thread.ident
        for thread in threading.enumerate()
        if thread.name == "ow-dns-receiver" and thread.is_alive()
    }


@contextmanager
def instrument(*, phase, events, routes, mixed=False, ca=None):
    """Observe real resolve/policy/TLS, routing only its final numeric connector."""
    context = multiprocessing.get_context("spawn")
    original_connect = httpcore.SyncBackend.connect_tcp
    original_context = http_connection.default_ssl_context
    children, before = [], receiver_threads()
    observed = {
        "pid": os.getpid(),
        "origin": osint_workbench.__file__,
        "httpcore_version": httpcore.__version__,
        "python": sys.version.split()[0],
        "openssl": ssl.OPENSSL_VERSION,
        "isolated": bool(sys.flags.isolated),
        "dials": [],
        "tls_contexts": [],
    }

    class ObservedContext:
        def Pipe(self, *args, **kwargs):
            return context.Pipe(*args, **kwargs)

        def Process(self, *args, **kwargs):
            process = context.Process(*args, **kwargs)
            children.append(process)
            return process

    def get_context(method):
        assert method == "spawn"
        return ObservedContext()

    def connect(self, host, port, **kwargs):
        host = host.decode("ascii") if isinstance(host, bytes) else host
        observed["dials"].append([host, port])
        # Record before refusal. There is deliberately no route for loopback,
        # a DNS label, a changed port, or an unexpected eligible public address.
        assert len(observed["dials"]) <= 6
        assert host in PINS and str(ipaddress.ip_address(host)) == host
        assert ipaddress.ip_address(host).is_global
        assert (host, port) in routes, "unexpected logical dial refused before socket I/O"
        return original_connect(self, "127.0.0.1", routes[(host, port)], **kwargs)

    def trusted_context():
        value = original_context()
        assert value.verify_mode == ssl.CERT_REQUIRED and value.check_hostname
        if ca is not None:
            value.load_verify_locations(cafile=str(ca))
        observed["tls_contexts"].append(
            {"required": value.verify_mode == ssl.CERT_REQUIRED, "hostname": value.check_hostname}
        )
        return value

    with ExitStack() as stack:
        stack.enter_context(patch.object(fetch.multiprocessing, "get_context", get_context))
        stack.enter_context(
            patch.object(
                fetch,
                "_resolve_child",
                functools.partial(
                    authored_resolver_child, phase=str(phase), events=str(events), mixed=mixed
                ),
            )
        )
        stack.enter_context(patch.object(httpcore.SyncBackend, "connect_tcp", connect))
        stack.enter_context(patch.object(http_connection, "default_ssl_context", trusted_context))
        try:
            yield observed
        finally:
            observed["children_clean_on_return"] = all(
                process.pid is not None and not process.is_alive() for process in children
            )
            observed["receiver_threads_clean_on_return"] = receiver_threads() == before
            observed["children"] = [
                {"pid": process.pid, "exitcode": process.exitcode} for process in children
            ]
            for process in children:
                if process.pid is not None and process.is_alive():
                    process.terminate()
                    process.join(timeout=1)
                    if process.is_alive():
                        process.kill()
                        process.join(timeout=1)
                if process.pid is not None:
                    assert not process.is_alive(), "owned resolver child survived cleanup"
                    process.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("spec", type=Path)
    parser.add_argument("cli", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text())
    sentinel = os.path.abspath(spec["sentinel"])
    opens, parser_spawns = [], []

    def audit(event, arguments):
        if event == "subprocess.Popen":
            executable, command = arguments[:2]
            parser_spawns.append(
                {
                    "interpreter_matches": executable == sys.executable,
                    "fixed_parser": command
                    == [
                        sys.executable,
                        "-I",
                        "-m",
                        "osint_workbench.feed_parser",
                        "acq23-selected",
                    ],
                }
            )
            assert len(parser_spawns) <= 2
            return
        if event != "open" or not isinstance(arguments[0], (str, bytes, os.PathLike)):
            return
        if os.path.abspath(os.fsdecode(arguments[0])) != sentinel:
            return
        opens.append("open")
        assert len(opens) <= 8
        if spec["deny_sentinel"]:
            raise OSError("authored selected-file denial")

    routes = {(host, port): target for host, port, target in spec["routes"]}
    sys.addaudithook(audit)
    cli_args = args.cli[1:] if args.cli[:1] == ["--"] else args.cli
    sys.argv = ["osint-workbench", *cli_args]
    observed = {}
    try:
        with instrument(phase=spec["phase"], events=spec["events"], routes=routes) as observed:
            # Instrumented normal module entry, not an unwrapped console script.
            # The real CLI config, collector login, parser child, DB and CAS remain.
            runpy.run_module("osint_workbench.cli", run_name="__main__")
    finally:
        observed["sentinel_opens"] = len(opens)
        observed["parser_spawns"] = parser_spawns
        Path(spec["observation"]).write_text(json.dumps(observed))


if __name__ == "__main__":
    main()
