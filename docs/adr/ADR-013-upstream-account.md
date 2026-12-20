# ADR-013: Naming the upstream account

- **Status:** accepted
- **Date:** 2026-12-12
- **Phase:** 5b

## Context

Through the bridge (ADR-010), a call to a remote MCP server runs as whichever account the person signed in with. The ledger already says who the agent acted for (`actor.user`) and which client made the call (`actor.agent`), but not which account at the remote server it used. Two calls to the same server from different accounts read the same.

The remote server knows the account: it is the token's subject. The client is not told. OAuth gives the client an access token, which is meant for the server and is opaque to the client. The MCP SDK that runs the sign-in for Ledgerline also drops the two places that could say: the `id_token` in the token response and the `userinfo_endpoint` in the sign-in server's metadata.

The ledger can't be edited, so anything written there stays.

## Decision

1. **`ledgerline login` asks, in order, and records who answered:**
   - **`id_token`.** If the token response carries an OpenID Connect ID token, Ledgerline reads it as the reply passes by, through an `httpx2` response hook, since the SDK discards it. It must name the sign-in server as `iss` and Ledgerline's registration as `aud`, and must not have expired; otherwise it is ignored. Its signature is not checked: the token came straight from the token endpoint, which OIDC Core §3.1.3.7 (rule 6) allows.
   - **`userinfo`.** Otherwise, if the sign-in server's own metadata (matching issuer) lists a `userinfo_endpoint`, Ledgerline calls it once with the access token. This happens only over https, or plain http to this machine.
   - **`none`.** Otherwise the account stays unknown, and sign-in still succeeds.

   The name is the `email` (unless marked unverified), else `preferred_username`, else `sub`. It must be printable and at most 256 characters.
2. **Ledgerline never asks for more than the server offers.** It doesn't add the `openid` scope on its own: an authorization server refuses a scope the client didn't register, so adding one would break sign-in. An ID token comes when the scope the server asks for includes `openid`, or when it names no scope and lists `openid` among its supported ones; the SDK's scope selection then requests it.
3. **The access token is never decoded.** It is the remote server's business, and a guess from it would sit in the ledger as fact.
4. **Where the answer goes:**
   - `~/.ledgerline/connections.json` gains `account` and `account_source`. They aren't secrets, and the file stays mode 0600.
   - `ledgerline connections` prints them.
   - Ledger entries gain `actor.upstream_account: {account, source}`. It is set on bridge runs with a saved sign-in and is `null` otherwise; `{account: null, source: "none"}` means signed in, but the server didn't say as whom.
5. **The account is stored as plain text in the ledger**, as `actor.user` already is.
6. **The entry format becomes 0.3.** `upstream_account` is always present in 0.3 entries, so the hashed bytes never depend on an omitted field. Entries written as 0.1 and 0.2 still read and verify, and the golden vectors are unchanged.

## Consequences

- The ledger can say "this call ran as alice@example.com at that server, per its ID token", and when it can't, it says so instead of guessing.
- An email address in an append-only chain can't be erased later. Anyone deploying Ledgerline where that matters has to treat the ledger as holding personal data. The access token never enters the ledger.
- The account is read once, at sign-in. A bridge started later names the account its saved sign-in belongs to; signing in again as someone else takes effect for bridges started after that.
- Reading the ID token depends on an `httpx2` event hook (public API) and on the SDK sending the token request through the same client, which the account tests guard.

## Alternatives considered

- **An HMAC digest of the account,** like arguments (ADR-008). It proves "this was alice" to someone who already knows the name, but nobody can read it. Rejected: the purpose is evidence a person can read, and `actor.user` already sets that precedent.
- **Decode the access token** when it looks like a JWT. Rejected: it is opaque to clients by design, many servers issue random strings, and an unverified claim from it would read as fact.
- **Add `openid` to every sign-in.** Rejected: SDK-style authorization servers refuse unregistered scopes, so this breaks sign-in on servers that don't do OpenID Connect.
- **Ask the person which account they used.** Rejected: self-reported, unchecked, and easy to get wrong.
