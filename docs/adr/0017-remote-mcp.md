# ADR-0017: Support authenticated remote MCP as an explicit profile

Status: PROPOSED. Owner: maintainer. Date: 2026-10-17.

## Context
Stdio serves local clients, while remotely connected assistants require a standalone remote transport rather than the private internal gateway.

## Alternatives and no change
Stdio only; unauthenticated HTTP/proxy; or optional authenticated Streamable HTTP with maintained security components. No change retains the private prototype and remains preferable to an unsafe or unsupported extraction.

## Decision and tie-breaker
Implement stdio plus TLS-protected Streamable HTTP with maintained OAuth/resource-server integration, validated issuer/audience/scopes, principal-to-workspace authorization and bounded sessions/requests. Never pass client tokens through to upstream providers. Favor explicit contracts and failure behaviour with the fewest independently managed authorities.

## Consequences and blast radius
Adds identity/deployment/client tests; single-operator initial scope does not excuse cross-principal/session checks. No public listener is activated by this plan. Changes apply only to the extracted project and disposable validation environments.

## Reversibility
Disable the remote profile and revoke its credentials/sessions while preserving local reads; retain identical application read semantics across transports.

## Verification
R56-R58; E49-E51. No implementation evidence yet.

## Successor context (2026-12-24)

MCP specification 2026-07-28 is current and has no protocol-level sessions. A
remote profile targeting it authorizes every request and binds any
server-issued cross-call handle to the principal and workspace. It does not treat
possession of a handle as authentication. The session wording above (bounded
sessions, cross-session checks, session revocation) applies only if an earlier
revision that has HTTP sessions, such as 2025-11-25, is deliberately served over
HTTP. Whether to serve or refuse such clients is an open choice to record before
implementation.

The resource-server scope also includes Protected Resource Metadata (RFC 9728),
audience-bound tokens (RFC 8707), no token passthrough, origin and
`Mcp-Method`/`Mcp-Name` header validation, rate limits, revocation and disable.
This record stays proposed. The shipped server is stdio only and has no remote
transport; its stdio support for 2025-11-25 clients does not decide the HTTP
choice.
