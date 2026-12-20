"""Which account a sign-in belongs to (Phase 5b, ADR-013).

A remote server knows who signed in; the client is only told if the sign-in
server says so. Ledgerline asks, in this order, and records where the answer
came from so the ledger never claims more than it knows:

1. ``id_token``: an OpenID Connect ID token in the token response, when the
   server issues one. It came straight from the token endpoint, so its claims
   are checked (issuer, audience, expiry) but not its signature (OIDC Core
   §3.1.3.7, rule 6).
2. ``userinfo``: the server's userinfo endpoint, asked once right after sign-in.
3. ``none``: neither said, so the account stays unknown.

The access token is never decoded: it is meant for the remote server, not for us.
This module only reads claims; asking the server is in ``oauth.py``.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from typing import Any, Literal, get_args

from mcp.client.auth.utils import issuers_match

Source = Literal["id_token", "userinfo", "none"]
SOURCES: tuple[str, ...] = get_args(Source)

MAX_ACCOUNT_LENGTH = 256
CLOCK_SKEW_SECONDS = 60


@dataclass(frozen=True)
class Account:
    """The account at the remote server (an email, a user name or an opaque id), and who said so."""

    name: str | None
    source: Source

    def record(self) -> dict[str, Any]:
        """As the ledger's ``actor.upstream_account`` and ``connections.json`` keep it."""
        return {"account": self.name, "source": self.source}

    @classmethod
    def from_saved(cls, saved: dict[str, Any]) -> Account:
        """From a ``connections.json`` entry; anything unexpected reads as unknown."""
        name, source = saved.get("account"), saved.get("account_source")
        if isinstance(name, str) and name and source in SOURCES and source != "none":
            return cls(name, source)
        return UNKNOWN


UNKNOWN = Account(None, "none")


def name_from_claims(claims: dict[str, Any]) -> str | None:
    """The most readable name the claims give: an email (unless unverified), a user name, or ``sub``."""
    email = claims.get("email")
    candidates = [email] if claims.get("email_verified") is not False else []
    candidates += [claims.get("preferred_username"), claims.get("sub")]
    for value in candidates:
        if isinstance(value, str) and _printable(value):
            return value
    return None


def from_id_token(id_token: str, *, issuer: str, client_id: str, now: float | None = None) -> str | None:
    """The account named by an ID token meant for us, or None if it isn't one."""
    claims = _claims(id_token)
    if claims is None:
        return None
    iss, aud, exp = claims.get("iss"), claims.get("aud"), claims.get("exp")
    audiences = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []
    if not isinstance(iss, str) or not issuers_match(iss, issuer):
        return None  # issued by someone else
    if client_id not in audiences:
        return None  # issued to another app
    if not isinstance(exp, int | float) or isinstance(exp, bool):
        return None
    if exp < (time.time() if now is None else now) - CLOCK_SKEW_SECONDS:
        return None  # expired
    return name_from_claims(claims)


def _claims(token: str) -> dict[str, Any] | None:
    """The payload of a compact JWT (header.payload.signature), or None."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        claims = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return claims if isinstance(claims, dict) else None


def _printable(value: str) -> bool:
    """Short enough and free of control characters: it ends up in the ledger and in a terminal."""
    return 0 < len(value) <= MAX_ACCOUNT_LENGTH and value.isprintable()
