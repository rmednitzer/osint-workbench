import importlib.util
from pathlib import Path


def scanner():
    path = Path(__file__).resolve().parents[1] / "scripts/check_publication.py"
    spec = importlib.util.spec_from_file_location("publication", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.inspect_text


def test_private_canary_never_appears_in_findings():
    check = scanner()
    value = "synthetic-sensitive-host"
    findings = check("src/example.py", "a " + value, [value])
    assert findings == ["private-identifier"] and value not in str(findings)


def test_urls_have_location_specific_policy():
    check = scanner()
    assert check("config/source.json", "https://example.invalid/feed") == []
    assert check("config/source.json", "https://unapproved.example/feed") == ["unclassified-url"]
    assert check("src/example.py", "https://github.com/example/repo") == ["unclassified-url"]
    assert check("docs/reference.md", "https://github.com/example/repo") == []
    assert check("uv.lock", "https://pypi.org/simple") == []
    assert check("src/example.py", "https://pypi.org/simple") == ["unclassified-url"]


def test_synthetic_email_and_credential_detection():
    check = scanner()
    assert check("x", "automation@example.invalid") == []
    assert check("x", "person@unapproved.example") == ["email"]
    assert check("x", "sk-proj-" + "A" * 40) == ["credential-pattern"]
    assert check("x", "a@example.invalid" + "+b@unapproved.example") == ["email"]


def test_github_credentials_are_refused_without_echoing_them():
    check = scanner()
    fine_grained = "github_pat_" + "A" * 22 + "_" + "b" * 59
    installation = "ghs_12345_" + "eyJ-a_b.eyJ_c-d.sign_ature"
    for token in (fine_grained, installation, "ghs_" + "B" * 36):
        assert check("x", f"Authorization: Bearer {token}") == ["credential-pattern"]
    for example in (fine_grained[:-1], "ghs_APPID_JWT", installation.rsplit(".", 1)[0]):
        assert check("x", example) == []


def test_private_key_headers_leave_public_keys_and_ordinary_armor_alone():
    check = scanner()
    for label in ("ENCRYPTED PRIVATE KEY", "DSA PRIVATE KEY", "PGP PRIVATE KEY BLOCK"):
        assert check("x", f"-----BEGIN {label}-----") == ["credential-pattern"]
    for label in ("PUBLIC KEY", "PGP PUBLIC KEY BLOCK", "PGP MESSAGE", "CERTIFICATE"):
        assert check("x", f"-----BEGIN {label}-----") == []


def test_case_variants_and_long_unbroken_text_do_not_hide_private_endpoints():
    check = scanner()
    url = "HtTpS:" + "//unapproved.example/feed"
    assert check("docs/example.md", url) == ["unclassified-url"]
    assert check("config/example", "fixture." + "LoCaL") == ["internal-domain"]
    assert check("docs/example.md", "X" * 100000 + " " + url) == ["unclassified-url"]


def test_renovate_schema_allowance_is_exact_and_location_scoped():
    check = scanner()
    schema = "https:" + "//docs.renovatebot.com/renovate-schema.json"
    assert check("renovate.json", schema) == []
    assert check("src/example.py", schema) == ["unclassified-url"]
    assert check("renovate.json", "https:" + "//docs.renovatebot.com/other") == ["unclassified-url"]


def test_private_agent_ignore_patterns_do_not_allow_internal_hosts():
    check = scanner()
    patterns = "CLAUDE." + "local.md\n.claude/settings." + "local.json"
    assert check(".gitignore", patterns) == []
    assert check("config/example.json", patterns) == ["internal-domain"]
    assert check(".gitignore", patterns + "\nsynthetic." + "local") == ["internal-domain"]


def test_local_api_documentation_exception_is_exact_and_keeps_private_checks():
    check = scanner()
    url = "http:" + "//127.0.0.1:11434/v1/chat/completions"
    assert check("docs/local-inference-api.md", url) == []
    assert check("docs/other.md", url) == ["unclassified-url"]
    assert check("src/example.py", url) == ["unclassified-url"]
    assert check("docs/local-inference-api.md", url + "?secret=canary") == ["unclassified-url"]
    assert check("docs/local-inference-api.md", url.replace("11434", "8000")) == [
        "unclassified-url"
    ]
    assert check("docs/local-inference-api.md", url, ["127.0.0.1"]) == ["private-identifier"]


def test_local_api_service_fixture_allowance_is_exact_and_location_scoped():
    check = scanner()
    fixture = "http:" + "//127.0.0.1:{peer.server_port}/v1/chat/completions"
    name = "scripts/test_reference_deployment.py"
    assert check(name, fixture) == []
    assert check("src/example.py", fixture) == ["unclassified-url"]
    assert check(name, fixture.replace("{peer.server_port}", "8080")) == ["unclassified-url"]
    assert check(name, fixture.replace("/v1/chat/completions", "/private")) == ["unclassified-url"]
