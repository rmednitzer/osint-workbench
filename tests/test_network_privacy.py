"""Bounded authored network/privacy matrix; no Internet or OS confinement claim."""

import hashlib
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpcore
import psycopg
import pytest

import osint_workbench
from osint_workbench import api_http, fetch
from osint_workbench.database import Database
from osint_workbench.errors import WorkbenchError
from osint_workbench.evidence import EvidenceStore
from tests.network_privacy_fixture import PINS, instrument, resolver_events
from tests.tls_fixture import generate_certificates

PROXY_BODY = b"authored-proxy-positive"
SOURCE, ITEM, TITLE = "acq23-selected", "acq23-item", "Network control"
TEXT = "Authored network evidence."
FEED = (
    '<rss version="2.0"><channel><title>Fixture</title><item>'
    f"<guid>{ITEM}</guid><title>{TITLE}</title><description>{TEXT}</description>"
    "</item></channel></rss>"
).encode()


def response(body=b"", *, location=None, mime=b"text/plain"):
    headers = b"Content-Type: " + mime + b"\r\n"
    status = b"200 OK"
    if location is not None:
        status = b"302 Found"
        headers += b"Location: " + location.encode("ascii") + b"\r\n"
    return (
        b"HTTP/1.1 "
        + status
        + b"\r\n"
        + headers
        + b"Content-Length: "
        + str(len(body)).encode()
        + b"\r\nConnection: close\r\n\r\n"
        + body
    )


@contextmanager
def peer(wires, *, certificate=None, phase=None):
    """Native bounded peer; the original numeric connector creates its socket."""
    observed = {"connections": 0, "requests": [], "sni": [], "errors": []}
    stop, ready = threading.Event(), threading.Event()
    server_context = None
    if certificate is not None:
        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(str(certificate["cert"]), str(certificate["key"]))
        server_context.set_servername_callback(
            lambda connection, name, context: observed["sni"].append(name)
        )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        listener.settimeout(0.05)
        observed["port"] = listener.getsockname()[1]

        def serve():
            ready.set()
            try:
                while not stop.is_set():
                    try:
                        connection, _ = listener.accept()
                    except TimeoutError:
                        continue
                    observed["connections"] += 1
                    assert observed["connections"] <= 8
                    with connection:
                        connection.settimeout(2)
                        stream = (
                            server_context.wrap_socket(connection, server_side=True)
                            if server_context is not None
                            else connection
                        )
                        with stream:
                            request = bytearray()
                            head_deadline = time.monotonic() + 2
                            while b"\r\n\r\n" not in request:
                                remaining = head_deadline - time.monotonic()
                                assert remaining > 0, "owned peer request-head deadline"
                                stream.settimeout(remaining)
                                chunk = stream.recv(1024)
                                assert chunk, "client closed before request head"
                                request.extend(chunk)
                                assert len(request) <= 8192
                            observed["requests"].append(bytes(request))
                            index = len(observed["requests"]) - 1
                            if phase is not None and index == 1:
                                # Advance before the redirect is sent. The next
                                # real spawned resolver must read this new state.
                                phase.write_text("terminal")
                            wire = wires[min(index, len(wires) - 1)]
                            assert len(wire) <= 32768
                            stream.settimeout(2)
                            stream.sendall(wire)
            except Exception as error:
                observed["errors"].append(type(error).__name__)

        thread = threading.Thread(target=serve, name="acq23-owned-peer")
        thread.start()
        try:
            assert ready.wait(2), "owned peer did not become ready"
            yield observed
        finally:
            stop.set()
            thread.join(timeout=7)
            assert not thread.is_alive(), "owned peer did not stop"
            assert observed["errors"] == []


def proxy_values(port):
    url = bytes(httpcore.URL(scheme="http", host="127.0.0.1", port=port)).decode("ascii")
    return {
        **{
            key: url
            for key in (
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
            )
        },
        "NO_PROXY": "",
        "no_proxy": "",
    }


def proxy_positive(trap):
    proxy_url = httpcore.URL(scheme="http", host="127.0.0.1", port=trap["port"])
    with httpcore.HTTPProxy(proxy_url=proxy_url) as proxy:
        result = proxy.request(
            "GET",
            "http://proxy-control.invalid/positive",
            extensions={"timeout": {key: 3 for key in ("connect", "read", "write")}},
        )
    assert result.status == 200 and result.content == PROXY_BODY
    assert trap["connections"] == len(trap["requests"]) == 1
    assert trap["requests"][0].startswith(b"GET http://proxy-control.invalid/positive HTTP/1.1\r\n")


