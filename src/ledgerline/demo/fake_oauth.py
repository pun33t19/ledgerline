"""A fake OAuth authorization server for the demos and tests (Phase 5b). Never for real use.

It plugs into the MCP SDK's own authorization endpoints (metadata, dynamic
client registration, ``/authorize``, ``/token``, ``/revoke``), so a client goes
through the real OAuth 2.1 flow: discovery, registration, PKCE, a code, tokens,
refresh, revocation. Only the person is faked: every authorization request is
approved at once, as ``account``, as if they had signed in and clicked Allow.

Tokens are random strings kept in memory and bound to the resource the client
asked for (RFC 8707), so a token issued for one server is refused by another.

How the client may learn the account (``identity``, ADR-013): ``id-token``
offers the ``openid`` scope and adds an unsigned ID token to the token response
when it is asked for; ``userinfo`` serves an OpenID userinfo endpoint (routes in
``demo/servers/protected.py``); ``none`` tells the client nothing.
"""

from __future__ import annotations

import base64
import json
import secrets
import time
from typing import Literal

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    IdentityAssertionParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

CODE_TTL_SECONDS = 300

Identity = Literal["id-token", "userinfo", "none"]
IDENTITIES: tuple[Identity, ...] = ("id-token", "userinfo", "none")


class TokenWithIdentity(OAuthToken):
    """A token response that also carries an OpenID Connect ID token."""

    id_token: str | None = None


def unsigned_jwt(claims: dict[str, object]) -> str:
    """header.payload. with ``alg: none``: the demo has no keys; Ledgerline doesn't check signatures here."""

    def part(value: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."


class FakeAuthorizationServer:
    """An in-memory ``OAuthAuthorizationServerProvider`` that approves every request as one account."""

    def __init__(
        self, *, account: str = "demo-user", token_ttl: int = 3600, identity: Identity = "id-token"
    ) -> None:
        self.account = account
        self.token_ttl = token_ttl
        self.identity = identity
        self.issuer: str | None = None  # set by the server that hosts this (its own base URL)
        self.clients: dict[str, OAuthClientInformationFull] = {}
        self.codes: dict[str, AuthorizationCode] = {}
        self.access_tokens: dict[str, AccessToken] = {}
        self.refresh_tokens: dict[str, RefreshToken] = {}

    # --- clients ---------------------------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if client_info.client_id is None:
            raise ValueError("the registration handler assigns a client_id first")
        self.clients[client_info.client_id] = client_info

    # --- the authorization code ---------------------------------------------------

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Where a real server shows a sign-in page, this one approves at once."""
        code = secrets.token_urlsafe(24)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=time.time() + CODE_TTL_SECONDS,
            client_id=str(client.client_id),
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=self.account,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self.codes.get(authorization_code)
        if code is None or code.client_id != client.client_id or code.expires_at < time.time():
            return None
        return code

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        self.codes.pop(authorization_code.code, None)  # a code works once
        return self._issue(
            str(client.client_id),
            authorization_code.scopes,
            authorization_code.resource,
            authorization_code.subject,
        )

    # --- refresh ------------------------------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        token = self.refresh_tokens.get(refresh_token)
        return token if token is not None and token.client_id == client.client_id else None

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        self.refresh_tokens.pop(refresh_token.token, None)  # rotated: each refresh token works once
        return self._issue(
            str(client.client_id),
            scopes or refresh_token.scopes,
            refresh_token.resource,
            refresh_token.subject,
        )

    # --- using and revoking tokens ------------------------------------------------------

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = self.access_tokens.get(token)
        if access is None or (access.expires_at is not None and access.expires_at < time.time()):
            return None
        return access

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Signing out: revoking either token ends the whole grant (both tokens)."""

        def same_grant(issued: AccessToken | RefreshToken) -> bool:
            return issued.client_id == token.client_id and issued.subject == token.subject

        for value in [v for v, issued in self.access_tokens.items() if same_grant(issued)]:
            del self.access_tokens[value]
        for value in [v for v, issued in self.refresh_tokens.items() if same_grant(issued)]:
            del self.refresh_tokens[value]

    async def exchange_identity_assertion(
        self, client: OAuthClientInformationFull, params: IdentityAssertionParams
    ) -> OAuthToken:
        raise NotImplementedError("the demo server doesn't accept enterprise identity assertions")

    def claims(self, subject: str | None) -> dict[str, object]:
        """What the ID token and userinfo say about an account."""
        claims: dict[str, object] = {"sub": subject, "preferred_username": subject}
        if subject and "@" in subject:
            claims |= {"email": subject, "email_verified": True}
        return claims

    def _issue(
        self, client_id: str, scopes: list[str], resource: str | None, subject: str | None
    ) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.access_tokens[access] = AccessToken(
            token=access,
            client_id=client_id,
            scopes=scopes,
            expires_at=int(time.time()) + self.token_ttl,
            resource=resource,
            subject=subject,
        )
        self.refresh_tokens[refresh] = RefreshToken(
            token=refresh, client_id=client_id, scopes=scopes, resource=resource, subject=subject
        )
        id_token = None
        if self.identity == "id-token" and "openid" in scopes and self.issuer:
            now = int(time.time())
            id_token = unsigned_jwt(
                {"iss": self.issuer, "aud": client_id, "iat": now, "exp": now + self.token_ttl}
                | self.claims(subject)
            )
        return TokenWithIdentity(
            access_token=access,
            expires_in=self.token_ttl,
            scope=" ".join(scopes) or None,
            refresh_token=refresh,
            id_token=id_token,
        )
