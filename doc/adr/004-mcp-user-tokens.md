# ADR-004: MCP user tokens

**Status:** in review

Kiki, the assistant in Kik-OS, must call the MCP service from [002 Separate MCP
service](./002-mcp-service.md) on behalf of the signed-in user, so MCP can scope
results to the organization of that user. This architecture design record
documents how Kik-OS authenticates to MCP.

## Requirements

- *Must* authenticate each user individually, with no shared API key.
- *Must* carry the organization to MCP (the `organization` claim).
- *Must* work from the background worker thread of the assistant, with access
  tokens that expire after 5 minutes.
- *Should* need no changes to the MCP service.
- *Should* use the existing Keycloak setup (see [001 IdM
  architecture](./001-idm-architecture.md)).

## Assumptions

- Kik-OS and MCP share the same Keycloak realm.
- MCP validates JWTs locally against the JWKS, and requires `aud =
  prompt-gallery-api`.
- The `prompt:read` client scope adds that audience, and is already an optional
  scope of the web client.
- MCP is first-party and operated by the same team as Kik-OS.

## Decision

Kik-OS forwards the access token of the signed-in user to MCP.

- The web client requests the `prompt:read` scope at login.
- kik-oidc stores the access token, encrypted, next to the refresh token. It
  exposes `access_token(session_key)`, which refreshes the token when needed.
- A Kik-OS `MCPServer` gets an `auth = user` mode. Its client sends the access
  token of the user as a Bearer token.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as Browser
    participant K as Kik-OS
    participant O as kik-oidc
    participant I as Keycloak
    participant W as Kiki worker
    participant MCP
    participant SQL@{ "type" : "database" } AS Database

    B ->> K: Log in
    K ->> I: Authorization request<br>(scope prompt:read)
    I ->> K: Access and refresh token
    K ->> O: Store tokens (encrypted)
    U ->> K: Ask Kiki a question
    K ->> W: Start worker
    W ->> O: access_token(session_key)
    opt Access token expired
        O ->> I: Refresh token
        I ->> O: New access token
    end
    O ->> W: Access token
    W ->>+ MCP: Call tool (Bearer token)
    MCP ->> MCP: Validate token against the JWKS
    MCP ->> SQL: Query prompts of the organization
    SQL ->> MCP: List of prompts
    MCP ->>- W: Result
```

The token already contains the `organization` claim and the audience MCP
requires, so MCP does not need any changes. The refresh logic is in one place,
and the worker thread only asks kik-oidc for a valid token.

## Consequences

- The web session token is also valid at MCP. If it leaks, the impact is wider
  than before.
- Access tokens are now stored at rest, encrypted with the Kik-OS secret box.
- Existing sessions must log in again before Kiki can use MCP, since their
  token does not have the `prompt:read` scope.
- Each further API added this way widens the audience of the web token.
- Tool lists must be cached per organization, not shared between organizations.

## Rejected alternatives

### Keycloak token exchange

Token exchange ([RFC 8693](https://datatracker.ietf.org/doc/html/rfc8693),
standard token exchange v2) gives MCP-only tokens, which limits the impact of a
leaked token. It needs changes to the Keycloak client configuration
(`standard.token.exchange.enabled` and a self-audience mapper), an extra
Keycloak round trip per user every 5 minutes, and code to exchange and cache the
tokens. We should reconsider this when more downstream APIs are added.

### Global API key and an organization parameter

MCP would have to trust Kik-OS about which organization a request is for. It
also does not authenticate individual users, so it fails the per-user
requirement.

### Service account with impersonation

Keycloak's standard token exchange v2 does not support impersonation, and a
service account that can impersonate any user is more privileged than needed.