def state_files(directory):
    phase, events = directory / "phase", directory / "events"
    phase.write_text("initial")
    events.mkdir()
    return phase, events


def request_identity(request):
    lines = request.split(b"\r\n")
    hosts = [line.split(b":", 1)[1].strip() for line in lines if line.lower().startswith(b"host:")]
    assert len(hosts) == 1
    return lines[0].decode("ascii"), hosts[0].decode("ascii")


def assert_resolvers(observed, events, expected):
    records = resolver_events(events)
    assert [(row["host"], row["port"], row["phase"], row["answers"]) for row in records] == expected
    assert all(row["start_method"] == "spawn" for row in records)
    assert len({row["pid"] for row in records}) == len(records)
    assert {row["pid"] for row in records} == {row["pid"] for row in observed["children"]}
    assert all(row["pid"] != observed["pid"] for row in records)
    assert all(row["exitcode"] is not None for row in observed["children"])
    assert observed["children_clean_on_return"]
    assert observed["receiver_threads_clean_on_return"]
    assert observed["origin"] == osint_workbench.__file__
    assert observed["httpcore_version"] == "1.0.9"


@pytest.fixture(scope="module", autouse=True)
def tls_environment():
    # Do this before certificate setup and all native client TLS contexts, not
    # merely before requests. The module-local context restores inherited input
    # on teardown, including assertion-failure paths; no shared setting changes.
    with pytest.MonkeyPatch.context() as changes:
        # CPython default contexts honor these TLS inputs; openssl req also
        # honors OPENSSL_CONF before the existing certificate fixture exists.
        for name in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"):
            changes.delenv(name, raising=False)
        yield


@pytest.fixture(scope="module")
def certificates(tmp_path_factory, tls_environment):
    return generate_certificates(tmp_path_factory.mktemp("network-privacy") / "certs")


@pytest.mark.parametrize("transport", ["http", "json-https"])
def test_direct_pool_ignores_positively_observed_environment_proxy(
    tmp_path, monkeypatch, certificates, transport
):
    phase, events = state_files(tmp_path)
    body = b'{"authored":"direct-json"}' if transport == "json-https" else b"direct-http"
    port = 443 if transport == "json-https" else 80
    certificate = certificates.leaves["valid"] if port == 443 else None
    mime = b"application/json" if port == 443 else b"text/plain"
    backend, resolver = fetch._PublicBackend, fetch.resolve
    with peer([response(PROXY_BODY)]) as trap:
        for key, value in proxy_values(trap["port"]).items():
            monkeypatch.setenv(key, value)
        proxy_positive(trap)
        with peer([response(body, mime=mime)], certificate=certificate) as direct:
            with instrument(
                phase=phase,
                events=events,
                routes={(PINS[0], port): direct["port"]},
                ca=certificates.ca,
            ) as observed:
                if port == 443:
                    actual = api_http.request_json(
                        "https://feed.fixture.invalid/records", [], time.monotonic() + 10
                    )
                else:
                    actual = fetch.fetch_response(
                        "http://feed.fixture.invalid/feed", timeout=10
                    ).body
                assert actual == body
                assert fetch._PublicBackend is backend and fetch.resolve is resolver
            assert observed["dials"] == [[PINS[0], port]]
            assert direct["connections"] == len(direct["requests"]) == 1
            assert request_identity(direct["requests"][0]) == (
                "GET /records HTTP/1.1" if port == 443 else "GET /feed HTTP/1.1",
                "feed.fixture.invalid",
            )
            assert direct["sni"] == (["feed.fixture.invalid"] if port == 443 else [])
            assert observed["tls_contexts"] == (
                [{"required": True, "hostname": True}] if port == 443 else []
            )
        assert trap["connections"] == len(trap["requests"]) == 1
    assert_resolvers(observed, events, [("feed.fixture.invalid", port, "initial", [PINS[0]])])


