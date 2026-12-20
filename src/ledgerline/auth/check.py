"""Is a saved sign-in still good? Ask the server (Phase 5b).

A saved sign-in only means a token is kept here: the server may have revoked
it, or the refresh token may have run out. ``check_sign_in`` finds out the only
reliable way, by connecting: an MCP handshake (``initialize`` or
``server/discover``) with the saved sign-in, renewing it silently on the way
like the bridge does, and never opening a browser. No tool is called.

``working`` means the server accepted the sign-in just now. It doesn't promise
that every later tool call will be allowed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.auth.exceptions import OAuthFlowError
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation
from pydantic import BaseModel, Field

from ledgerline import __version__
from ledgerline.auth.keychain import KeychainError, SavedSignIn
from ledgerline.auth.oauth import bridge_auth

CHECK_TIMEOUT_SECONDS = 15.0
CLIENT_INFO = Implementation(name="ledgerline-check", version=__version__)

CheckState = Literal["working", "needs_sign_in", "refused", "unreachable", "failed"]


class CheckResult(BaseModel):
    state: CheckState
    detail: str | None = Field(description="One plain sentence for anything but 'working'.")
    server: str | None = Field(description="The server's own name and version, when it answered.")
    renewed: bool = Field(description="The access token had run out and was renewed during the check.")
    checked_at: str = Field(description="When, RFC 3339 UTC.")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _result(state: CheckState, detail: str | None = None, **rest: object) -> CheckResult:
    return CheckResult.model_validate(
        {"state": state, "detail": detail, "server": None, "renewed": False, "checked_at": _now(), **rest}
    )


async def check_sign_in(url: str, wait_seconds: float = CHECK_TIMEOUT_SECONDS) -> CheckResult:
    """Connect to ``url`` with its saved sign-in and say whether the server accepted it."""
    storage = SavedSignIn(url)
    try:
        before = await storage.get_tokens()
        auth = await bridge_auth(url)
    except KeychainError as e:
        return _result("failed", f"The keychain refused: {e}.")
    if auth is None or before is None:
        return _result("needs_sign_in", "There's no saved sign-in for this server.")

    server: str | None = None
    try:
        with anyio.fail_after(wait_seconds):
            async with (
                httpx2.AsyncClient(auth=auth, timeout=wait_seconds) as http,
                Client(
                    streamable_http_client(url, http_client=http), cache=None, client_info=CLIENT_INFO
                ) as client,
            ):
                info = client.server_info
                server = f"{info.name} {info.version}".strip() if info else None
    except BaseException as e:
        if isinstance(e, anyio.get_cancelled_exc_class()):
            raise
        return _classify(url, e)

    after = await storage.get_tokens()
    renewed = after is not None and after.access_token != before.access_token
    return _result("working", server=server, renewed=renewed)


def _classify(url: str, error: BaseException) -> CheckResult:
    host = urlsplit(url).netloc or url
    leaves = _leaves(error)
    for leaf in leaves:
        if isinstance(leaf, OAuthFlowError):
            return _result("needs_sign_in", "The server no longer accepts this sign-in. Sign in again.")
        if isinstance(leaf, httpx2.HTTPStatusError):
            status = leaf.response.status_code
            if status == 401:
                return _result("needs_sign_in", "The server no longer accepts this sign-in. Sign in again.")
            if status == 403:
                return _result(
                    "refused", "The server refused this account (403): it may lack access or scope."
                )
            if status == 404:
                return _result("failed", f"Nothing answers at this address on {host} (404).")
            return _result("failed", f"{host} answered {status}.")
    for leaf in leaves:
        if isinstance(leaf, TimeoutError | httpx2.TimeoutException):
            return _result("unreachable", f"{host} didn't answer in time.")
        if isinstance(leaf, httpx2.ConnectError):
            return _result(
                "unreachable", f"Couldn't reach {host}. Check the address, and that the server is running."
            )
        if isinstance(leaf, httpx2.HTTPError):
            return _result("unreachable", f"Couldn't talk to {host} ({type(leaf).__name__}).")
    return _result("failed", f"The check failed ({type(leaves[0]).__name__}).")


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]
