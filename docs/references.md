# Design references

These are design inputs, not claims of certification or completed implementation.
Stable S identifiers used in the assurance/profile documents resolve here. S5/S6
are not allocated. Verify exact contracts, licences and applicability when
implementing a profile; a documentation URL is not an execution receipt.

## Reading decision history

An ADR records a decision and its original acceptance boundary; its date, schema
numbers, pending work and test counts are not automatically current operational
instructions. Dated successor notes connect bounded implemented slices to the
original proposed full profiles without promoting the whole programme to
accepted. Follow [STATUS](../STATUS.md), the current runbooks and source-bound
receipts for current behaviour and execution evidence. Later green checks do not
clear historical failures or publication findings, and older receipts are not
relabelled as current ones.

## S1

N. G. Leveson and J. P. Thomas, *STPA Handbook*, March 2018 edition.

## S2

NIST SSDF SP 800-218 v1.1:
[final publication](https://csrc.nist.gov/pubs/sp/800/218/final).
SP 800-218 Rev. 1 (SSDF 1.2) is an
[initial public draft](https://csrc.nist.gov/pubs/sp/800/218/r1/ipd) dated
2025-12-17 and is not adopted. Review its new practices PO.6 and PS.4 when it is
final.

## S3

OWASP ASVS: [project and versioned releases](https://github.com/OWASP/ASVS).
The selected technical checklist is 5.0.0; the initial bounded selection uses the
[versioned English source](https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0_release/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.json).
[Control evidence](security/control-evidence.md) records scope and gaps. Complete
applicability and level assessment remain open; referencing the standard or
passing selected tests is not conformance.

## S4

MCP [security guidance](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices)
and [local server security](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/local-server-security).
The [2026-07-28 tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
defines the input schema contract. Check generated schemas against JSON Schema
2020-12 and test actual calls. Clients can omit format checking, so the server
also verifies publication instants and interval order.
The SDK is locked in uv.lock; [ADR-0039](adr/0039-mcp-v2-dependency-refresh.md)
records the implemented stdio SDK v2 boundary. This security reference also covers
remote authorization, which remains a target profile; citing it does not establish
an implemented OAuth/resource-server flow.

## S7

pgvector [upstream documentation](https://github.com/pgvector/pgvector).
Exact retrieval is the current oracle; filtered ANN acceptance remains open.

## S8

llama.cpp [server documentation at the tested native-source revision](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/tools/server/README.md).
The preparation script also verifies the source archive digest. This is not a
claim of compatibility with arbitrary future server versions. The
[preparation script](../scripts/prepare_native.py) and
[ADR-0039 successor note](adr/0039-mcp-v2-dependency-refresh.md#native-fixture-successor-2026-12-29)
identify the selected fixture source, v1.2.0/b13368 at `7b923e60`.
The [advisory and build review](testing/native-fixture-security-2026-12-29.md)
distinguishes contained upstream fixes, unknown general ranges, two residual
RPC advisories mitigated by disabling RPC, and the unresolved Mirostat case.
Treat this as a synthetic test fixture, not a recommended production build. Earlier
receipts retain their earlier native revisions and must not inherit the current
source identity.

## S9

OWASP [prompt injection guidance](https://genai.owasp.org/llmrisk/llm01-prompt-injection/).
The linked page is the 2025 entry, LLM01:2025. The current list is the
[OWASP Top 10 for LLM Applications 2026](https://github.com/GenAI-Security-Project/GenAI-LLM-Top10/blob/main/2026/README.md),
published 2026-08-04: LLM01:2026 Prompt Injection keeps first place and Excessive
Agency is LLM03:2026. The separate OWASP Top 10 for Agentic Applications 2026
lists ASI01 Agent Goal Hijack, ASI02 Tool Misuse and Exploitation and ASI06
Memory & Context Poisoning. The
[OWASP MCP Top 10](https://github.com/OWASP/www-project-mcp-top-10) is in beta.
The [STPA mapping](assurance/stpa.md#ai-and-mcp-threat-list-mapping-2026-12-24)
uses these identifiers and claims no conformance.
Bounded authority and validated effects remain necessary for local and remote models.

## S10

[RFC 3339 §5.6](https://www.rfc-editor.org/rfc/rfc3339.html#section-5.6)
defines Internet timestamps. The [search profile](mcp-read-contract.md#search-scope-and-results)
restricts precision, clock syntax and representable calendar range. It compares
instants in UTC and makes no inference about the publisher's local time zone.
PostgreSQL 18 [date/time types](https://www.postgresql.org/docs/18/datatype-datetime.html)
and [transaction isolation](https://www.postgresql.org/docs/18/transaction-iso.html)
inform the database comparison and live pagination limits.

## S11

W3C, *Web Annotation Data Model*, Recommendation of 2017-02-23, §4.2.5
(Text Position Selector), and *PROV-DM*, Recommendation of 2013-04-30, §5.2
(derivations). Use zero-based half-open spans over an identified text version
and distinguish original, extracted and derived material. The [reader](mcp-read-contract.md#document-text-and-evidence)
returns application fields. It implements neither a Web Annotation serialization
nor a PROV interchange format.

## S12

OHCHR and the Human Rights Center at UC Berkeley, *Berkeley Protocol on Digital
Open Source Investigations*, chapter II.B, paragraphs 30–31 (accuracy and data
minimization). Use these methodological principles to limit disclosure and
describe evidence gaps. The [briefing](local-intelligence.md#briefing-coverage)
does not establish independence, truth, admissibility or legal authority to
collect or disclose a source.

## S13

European Data Protection Board, *Guidelines 4/2019 on Article 25 Data Protection
by Design and by Default*, version 2.0, §§2.2.2 and 3.5. Assess purpose, amount,
processing, storage and accessibility separately. Choosing references reduces
one response. It leaves access, retention and downstream client policy to the
deployment. Excerpts remain the compatibility default.

ISO/IEC 27037:2012 describes the identification, collection, acquisition and
preservation of digital evidence. Its published scope informs the separation of
acquisition, immutable versions and analyst interpretation. No clause assessment,
forensic custody certification or legal compliance claim follows.

## Considered and not adopted

Recorded on 2026-12-24. None of these is a requirement source for this project.

- NIST SP 800-218A (July 2024) profiles AI model development. The project trains
  no model.
- NIST IR 8605 (overview and methodology) and 8605A (controls for predictive
  systems) are initial public drafts of 2026-12-11. Volumes for generative and
  agentic systems are not yet published.
- CISA and partners, *AI Data Security* (2025-05-22) and *Careful Adoption of
  Agentic AI Services* (revised 2026-12-11) are non-binding operator guidance.
- OWASP [AISVS](https://github.com/OWASP/AISVS) 1.01 has an MCP chapter and is a
  candidate reference for a remote profile.
- Unverified: NSA AI Security Center, *Model Context Protocol (MCP): Security
  Design Considerations for AI-Driven Automation* (2026-05-20). The publisher's
  pages could not be read.

Revisit the NIST overlays when generative or agentic volumes appear, or if model
training enters scope.