@pytest.mark.parametrize("mixed_terminal", [False, True], ids=["changed-public", "mixed-refused"])
def test_changed_answer_revalidated_on_every_native_tls_redirect(
    tmp_path, monkeypatch, certificates, mixed_terminal
):
    phase, events = state_files(tmp_path)
    body = b"exact-terminal-evidence"
    wires = [
        response(location="https://auth.fixture.invalid/step"),
        response(location="https://feed.fixture.invalid/end"),
        response(body),
    ]
    with peer([response(PROXY_BODY)]) as trap:
        for key, value in proxy_values(trap["port"]).items():
            monkeypatch.setenv(key, value)
        proxy_positive(trap)
        with peer(wires, certificate=certificates.leaves["valid"], phase=phase) as direct:
            with instrument(
                phase=phase,
                events=events,
                mixed=mixed_terminal,
                ca=certificates.ca,
                routes={
                    (pin, 443): direct["port"] for pin in (PINS[:2] if mixed_terminal else PINS)
                },
            ) as observed:
                if mixed_terminal:
                    with pytest.raises(WorkbenchError) as caught:
                        fetch.fetch_response("https://feed.fixture.invalid/start", timeout=10)
                    assert caught.value.args == ("DESTINATION_BLOCKED",)
                else:
                    result = fetch.fetch_response("https://feed.fixture.invalid/start", timeout=10)
                    assert result.status == 200 and result.body == body
            length = 2 if mixed_terminal else 3
            assert direct["connections"] == len(direct["requests"]) == length
            assert (
                direct["sni"]
                == ["feed.fixture.invalid", "auth.fixture.invalid", "feed.fixture.invalid"][:length]
            )
            assert [request_identity(request) for request in direct["requests"]] == [
                ("GET /start HTTP/1.1", "feed.fixture.invalid"),
                ("GET /step HTTP/1.1", "auth.fixture.invalid"),
                ("GET /end HTTP/1.1", "feed.fixture.invalid"),
            ][:length]
            assert observed["dials"] == [[pin, 443] for pin in PINS[:length]]
            assert observed["tls_contexts"] == [{"required": True, "hostname": True}] * length
        assert trap["connections"] == len(trap["requests"]) == 1
    terminal = [PINS[2], "127.0.0.1"] if mixed_terminal else [PINS[2]]
    assert_resolvers(
        observed,
        events,
        [
            ("feed.fixture.invalid", 443, "initial", [PINS[0]]),
            ("auth.fixture.invalid", 443, "initial", [PINS[1]]),
            ("feed.fixture.invalid", 443, "terminal", terminal),
        ],
    )


def sha(value):
    return hashlib.sha256(value).hexdigest()


def object_files(store):
    return {
        str(path.relative_to(store.root)): sha(path.read_bytes())
        for path in store.root.rglob("*")
        if path.is_file()
    }


def counts(roles):
    with psycopg.connect(roles["admin"]) as connection:
        return connection.execute(
            "SELECT (SELECT count(*) FROM ow.collection_runs),"
            "(SELECT count(*) FROM ow.documents),(SELECT count(*) FROM ow.snapshots),"
            "(SELECT count(*) FROM ow.document_heads),(SELECT count(*) FROM ow.jobs)"
        ).fetchone()


