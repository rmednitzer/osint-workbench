# ADR-0086: Add an explicit second offline advisory envelope

Status: ACCEPTED for the opt-in offline v2 envelope. Date: 2026-12-29.

## Context and alternatives

VUL-1 needs CVE-less/namespaced identifiers, multiline descriptions and EPSS model
identity. ADR-0031's strict v1 shape and canonical bytes are an existing contract;
ADR-0058 deliberately emits v1 and refuses incompatible KEV descriptions. These
foundation APIs neither qualify an upstream source nor establish target exposure.

| Alternative | Consequence |
| --- | --- |
| No change | Preserves v1, but cannot represent the named VUL-1 inputs |
| Widen/reinterpret v1 in place | Changes validation, identity or serialization under a published version and risks silent model inference |
| Explicit v2 alongside v1 | Provides bounded representation while keeping legacy callers and KEV output unchanged |

Choose the third alternative. `advisory_v2` exports separate models and explicit
v2 parse/serialize entry points. Neither public parser upgrades another version,
and serializers refuse another version's model. The only shared legacy refactor
extracts its existing bounded JSON admission into a private decoder without
changing v1 precedence, error codes, model or canonical encoding.

## Data contracts and authority

V2 primary/alias IDs are exact namespace/value pairs. The record source key is
`(publisher_id, namespace, value)`. A bounded lowercase ASCII namespace identifies
syntax, not a registry or authority. Values retain case and punctuation. Alias
order remains intact; duplicate pairs or a repeated primary ID fail. CVSS and
exploitation subjects must be declared; EPSS remains bound to a declared CVE.

GCVE-BCP-04's recommended profile is `GCVE-[0-9]+-[\x22-\x7e]+`, with a 255-character
total cap. It admits alternate GNA values without requiring a year and does not
claim GNA registration or complete upstream interoperability. General namespaced
values allow 1–255 printable non-space ASCII characters. A CVE uses the existing
uppercase syntax. Invalid values fail without normalization or truncation.

Descriptions retain LF and CRLF literally within 4096 code points; lone CR, other
control/surrogate characters and excessive data are refused. They are data, not
instructions or safe HTML. Snapshot UTF-8 byte coordinates remain external and
unchanged. Shape validation supplies no evidence-integrity or truth claim.

An EPSS observation requires an explicit 1–128-character printable non-space
ASCII model version. It is not inferred from the API URL, score date or current
model. Different model/date/publisher observations remain separate and ordered;
there is no comparator, trend, ranking or selected winner. A v1 observation still
has unknown model identity and is not silently upgraded or dropped.

The same strict frozen construction, nested-instance revalidation, JSON duplicate
key/numeric/Unicode refusal and fixed public error boundary apply. Canonical and
input bytes stay within 262144, nesting within eight, aliases within 64 plus the
primary, each observation group within 64, main evidence within 64 and per-score
evidence within eight. No collection is shortened to fit a limit.

## Primary-source check and verification

Checked 2026-12-29: GCVE initiative, **GCVE-BCP-04: Recommendations and Best
Practices for ID Allocation**, “GCVE Identifier Format”; FIRST, **EPSS Data**,
“Historical data”. The former supplies the alternate GNA-value and regex/length
profile. The latter distinguishes API/model versions and describes score shifts
across model versions as methodology changes. Those checks adopt no live source
or model and supply no publisher authentication.

The v1 advisory and KEV regression suites remain compatibility oracles. V2 tests
exercise identifier/alias/subject boundaries, literal multiline behavior, model
identity retention, canonical bytes, aggregate bounds, tamper refusal and redacted
errors on synthetic input. Installed-artifact checks must exercise the public v2
API; source tests alone are not packaged compatibility evidence. Named receipts
belong to their tested revision/artifact, not this design status.

## Scope and rollback

There is no database, SQL grant, source catalogue, dependency, transport, MCP tool,
credential or deployment change. The KEV CLI remains v1. VUL-2 adapters/storage,
evidence-span verification outside the KEV projection, score/model qualification,
applicability, prioritization and E31/E32 remain open.

A revert removes the opt-in v2 API; it does not convert caller-retained v2 bytes.
Preserve those bytes and a compatible reader before using an older release.
Never discard identifiers, line structure or EPSS model identity to fit v1.
