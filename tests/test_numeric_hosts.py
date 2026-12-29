"""Lexical numeric-host policy; acceptance alone is not a destination bypass."""

from urllib.parse import urlunsplit

import httpcore
import pytest

from osint_workbench import fetch
from osint_workbench.api_acquisition import ApiSource
from osint_workbench.errors import WorkbenchError
from osint_workbench.fetch import validate_url
from osint_workbench.oauth import OAuthClient
from tests.test_http_response_fields import install, ok, redirect


@pytest.mark.parametrize(
    "host",
    [
        "1572395042",  # One decimal integer.
        "93.12048418",  # Short decimal components.
        "93.184.55330",
        "0x5db8d822",  # Hexadecimal and mixed-base components.
        "0X5D.184.0xD8.34",
        "0135.0270.0330.0042",  # Octal and other noncanonical leading zeros.
        "093.184.216.34",
        "0x",  # Reserve zero-digit hex labels across numeric-parser variants.
        "0X",
        "0x.1",
        "93.184.216.34.",  # No numeric absolute-DNS-name exception.
        "1.2.3.4.5",  # All-number-shaped DNS names are deliberately reserved.
        "999.999.999.999",
    ],
)
def test_ambiguous_numeric_host_policy_refuses_syntax(host):
    with pytest.raises(WorkbenchError, match="^INVALID_SOURCE_URL$"):
        validate_url("https://" + host + "/synthetic")


@pytest.mark.parametrize(
    "authority,host",
    [
        ("93.184.216.34", "93.184.216.34"),
        ("[2001:4860:4860::8888]", "2001:4860:4860::8888"),
        ("[2001:4860:0:0:0:0:0:8888]", "2001:4860:0:0:0:0:0:8888"),
        ("123.fixture.invalid", "123.fixture.invalid"),
        ("0x.fixture.invalid.", "0x.fixture.invalid."),
        ("0xfeed.fixture.invalid", "0xfeed.fixture.invalid"),
        ("named.123", "named.123"),
        ("xn--bcher-kva.fixture.invalid.", "xn--bcher-kva.fixture.invalid."),
    ],
)
def test_unambiguous_literals_and_named_dns_keep_existing_authority(authority, host):
    assert validate_url("https://" + authority + "/synthetic") == (host, 443)


def _forbidden(*args, **kwargs):
    raise AssertionError("numeric policy must refuse before resolver or transport dispatch")


@pytest.mark.parametrize("host", ["1572395042", "93.184.216.34."])
def test_fetch_refuses_before_resolver_or_http_dispatch(monkeypatch, host):
    monkeypatch.setattr(fetch, "resolve", _forbidden)
    monkeypatch.setattr(httpcore.ConnectionPool, "stream", _forbidden)
    with pytest.raises(WorkbenchError, match="^INVALID_SOURCE_URL$"):
        fetch.fetch_response("https://" + host + "/synthetic")


def test_redirect_refuses_numeric_target_before_another_request(monkeypatch):
    target = urlunsplit(("https", "0x5db8d822", "/synthetic", "", ""))
    wires = install(monkeypatch, redirect(target.encode()), ok())
    monkeypatch.setattr(fetch, "resolve", _forbidden)
    with pytest.raises(WorkbenchError, match="^INVALID_SOURCE_URL$"):
        fetch.fetch_response("https://feed.fixture.invalid/synthetic")
    assert wires[0].request.startswith(b"GET /synthetic HTTP/1.1\r\n")
    assert wires[1].request == b""


@pytest.mark.parametrize("declaration", ["api", "oauth"])
def test_shared_api_and_oauth_declarations_refuse_without_dispatch(monkeypatch, declaration):
    monkeypatch.setattr(fetch, "resolve", _forbidden)
    monkeypatch.setattr(httpcore.ConnectionPool, "stream", _forbidden)
    endpoint = urlunsplit(("https", "0x5db8d822", "/synthetic", "", ""))
    with pytest.raises(WorkbenchError, match="^INVALID_SOURCE_URL$"):
        if declaration == "api":
            ApiSource(
                source_id="fixture",
                endpoint=endpoint,
                rights="all-existing-uses-permitted",
                request_billing="unmetered",
            )
        else:
            OAuthClient(
                token_endpoint=endpoint,
                client_id="synthetic",
                scopes=["records:read"],
            )
