"""Synthetic v2 contracts, with unchanged v1/KEV behavior kept as a separate oracle."""

import copy
import json

import pytest
from pydantic import ValidationError

from osint_workbench import advisory as v1
from osint_workbench.advisory_v2 import (
    AdvisoryIdentifier,
    AdvisoryRecordV2,
    parse_advisory_record_v2,
    serialize_advisory_record_v2,
)
from tests.test_advisory import base_payload, full_payload


def identifier(namespace="vendor.example", value="ADV/2099:one"):
    return {"namespace": namespace, "value": value}


def payload(*, full=False):
    result = full_payload() if full else base_payload()
    result["schema_version"] = 2
    result["record_id"] = identifier()
    result["aliases"] = [identifier("cve", value) for value in result.pop("cve_ids")]
    for group in ("cvss", "exploitation"):
        for observation in result.get(group, []):
            observation["subject"] = identifier("cve", observation.pop("cve_id"))
    for observation in result.get("epss", []):
        observation["model_version"] = "synthetic-model-a"
    return result


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode()


def parse(value):
    return parse_advisory_record_v2(encoded(value))


def refused(value, code=v1.RECORD_INVALID):
    with pytest.raises(v1.AdvisoryFormatError) as caught:
        parse(value)
    assert caught.value.args == (code,)
    assert caught.value.__cause__ is caught.value.__context__ is None
    return caught.value


def test_cve_less_identity_and_namespaces_survive_canonical_round_trip():
    value = payload()
    value["aliases"] = [identifier("other.example")]
    value["description"] = "Straße\nSecond line\r\n第三行"
    record = parse(value)
    assert record.source_key == ("synthetic-cna", "vendor.example", "ADV/2099:one")
    assert record.record_id.value == record.aliases[0].value
    wire = serialize_advisory_record_v2(record)
    assert parse_advisory_record_v2(wire) == record
    assert serialize_advisory_record_v2(parse_advisory_record_v2(wire)) == wire
    assert json.loads(wire)["description"] == value["description"]
    assert b"\n" not in wire and b"\r" not in wire  # Escaped within one canonical JSON line.
    assert record.cvss == record.epss == record.exploitation == ()


def test_gcve_alternate_gna_value_and_exact_total_length_are_kept():
    prefix = "GCVE-65535-"
    for value in ("GCVE-65535-SYN/[two]{1}\\part", prefix + "X" * (255 - len(prefix))):
        record = payload()
        record["record_id"] = identifier("gcve", value)
        record["aliases"] = []
        assert parse(record).record_id.value == value


@pytest.mark.parametrize(
    "key",
    [
        identifier("gcve", "GCVE-1-" + "X" * 249),  # 256 total characters.
        identifier("gcve", "gcve-1-value"),
        identifier("gcve", "GCVE-word-value"),
        identifier("gcve", "GCVE-1-with space"),
        identifier("gcve", "GCVE-1-!"),  # Outside BCP-04's recommended regex profile.
        identifier("cve", "cve-2099-0001"),
        identifier("cve", "CVE-2099-0001 "),
        identifier("Vendor", "one"),
        identifier("vendor", "private\ncanary"),
        identifier("vendor", "Ünicode"),
    ],
)
def test_invalid_identifiers_are_refused_instead_of_rewritten(key):
    value = payload()
    value["record_id"] = key
    error = refused(value)
    assert "canary" not in str(error)


@pytest.mark.parametrize("aliases", [[identifier()], [identifier("cve", "CVE-2099-0001")] * 2])
def test_primary_and_alias_duplicates_are_refused(aliases):
    value = payload()
    value["aliases"] = aliases
    refused(value)


def test_observations_bind_to_declared_namespaced_subjects():
    value = payload(full=True)
    value["cvss"][0]["subject"] = identifier()
    value["exploitation"][0]["subject"] = identifier()
    record = parse(value)
    assert record.cvss[0].subject == record.record_id
    assert record.exploitation[0].subject == record.record_id
    assert record.epss[0].cve_id == "CVE-2099-0001"
    for group in ("cvss", "exploitation"):
        changed = copy.deepcopy(value)
        changed[group][0]["subject"] = identifier("other.example")
        refused(changed)
    value["aliases"] = []
    refused(value)  # EPSS cannot attach CVE scores to a CVE-less record implicitly.


def test_epss_models_are_explicit_and_never_merged_or_ordered_by_score():
    value = payload(full=True)
    second = {**value["epss"][0], "model_version": "synthetic-model-b", "score": 0.9}
    value["epss"].append(second)
    record = parse(value)
    assert [(x.model_version, x.score) for x in record.epss] == [
        ("synthetic-model-a", 0.25),
        ("synthetic-model-b", 0.9),
    ]
    assert parse_advisory_record_v2(serialize_advisory_record_v2(record)).epss == record.epss
    for model in (None, "", "bad\nmodel", "x" * 129):
        changed = payload(full=True)
        changed["epss"][0]["model_version"] = model
        refused(changed)
    changed = payload(full=True)
    del changed["epss"][0]["model_version"]
    refused(changed)


