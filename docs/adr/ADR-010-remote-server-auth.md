# ADR-010: Signing in to remote MCP servers

- **Status:** accepted
- **Date:** 2026-11-14
- **Phase:** 5b

## Context

Most hosted MCP servers (Linear, GitLab, GitHub, Notion and others) require OAuth 2.1 sign-in. The client connects, gets `401` with a link to the server's protected resource metadata (RFC 9728), signs in through the browser with PKCE, and asks for a token bound to that server's URL (`resource`, RFC 8707).

Today's `ledgerline proxy http` can't sit in that flow:

- The client connects to Ledgerline's address (`http://127.0.0.1:9000/mcp`) but the metadata names the real server. The official MCP SDK client checks that the two match and refuses to sign in (`OAuthFlowError` in `mcp/client/auth/oauth2.py`, `_validate_resource_match`). That check exists to stop a server from obtaining tokens meant for another service, so a proxy at one address claiming to be another looks exactly like the attack.
- MCP's security guidance forbids **token passthrough**: a server must not accept a token issued for someone else and forward it downstream.
- `ledgerline pin --http` connects without credentials, so a server that requires sign-in can't be pinned.
- The HTTP proxy has to be started and kept running by the user; the host doesn't launch it.

Other products, checked 2026-11-14 from their docs: Pipelock bridges stdio to HTTP and adds an operator-supplied static header (`--header "Authorization: Bearer …"`), and in reverse-proxy mode passes the client's `Authorization` through. Pomerium acts as a gateway that is the OAuth server for clients and the OAuth client to each upstream, holding every user's upstream tokens.

## Decision

**Individual users: a stdio bridge in which Ledgerline is the OAuth client.** `ledgerline proxy stdio` gains an HTTP upstream mode. The host launches Ledgerline over stdio, as with any local server; Ledgerline talks Streamable HTTP to the remote server and signs in to it itself.

- The host never does OAuth and never sees a mismatched URL; the token is requested by Ledgerline for the server's own URL, so the resource check passes and nothing is passed through.
- OAuth uses the MCP SDK's `OAuthClientProvider` (PKCE, client registration, refresh). Ledgerline supplies its storage, redirect and callback hooks; no hand-written OAuth.
- Tokens are kept in the OS keychain, never in a plain file.
- Servers that use a static key get it from a header file or an environment variable, never from a command-line argument (arguments are visible to every process through `ps`).
- The browser login returns to a temporary listener on `127.0.0.1`, closed once sign-in completes.
- `ledgerline pin` reuses the same sign-in, so protected servers can be pinned.
- The ledger records which upstream account a call used, never the token.

**Teams: an existing gateway in front, Ledgerline behind it.** Sign-in, token custody and refresh for many users belong to a gateway (Pomerium, agentgateway and similar). Ledgerline plugs in behind it through the Phase 12 adapter and keeps doing policy, approvals and evidence. This reaffirms ADR-001: Ledgerline is an evidence layer, not a gateway.

The existing `proxy http` listener keeps forwarding the client's headers as it does today, for servers that need no sign-in or that take a client-supplied key.

## Consequences

- Hosted, OAuth-only MCP servers become usable for individual users, and the host launches Ledgerline, so nothing has to be kept running.
- Ledgerline now holds upstream tokens on the user's machine. Their storage is part of its security: keychain only, never logged, never written to the ledger.
- Users sign in once per remote server, through Ledgerline instead of through their host.
- Teams need a gateway alongside Ledgerline; Ledgerline doesn't verify people's identity on its own until Phase 8's login, and for remote-server credentials it relies on the gateway.
- One bridge process per remote server, as with stdio servers.

## Alternatives considered

- **Pass the client's token through the HTTP proxy.** Fights the resource-match check that protects clients, and is the token-passthrough pattern MCP forbids.
- **Static keys only (Pipelock's simple path).** Easy, but excludes servers that accept only OAuth sign-in. Kept as one mode of the bridge, not the whole answer.
- **Ledgerline as the team gateway (Pomerium's role).** One product to install and verified identity in every entry, but it makes Ledgerline a team-wide credential vault, adds an OAuth server for agents, and competes with mature gateways. Rejected; ADR-001 stands.
