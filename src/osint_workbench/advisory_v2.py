"""Opt-in v2 advisory observations; v1 and the KEV projection remain unchanged.

No acquisition, registry lookup, score comparison or evidence access is performed.
Namespaced identifiers and model versions are attributed data, not authority.
Use the explicit parser for fixed error codes; direct validation is not a log API.
"""

import re
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from . import advisory as v1

__all__ = [
    "AdvisoryIdentifier",
    "AdvisoryRecordV2",
    "CvssObservationV2",
    "EpssObservationV2",
    "ExploitationObservationV2",
    "parse_advisory_record_v2",
    "serialize_advisory_record_v2",
]

SCHEMA_VERSION = 2
MAX_IDENTIFIER_CHARS = 255
MAX_MODEL_VERSION_CHARS = 128
_CVE = TypeAdapter(v1.CveId)
_GCVE = re.compile(r"GCVE-[0-9]+-[\x22-\x7e]+")

Namespace = Annotated[
    str,
    Field(min_length=1, max_length=64),
    AfterValidator(v1._pattern(r"[a-z][a-z0-9._-]{0,63}", "invalid identifier namespace")),
]
IdentifierValue = Annotated[
    str,
    Field(min_length=1, max_length=MAX_IDENTIFIER_CHARS),
    AfterValidator(v1._pattern(r"[\x21-\x7e]+", "invalid identifier value")),
]
ModelVersion = Annotated[
    str,
    Field(min_length=1, max_length=MAX_MODEL_VERSION_CHARS),
    AfterValidator(v1._pattern(r"[\x21-\x7e]+", "invalid model version")),
]


def _multiline(value: str) -> str:
    # Preserve LF/CRLF literally; never infer or rewrite source line structure.
    for offset, char in enumerate(value):
        if char == "\n":
            continue
        if char == "\r" and value[offset : offset + 2] == "\r\n":
            continue
        if unicodedata.category(char) in {"Cc", "Cs"}:
            raise ValueError("unsupported description control or surrogate")
    return value


Description = Annotated[
    str,
    Field(min_length=1, max_length=v1.MAX_DESCRIPTION_CHARS),
    AfterValidator(_multiline),
]


class AdvisoryIdentifier(v1._Frozen):
    """An exact namespace/value pair, without registry or publisher authentication."""

    namespace: Namespace
    value: IdentifierValue

    @model_validator(mode="after")
    def syntax(self):
        if self.namespace == "cve":
            _CVE.validate_python(self.value, strict=True)
        elif self.namespace == "gcve" and _GCVE.fullmatch(self.value) is None:
            raise ValueError("invalid GCVE identifier")
        return self

    @property
    def key(self) -> tuple[str, str]:
        return self.namespace, self.value


class CvssObservationV2(v1._Frozen):
    """Declared CVSS data for one named subject, never calculated or reconciled."""

    publisher_id: v1.PublisherLabel
    subject: AdvisoryIdentifier
    version: Literal["2.0", "3.0", "3.1", "4.0"]
    vector: v1.CvssVector
    base_score: v1.CvssScore
    evidence: v1.ObservationEvidence


class EpssObservationV2(v1.EpssObservation):
    """EPSS remains CVE-subject data; model identity is mandatory, never inferred."""

    model_version: ModelVersion


class ExploitationObservationV2(v1._Frozen):
    """Attributed exploitation statement for one declared subject, not exposure."""

    publisher_id: v1.PublisherLabel
    subject: AdvisoryIdentifier
    status: Literal["reported", "unknown"]
    observation_date: v1.CalendarDate | None = None
    evidence: v1.ObservationEvidence


def _encode(record: "AdvisoryRecordV2") -> bytes:
    return v1._canonical_json(v1._wire(record))


class AdvisoryRecordV2(v1._Frozen):
    """Separate v2 identity is the exact (publisher, namespace, value) triple."""

    schema_version: Annotated[Literal[2], BeforeValidator(v1._exact_int)]
    publisher_id: v1.PublisherLabel
    record_id: AdvisoryIdentifier
    aliases: Annotated[
        tuple[AdvisoryIdentifier, ...],
        Field(max_length=v1.MAX_COLLECTION_ITEMS),
        AfterValidator(v1._unique),
    ] = ()
    revision: v1.Revision
    status: v1.AdvisoryStatus
    description: Description | None = None
    observed_at: v1.UtcDatetime
    published_at: v1.UtcDatetime | None = None
    modified_at: v1.UtcDatetime | None = None
    evidence: Annotated[
        tuple[v1.EvidenceReference, ...],
        Field(min_length=1, max_length=v1.MAX_COLLECTION_ITEMS),
        AfterValidator(v1._unique),
    ]
    cvss: Annotated[
        tuple[CvssObservationV2, ...],
        Field(max_length=v1.MAX_COLLECTION_ITEMS),
        AfterValidator(v1._unique),
    ] = ()
    epss: Annotated[
        tuple[EpssObservationV2, ...],
        Field(max_length=v1.MAX_COLLECTION_ITEMS),
        AfterValidator(v1._unique),
    ] = ()
    exploitation: Annotated[
        tuple[ExploitationObservationV2, ...],
        Field(max_length=v1.MAX_COLLECTION_ITEMS),
        AfterValidator(v1._unique),
    ] = ()

    @model_validator(mode="after")
    def check_record(self):
        identifiers = {self.record_id.key, *(alias.key for alias in self.aliases)}
        if len(identifiers) != len(self.aliases) + 1:
            raise ValueError("primary identifier repeated as an alias")
        if any(
            observation.subject.key not in identifiers
            for group in (self.cvss, self.exploitation)
            for observation in group
        ) or any(("cve", observation.cve_id) not in identifiers for observation in self.epss):
            raise ValueError("observation subject absent from record")
        if (
            self.published_at is not None
            and self.modified_at is not None
            and self.modified_at < self.published_at
        ):
            raise ValueError("modified_at precedes published_at")
        if len(_encode(self)) > v1.MAX_INPUT_BYTES:
            raise ValueError("canonical encoding exceeds the parser size limit")
        return self

    @property
    def source_key(self) -> tuple[str, str, str]:
        return self.publisher_id, *self.record_id.key


def parse_advisory_record_v2(payload: bytes) -> AdvisoryRecordV2:
    """Explicit v2 bounded parser; v1 payloads are not upgraded or reinterpreted."""
    value = v1._decode_payload(payload)
    version = value.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise v1.AdvisoryFormatError(v1.SCHEMA_VERSION_UNSUPPORTED)
    code = None
    record = None
    try:
        record = AdvisoryRecordV2.model_validate_json(payload, strict=True)
    except (ValidationError, ValueError, TypeError, OverflowError, RecursionError):
        code = v1.RECORD_INVALID
    if code is not None or type(record) is not AdvisoryRecordV2:
        raise v1.AdvisoryFormatError(v1.RECORD_INVALID)
    return record


def serialize_advisory_record_v2(record: AdvisoryRecordV2) -> bytes:
    """Canonical UTF-8 v2 bytes; unknown/tampered fields fail, never disappear."""
    if type(record) is not AdvisoryRecordV2:
        raise v1.AdvisoryFormatError(v1.RECORD_NOT_SERIALIZABLE)
    data = b""
    stable = False
    try:
        record = AdvisoryRecordV2.model_validate(record)
        data = _encode(record)
        stable = _encode(parse_advisory_record_v2(data)) == data
    except (ValueError, TypeError, OverflowError, AttributeError, RecursionError):
        stable = False
    if not stable:
        raise v1.AdvisoryFormatError(v1.RECORD_NOT_SERIALIZABLE)
    return data