def test_alias_count_bound_and_unknown_fields_are_explicit_refusals():
    value = payload()
    value["aliases"] = [identifier(value=f"alias-{i}") for i in range(64)]
    assert len(parse(value).aliases) == 64
    value["aliases"].append(identifier(value="alias-64"))
    refused(value)
    value = payload()
    value["private-canary"] = "private-canary"
    assert "canary" not in str(refused(value))


@pytest.mark.parametrize("version", [True, 2.0, "2", 3])
def test_v2_requires_its_exact_integer_version(version):
    value = payload()
    value["schema_version"] = version
    refused(value, v1.SCHEMA_VERSION_UNSUPPORTED)


@pytest.mark.parametrize(
    "description", ["one\rtwo", "one\ttwo", "one\x00two", "one\x85two", "x" * 4097]
)
def test_unsupported_descriptions_are_not_flattened_or_truncated(description):
    value = payload()
    value["description"] = description
    refused(value)


def test_description_codepoint_limit_preserves_exact_line_endings():
    value = payload()
    value["description"] = "\r\n" + "ä" * 4094
    record = parse(value)
    assert len(record.description) == 4096
    assert json.loads(serialize_advisory_record_v2(record))["description"] == value["description"]


@pytest.mark.parametrize(
    "wire,code",
    [
        ("not-bytes", v1.PAYLOAD_NOT_BYTES),
        (b"\xff", v1.PAYLOAD_INVALID_UTF8),
        (b" " * (v1.MAX_INPUT_BYTES + 1), v1.PAYLOAD_TOO_LARGE),
        (b'{"schema_version":2,"schema_version":2}', v1.PAYLOAD_DUPLICATE_KEY),
        (b'{"schema_version":2,"secret":NaN}', v1.PAYLOAD_NONFINITE_NUMBER),
        (b'{"schema_version":2,"secret":1e-999}', v1.PAYLOAD_NUMBER_PRECISION),
        (b"[" * 9 + b"0" + b"]" * 9, v1.PAYLOAD_TOO_DEEP),
        (b'{"schema_version":2,"secret":"\\ud800"}', v1.PAYLOAD_INVALID_UNICODE),
    ],
)
def test_v2_uses_the_same_bounded_redacted_wire_admission(wire, code):
    with pytest.raises(v1.AdvisoryFormatError) as caught:
        parse_advisory_record_v2(wire)
    assert caught.value.args == (code,)
    assert caught.value.__cause__ is caught.value.__context__ is None


def test_versions_have_no_implicit_upgrade_or_downcast():
    legacy = v1.parse_advisory_record(encoded(full_payload()))
    assert not hasattr(legacy.epss[0], "model_version")
    refused(base_payload(), v1.SCHEMA_VERSION_UNSUPPORTED)
    current = parse(payload(full=True))
    with pytest.raises(v1.AdvisoryFormatError, match=v1.SCHEMA_VERSION_UNSUPPORTED):
        v1.parse_advisory_record(serialize_advisory_record_v2(current))
    with pytest.raises(v1.AdvisoryFormatError, match=v1.RECORD_NOT_SERIALIZABLE):
        serialize_advisory_record_v2(legacy)
    with pytest.raises(v1.AdvisoryFormatError, match=v1.RECORD_NOT_SERIALIZABLE):
        v1.serialize_advisory_record(current)


def test_immutable_nested_values_and_unknown_fields_cannot_disappear():
    record = parse(payload(full=True))
    with pytest.raises(ValidationError):
        record.record_id.value = "changed"
    record.record_id.__dict__["unknown-canary"] = "private-canary"
    with pytest.raises(v1.AdvisoryFormatError) as caught:
        serialize_advisory_record_v2(record)
    assert caught.value.args == (v1.RECORD_NOT_SERIALIZABLE,)
    assert "canary" not in str(caught.value)
    bad = AdvisoryIdentifier.model_construct(namespace="cve", value="not-a-cve")
    values = {**parse(payload()).__dict__, "record_id": bad}
    with pytest.raises(ValidationError):
        AdvisoryRecordV2(**values)


def test_v2_constructor_and_serializer_enforce_the_canonical_byte_ceiling(monkeypatch):
    record = parse(payload(full=True))
    size = len(serialize_advisory_record_v2(record))
    monkeypatch.setattr(v1, "MAX_INPUT_BYTES", size)
    assert serialize_advisory_record_v2(record)
    monkeypatch.setattr(v1, "MAX_INPUT_BYTES", size - 1)
    with pytest.raises(ValidationError):
        AdvisoryRecordV2(**record.__dict__)
    with pytest.raises(v1.AdvisoryFormatError, match=v1.RECORD_NOT_SERIALIZABLE):
        serialize_advisory_record_v2(record)
