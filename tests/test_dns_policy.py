"""Real resolver-process and TCP boundaries using authored DNS-answer fixtures."""

import json
import multiprocessing
import os
import socket
import threading
import time

import httpcore
import pytest

from osint_workbench import fetch as acquisition
from osint_workbench.errors import WorkbenchError
from tests.dns_fixture import authored_resolver_child, partial_resolver_child


@pytest.mark.parametrize(
    "address",
    [
        "100.64.0.1",
        "100.127.255.255",
        "168.63.129.16",
        "::ffff:168.63.129.16",
        "192.88.99.1",
        "192.88.99.254",
        "3fff::1",
        "3fff:fff:ffff::1",
        "64:ff9b::808:808",
        "64:ff9b:1:abcd::1",
        "2002:808:808::1",
        "2001:0:808:808::1",
    ],
)
def test_special_destination_rejects_the_whole_answer(address):
    with pytest.raises(WorkbenchError, match="^DESTINATION_BLOCKED$"):
        acquisition.public_addresses(["93.184.216.34", address])


def test_public_neighbors_of_special_destinations_remain_eligible():
    addresses = ["100.128.0.1", "168.63.129.17", "192.88.100.1", "3fff:1000::1"]
    assert acquisition.public_addresses(addresses) == addresses


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_explicit_zero_port_is_rejected_before_any_backend_connection(monkeypatch, scheme):
    attempts = []

    def forbidden_connect(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("explicit port zero reached a network backend")

    monkeypatch.setattr(acquisition._PublicBackend, "connect_tcp", forbidden_connect)
    with pytest.raises(WorkbenchError, match="^INVALID_SOURCE_URL$"):
        acquisition.fetch_response(f"{scheme}://feed.fixture.invalid:0/feed", timeout=1)
    assert attempts == []


def observe_spawn_children(monkeypatch):
    context = multiprocessing.get_context("spawn")
    children = []

    class ObservedContext:
        def Pipe(self, *args, **kwargs):
            return context.Pipe(*args, **kwargs)

        def Process(self, *args, **kwargs):
            process = context.Process(*args, **kwargs)
            children.append(process)
            return process

    monkeypatch.setattr(
        acquisition.multiprocessing, "get_context", lambda method: ObservedContext()
    )
    return children


def close_observed_children(children):
    for process in children:
        if process.is_alive():
            process.kill()
            process.join(timeout=2)
        process.close()


def receiver_threads():
    return {
        thread.ident
        for thread in threading.enumerate()
        if thread.name == "ow-dns-receiver" and thread.is_alive()
    }


@pytest.mark.parametrize(
    ("host", "code"),
    [
        ("mixed-v4.fixture.invalid", "DESTINATION_BLOCKED"),
        ("mixed-v6.fixture.invalid", "DESTINATION_BLOCKED"),
        ("mapped-private.fixture.invalid", "DESTINATION_BLOCKED"),
        ("malformed.fixture.invalid", "DNS_INVALID"),
        ("empty.fixture.invalid", "DNS_EMPTY"),
    ],
)
def test_real_spawn_rejects_entire_dns_answer_before_any_tcp_attempt(monkeypatch, host, code):
    attempts = []

    def forbidden_connect(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("a prohibited DNS answer reached the TCP backend")

    monkeypatch.setattr(acquisition, "_resolve_child", authored_resolver_child)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", forbidden_connect)
    with pytest.raises(WorkbenchError) as caught:
        acquisition._PublicBackend(time.monotonic() + 5).connect_tcp(host, 80)
    assert caught.value.code == code and str(caught.value) == code
    assert attempts == []


def test_real_spawn_resolver_deadline_terminates_entered_child(monkeypatch, tmp_path):
    children = observe_spawn_children(monkeypatch)
    before = receiver_threads()
    monkeypatch.setattr(acquisition, "_resolve_child", authored_resolver_child)
    marker = tmp_path / "resolver-started"
    started = time.monotonic()
    try:
        with pytest.raises(WorkbenchError, match="^FETCH_DEADLINE$"):
            acquisition.resolve("hang:" + str(marker), 80, started + 2)
        assert marker.read_text() == "resolver-entered"
        assert 1.5 <= time.monotonic() - started < 5
        assert len(children) == 1 and not children[0].is_alive()
        assert children[0].exitcode is not None and children[0].exitcode != 0
        assert receiver_threads() == before
    finally:
        close_observed_children(children)


def test_partial_ipc_frame_obeys_deadline_and_reaps_child_and_receiver(monkeypatch):
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    control, peer = context.Pipe(duplex=False)
    process = context.Process(target=partial_resolver_child, args=(child, peer), daemon=True)
    before = receiver_threads()
    try:
        # Cold startup has its own end-to-end test. This case starts its short
        # deadline after a real child has published the incomplete frame.
        process.start()
        peer.close()
        assert control.poll(10), "partial-frame sender did not finish startup"
        ready = os.read(control.fileno(), 1)
        assert ready == b"r"

        def require_ready_sender():
            assert process.is_alive()

        class ReadyContext:
            def Pipe(self, *, duplex):
                assert duplex is False
                return parent, child

            def Process(self, **kwargs):
                assert kwargs == {
                    "target": acquisition._resolve_child,
                    "args": ("partial.fixture.invalid", 80, child),
                    "daemon": True,
                }
                return process

        def ready_context(method):
            assert method == "spawn"
            return ReadyContext()

        monkeypatch.setattr(process, "start", require_ready_sender)
        monkeypatch.setattr(acquisition.multiprocessing, "get_context", ready_context)
        started = time.monotonic()
        with pytest.raises(WorkbenchError, match="^FETCH_DEADLINE$"):
            acquisition.resolve("partial.fixture.invalid", 80, started + 0.5)
        assert 0.4 <= time.monotonic() - started < 1.25
        assert not process.is_alive()
        assert process.exitcode is not None and process.exitcode != 0
        assert receiver_threads() == before
    finally:
        close_observed_children([process])
        parent.close()
        child.close()
        control.close()
        peer.close()


@pytest.mark.parametrize(
    ("host", "code"),
    [
        ("too-many.fixture.invalid", "DNS_LIMIT"),
        ("too-long.fixture.invalid", "DNS_LIMIT"),
        ("oversized-packet.fixture.invalid", "DNS_INVALID"),
        ("truncated-packet.fixture.invalid", "DNS_INVALID"),
        ("malformed-json.fixture.invalid", "DNS_INVALID"),
        ("non-list.fixture.invalid", "DNS_INVALID"),
        ("bad-member.fixture.invalid", "DNS_INVALID"),
        ("limit-error.fixture.invalid", "DNS_LIMIT"),
        ("invalid-error.fixture.invalid", "DNS_INVALID"),
        ("unknown-error.fixture.invalid", "DNS_INVALID"),
    ],
)
def test_real_spawn_rejects_oversized_or_invalid_resolver_packets(monkeypatch, host, code):
    children = observe_spawn_children(monkeypatch)
    monkeypatch.setattr(acquisition, "_resolve_child", authored_resolver_child)
    before = receiver_threads()
    started = time.monotonic()
    try:
        with pytest.raises(WorkbenchError) as caught:
            acquisition.resolve(host, 80, started + 2)
        assert caught.value.code == code and str(caught.value) == code
        assert "synthetic-secret-error-canary" not in repr(caught.value)
        assert time.monotonic() - started < 2.5
        assert len(children) == 1 and not children[0].is_alive()
        assert receiver_threads() == before
    finally:
        close_observed_children(children)


def test_real_spawn_accepts_full_sixty_four_address_boundary_before_deduplication(monkeypatch):
    monkeypatch.setattr(acquisition, "_resolve_child", authored_resolver_child)
    before = receiver_threads()
    assert acquisition.resolve("maximum.fixture.invalid", 80, time.monotonic() + 2) == ["8.8.8.8"]
    assert receiver_threads() == before


@pytest.mark.parametrize(
    ("addresses", "code"),
    [
        (["8.8.8.8"] * 65, "DNS_LIMIT"),
        (["synthetic-private-address-canary-" * 3], "DNS_LIMIT"),
        ([8], "DNS_INVALID"),
    ],
    ids=["record-count", "address-length", "address-type"],
)
def test_child_packet_encoder_emits_only_bounded_error_for_invalid_addresses(addresses, code):
    packet = acquisition._resolver_packet(addresses)
    assert type(packet) is bytes and len(packet) <= 4096
    assert json.loads(packet) == {"error": code}
    assert b"synthetic-private-address-canary" not in packet


@pytest.mark.parametrize("redirect", [False, True], ids=["direct", "private-redirect"])
def test_native_http_uses_validated_numeric_pin_and_original_host(monkeypatch, redirect):
    targets, requests, errors = [], [], []
    wire = (
        b"HTTP/1.1 302 Found\r\nLocation: http://private.fixture.invalid/blocked\r\n"
        b"Content-Length: 0\r\nConnection: close\r\n\r\n"
        if redirect
        else b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\nConnection: close\r\n\r\nfixture!"
    )
    original_connect = httpcore.SyncBackend.connect_tcp
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)

        def serve():
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(3)
                    request = bytearray()
                    while b"\r\n\r\n" not in request:
                        part = connection.recv(1024)
                        if not part:
                            raise RuntimeError("synthetic client closed before request")
                        request.extend(part)
                        if len(request) > 8192:
                            raise RuntimeError("synthetic request exceeded test bound")
                    requests.append(bytes(request))
                    connection.sendall(wire)
            except Exception as error:
                errors.append(type(error).__name__)

        def routed_connect(self, host, port, **kwargs):
            # Only the final socket destination is routed into the fixture. The
            # production backend must pass its validated numeric pin here, never
            # the original DNS label for another resolver lookup.
            targets.append((host, port))
            assert host == "93.184.216.34" and port == 80
            return original_connect(self, "127.0.0.1", listener.getsockname()[1], **kwargs)

        monkeypatch.setattr(acquisition, "_resolve_child", authored_resolver_child)
        monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", routed_connect)
        thread = threading.Thread(target=serve, name="synthetic-dns-pin-peer")
        thread.start()
        try:
            url = "http://pin.fixture.invalid/feed"
            if redirect:
                with pytest.raises(WorkbenchError, match="^DESTINATION_BLOCKED$"):
                    acquisition.fetch_response(url, timeout=5)
            else:
                result = acquisition.fetch_response(url, timeout=5)
                assert result.status == 200 and result.body == b"fixture!"
        finally:
            thread.join(timeout=4)
            assert not thread.is_alive(), "synthetic DNS-pin peer failed to stop"
        assert not errors
        assert targets == [("93.184.216.34", 80)]
        assert len(requests) == 1 and requests[0].startswith(b"GET /feed HTTP/1.1\r\n")
        assert b"\r\nHost: pin.fixture.invalid\r\n" in requests[0]
        assert b"\r\nHost: 93.184.216.34\r\n" not in requests[0]