@pytest.mark.integration
def test_normal_cli_empty_disabled_and_exact_selected_file_controls(databases, tmp_path):
    _, _, roles = databases
    Database(roles["collector"]).validate_collector()
    store = EvidenceStore(tmp_path / "objects")
    sentinel, empty, disabled = (
        tmp_path / "unselected-sources.json",
        tmp_path / "empty.json",
        tmp_path / "disabled.json",
    )
    sentinel.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": SOURCE,
                        "url": "http://feed.fixture.invalid/feed",
                    }
                ]
            }
        )
    )
    empty.write_text('{"sources":[]}')
    disabled.write_text(
        json.dumps(
            {
                "source_id": "acq23-disabled",
                "endpoint": "https://feed.fixture.invalid/records",
                "enabled": False,
                "rights": "all-existing-uses-permitted",
                "request_billing": "unmetered",
                "auth": {"kind": "none"},
            }
        )
    )
    with psycopg.connect(roles["admin"]) as connection:
        connection.execute(
            "INSERT INTO ow.sources(source_id,enabled) VALUES ('acq23-disabled',true)"
        )
    assert counts(roles) == (0, 0, 0, 0, 0)
    outcomes = []
    helper = Path(__file__).with_name("network_privacy_fixture.py")
    with peer([response(PROXY_BODY)]) as trap:
        proxy_positive(trap)
        with peer([response(FEED, mime=b"application/rss+xml")]) as direct:
            env = {
                "PATH": os.defpath,
                "PYTHONIOENCODING": "utf-8",
                "OW_COLLECTOR_DSN": roles["collector"],
                "OW_EVIDENCE_ROOT": str(store.root),
                "OW_INFERENCE_LOCK": str(tmp_path / "inference.lock"),
                **proxy_values(trap["port"]),
            }

            def invoke(label, command, *, deny=False, selected=False):
                directory = tmp_path / label
                directory.mkdir()
                phase, events = state_files(directory)
                observation, spec = directory / "observation.json", directory / "spec.json"
                spec.write_text(
                    json.dumps(
                        {
                            "phase": str(phase),
                            "events": str(events),
                            "sentinel": str(sentinel.resolve()),
                            "deny_sentinel": deny,
                            "observation": str(observation),
                            "routes": [[PINS[0], 80, direct["port"]]]
                            if selected and not deny
                            else [],
                        }
                    )
                )
                process = subprocess.Popen(
                    [sys.executable, "-I", "-B", str(helper), str(spec), "--", *command],
                    cwd=tmp_path,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
                try:
                    stdout, stderr = process.communicate(timeout=45)
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGTERM)
                        try:
                            process.communicate(timeout=3)
                        except subprocess.TimeoutExpired:
                            os.killpg(process.pid, signal.SIGKILL)
                            process.communicate(timeout=3)
                    assert process.poll() is not None
                observed = json.loads(observation.read_text())
                assert observed["pid"] == process.pid and observed["isolated"]
                assert observed["sentinel_opens"] == (1 if selected else 0)
                assert observed["parser_spawns"] == (
                    [{"interpreter_matches": True, "fixed_parser": True}]
                    if selected and not deny
                    else []
                )
                expected = (
                    [("feed.fixture.invalid", 80, "initial", [PINS[0]])]
                    if selected and not deny
                    else []
                )
                assert_resolvers(observed, events, expected)
                assert observed["dials"] == ([[PINS[0], 80]] if expected else [])
                assert trap["connections"] == len(trap["requests"]) == 1
                outcomes.append({"label": label, "exit": process.returncode, **observed})
                return process.returncode, stdout, stderr

            # Normal selected config is the non-vacuous reader, network, login,
            # parser-child and native DB/CAS acceptance control.
            code, stdout, stderr = invoke(
                "selected", ["collect", "--config", str(sentinel)], selected=True
            )
            assert code == 0 and stderr == b""
            result = json.loads(stdout)
            snapshot = sha(
                json.dumps([SOURCE, sha(FEED), sha(TEXT.encode()), "feedparser-html/4"]).encode()
            )
            document = sha(json.dumps([SOURCE, sha(ITEM.encode()), snapshot, TITLE, None]).encode())
            assert len(result) == 1 and result[0]["source_id"] == SOURCE
            assert result[0]["status"] == "success" and result[0]["documents"] == 1
            assert result[0]["document_ids"] == [document]
            assert store.get(sha(FEED)) == FEED and store.get(sha(TEXT.encode())) == TEXT.encode()
            with psycopg.connect(roles["admin"]) as connection:
                assert connection.execute(
                    "SELECT document_id,snapshot_id,title,body,published_at FROM ow.documents "
                    "WHERE source_id=%s",
                    (SOURCE,),
                ).fetchall() == [(document, snapshot, TITLE, TEXT, None)]
            before, objects = counts(roles), object_files(store)
            assert before == (1, 1, 1, 1, 1)
            for label, command in [
                ("empty-manual", ["collect", "--config", str(empty)]),
                ("empty-due", ["collect", "--config", str(empty), "--due-only"]),
                ("disabled-api", ["collect-api", "--config", str(disabled)]),
            ]:
                code, stdout, stderr = invoke(label, command)
                assert code == 0 and stderr == b""
                assert json.loads(stdout) == (
                    {"status": "disabled", "documents": 0, "pages": 0}
                    if label == "disabled-api"
                    else {"status": "unconfigured", "sources": 0}
                )
                assert counts(roles) == before and object_files(store) == objects
            code, stdout, stderr = invoke(
                "selected-denied", ["collect", "--config", str(sentinel)], deny=True, selected=True
            )
            assert code == 1 and stdout == b""
            assert json.loads(stderr) == {"error": "INVALID_CONFIGURATION_OR_INPUT"}
            assert counts(roles) == before and object_files(store) == objects
            assert direct["connections"] == len(direct["requests"]) == 1
            assert request_identity(direct["requests"][0]) == (
                "GET /feed HTTP/1.1",
                "feed.fixture.invalid",
            )
        assert trap["connections"] == len(trap["requests"]) == 1
    with psycopg.connect(roles["admin"]) as connection:
        assert connection.execute(
            "SELECT enabled FROM ow.sources WHERE source_id='acq23-disabled'"
        ).fetchone() == (False,)
        assert connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,418287406))", (SOURCE,)
        ).fetchone() == (True,)
        assert connection.execute(
            "SELECT pg_advisory_unlock(hashtextextended(%s,418287406))", (SOURCE,)
        ).fetchone() == (True,)
    assert len({row["pid"] for row in outcomes}) == 5
    (tmp_path / "cli-outcomes.json").write_text(json.dumps(outcomes))
