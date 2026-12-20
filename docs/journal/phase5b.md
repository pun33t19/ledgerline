# Phase 5b journal — Remote servers: HTTP bridge and sign-in

## Reading checklist

- [ ] MCP authorization spec (2026-07-28) and its security best practices, especially "token passthrough" and why it is forbidden
- [ ] RFC 9728 (OAuth protected resource metadata): how a `401` points a client at the place to sign in
- [ ] RFC 8414 (authorization server metadata) and RFC 7591 (dynamic client registration)
- [ ] RFC 8707 (resource indicators): why a token is bound to one server's address
- [ ] OAuth 2.1 for native apps: PKCE, the loopback redirect (RFC 8252)
- [ ] RFC 7009 (token revocation): what "sign out" can and can't promise
- [ ] OpenID Connect Core §2 (the ID token) and §3.1.3.7 (when its signature may go unchecked)
- [ ] The MCP SDK's `mcp/client/auth/oauth2.py`: `OAuthClientProvider`, token storage, scope selection
- [ ] `keyring` README: backends, and `PYTHON_KEYRING_BACKEND`
- [ ] ADR-010 (remote server sign-in) and ADR-013 (naming the upstream account)

## Try it yourself

```sh
./demos/phase5b.sh       # needs Docker: sign in, check, pin, call through the bridge, the account in the ledger
```

By hand, with the demo server that requires sign-in:

```sh
uv run demo-protected --http :8095 --account alice@example.com   # its own fake sign-in server
ledgerline login http://127.0.0.1:8095/mcp         # opens your browser; the demo approves at once
ledgerline connections --check                     # is the sign-in still accepted? (no browser)
ledgerline pin --http http://127.0.0.1:8095/mcp    # pin a protected server's tools
ledgerline proxy stdio --upstream-http http://127.0.0.1:8095/mcp --lock ledgerline.lock   # what the host launches
ledgerline logout http://127.0.0.1:8095/mcp
```

Or in the browser: `make ui`, open "Connections", paste the address and press "Sign in". The page checks every signed-in server when it opens.

For a server that takes a fixed key instead of OAuth: `--header-file FILE` or `--header-env 'Authorization=MY_VAR'`, never the key itself on the command line.

Tests: `uv run pytest tests/auth tests/proxy/test_bridge.py tests/api/test_connections.py -v` (sign-in end to end, renewal, revocation, which account, Check, the bridge's byte-for-byte relay, no token in logs, argv or the ledger). Tests use an in-memory keychain, and Playwright runs `ledgerline ui` with a throwaway `HOME`, so a test run never touches your real keychain.

## What I learned (findings from building it)

- **A proxy can't pass a sign-in through.** The client's token is bound to the address it signed in for (RFC 8707), so a proxy at another address would have to swap tokens, and the MCP spec forbids passing tokens through. That is why Ledgerline signs in itself and runs as a stdio bridge that the host launches, rather than as `proxy http` in the middle.
- **Signing in has to be its own step.** A bridge started by the host has no screen to show a sign-in page on, and the host would time out while a person clicks through. `ledgerline login` (or the Lab's Connections page) does it once; after that the bridge only renews.
- **The SDK throws away the parts that say who you are.** Its token model drops `id_token`, and its metadata model drops `userinfo_endpoint`. Ledgerline reads the ID token as the token response passes by (an `httpx2` response hook, which also fires for requests made during the auth flow) and fetches the raw metadata itself.
- **Asking for `openid` would have broken sign-in.** The SDK's own authorization server refuses any scope the client didn't register. So Ledgerline asks only for what the server offers, and when no ID token comes back it tries userinfo, then records "unknown" rather than guessing (ADR-013).
- **The access token is never decoded.** It's opaque to clients by design; a claim read from it would sit in the ledger as fact without anyone having checked it.
- **"Signed in" only meant "a token is saved here".** The server may have revoked it, or be down. Check connects once, as the bridge would, and says working, expired, refused or unreachable, renewing the token if it needs to.
- **Revocation needs the client's secret too.** A client that registered with a secret has to send it to `/revoke`, or the server answers `401` and the token stays live there. Sign-out says so when the server couldn't be told.
- **A new ledger field means a new entry format.** `actor.upstream_account` is always present in 0.3 entries (null when there's no sign-in), because the hashed bytes must not depend on an omitted field. Entries written as 0.1 and 0.2, and the golden vectors, still verify unchanged.
- **The Postgres tests skipped again.** Docker was off for most of this phase, so the ledger tests against a real database only ran in CI and in the demo.

## Screenshots

Take your own with `make ui` and `uv run demo-protected --http :8095`: open "Connections", sign in, and stop the demo server to see "Unreachable" after pressing "Check".

## What surprised me

-

## Questions to carry into Phase 6

- Tool-definition approval (still open): how does a decision made in the UI reach a proxy or bridge that is already running?
- Servers that don't let clients register themselves need a client ID you bring yourself. Where does it live, and how does sign-in ask for it?
- The UI can't see which remote servers running bridges use, only the ones you signed in to. Should bridges report themselves?
- The bridge doesn't relay the legacy (2025-11-25) GET stream for server-initiated messages. Which hosted servers still need it?
- Over HTTP, taint is still shared by the whole proxy process. Should it follow `Mcp-Session-Id`?
