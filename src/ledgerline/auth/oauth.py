"""Signing in to a remote MCP server with OAuth (Phase 5b, ADR-010).

The OAuth itself is the MCP SDK's ``OAuthClientProvider`` (discovery,
registration, PKCE, tokens, refresh). Ledgerline supplies where tokens are kept
(the keychain, ``SavedSignIn``), how the browser is opened, and the one-shot
listener on ``127.0.0.1`` that the browser returns to.

- ``login``: the explicit step. Opens the browser, waits (up to 5 minutes) for
  the person to approve, saves the tokens.
- ``bridge_auth``: what the bridge uses. A saved sign-in, renewed silently, and
  never a browser: without one, the bridge tells the person how to sign in.
- ``logout``: cancels the tokens with the server where it allows that, then
  deletes them here.
"""

from __future__ import annotations

import logging
import webbrowser
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import anyio
import anyio.abc
import httpx2
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.auth.exceptions import OAuthFlowError
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
)
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata
from pydantic import AnyUrl

from ledgerline import __version__
from ledgerline.auth.keychain import KeychainError, SavedSignIn, check_keychain

log = logging.getLogger("ledgerline.auth")

LOGIN_TIMEOUT_SECONDS = 300.0
CALLBACK_PATH = "/callback"
CLIENT_NAME = "Ledgerline"
# A registration needs a return address; the bridge never uses it (it never signs in by itself).
UNUSED_REDIRECT = "http://127.0.0.1/callback"

Opener = Callable[[str], bool]


class LoginError(RuntimeError):
    """Sign-in didn't finish: the person declined, or nothing came back in time."""


def not_signed_in(url: str) -> str:
    """What the AI (and through it, the person) is told when there's no usable sign-in."""
    host = urlsplit(url).netloc or url
    return (
        f"Not signed in to {host}. Run `ledgerline login {url}` in a terminal, "
        "or use Sign in on the Ledgerline Lab's Connections page, then try again."
    )


def _metadata(redirect_uri: str) -> OAuthClientMetadata:
    return OAuthClientMetadata(
        redirect_uris=[AnyUrl(redirect_uri)],
        client_name=CLIENT_NAME,
        client_uri=None,
        grant_types=["authorization_code", "refresh_token"],
        software_version=__version__,
    )


class _SavedProvider(OAuthClientProvider):
    """The SDK provider, told when the saved token expires.

    The SDK keeps that moment only in memory, so a newly launched bridge would
    send an expired token, get 401 and ask for a full sign-in instead of simply
    renewing. Loading the saved expiry lets it renew first. (``_initialize`` is
    the SDK's internal start-up hook; the refresh-across-launches test guards it.)
    """

    def __init__(self, url: str, storage: SavedSignIn, redirect_uri: str, **handlers: object) -> None:
        super().__init__(server_url=url, client_metadata=_metadata(redirect_uri), storage=storage, **handlers)  # type: ignore[arg-type]
        self._saved = storage

    async def _initialize(self) -> None:
        await super()._initialize()
        self.context.token_expiry_time = await self._saved.expires_at()


async def bridge_auth(url: str) -> httpx2.Auth | None:
    """The saved sign-in for ``url``, renewed silently; None if there isn't one. Never opens a browser."""
    storage = SavedSignIn(url)
    if not await storage.exists():
        return None
    client = await storage.get_client_info()
    redirect = str(client.redirect_uris[0]) if client and client.redirect_uris else UNUSED_REDIRECT
    return _SavedProvider(url, storage, redirect)


# --- login ---------------------------------------------------------------------------


_PAGE = (
    "<!doctype html><meta charset=utf-8><title>Ledgerline</title>"
    "<body style='font:16px system-ui;margin:3rem'><p>{}</p><p>You can close this tab.</p>"
)


async def _respond(stream: anyio.abc.ByteStream, status: str, text: str) -> None:
    body = _PAGE.format(text).encode()
    head = (
        f"HTTP/1.1 {status}\r\ncontent-type: text/html; charset=utf-8\r\n"
        f"content-length: {len(body)}\r\ncache-control: no-store\r\nconnection: close\r\n\r\n"
    )
    await stream.send(head.encode() + body)


class CallbackServer:
    """The one-shot listener on 127.0.0.1 that the browser returns to after sign-in.

    It serves from before the browser opens until the sign-in ends: ``GET /callback?code=…&state=…``
    is taken once; anything else (a favicon, a second visit) gets 404.
    """

    def __init__(self, listener: anyio.abc.Listener[anyio.abc.SocketStream]) -> None:
        self._listener = listener
        self._outcome: AuthorizationCodeResult | LoginError | None = None
        self._done = anyio.Event()

    async def serve(self) -> None:
        await self._listener.serve(self._handle)

    async def result(self, wait_seconds: float) -> AuthorizationCodeResult:
        try:
            with anyio.fail_after(wait_seconds):
                await self._done.wait()
        except TimeoutError:
            raise LoginError(f"no sign-in came back within {wait_seconds:g} seconds") from None
        if isinstance(self._outcome, LoginError):
            raise self._outcome
        if self._outcome is None:  # _done is only set after an outcome is stored
            raise LoginError("the sign-in reply was lost")
        return self._outcome

    async def _handle(self, stream: anyio.abc.SocketStream) -> None:
        async with stream:
            data = b""
            with anyio.move_on_after(10):
                while b"\r\n\r\n" not in data and len(data) < 16384:
                    try:
                        data += await stream.receive(4096)
                    except (anyio.EndOfStream, anyio.BrokenResourceError):
                        break
            request_line = data.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
            target = (
                urlsplit(request_line[1]) if len(request_line) >= 2 and request_line[0] == "GET" else None
            )
            if target is None or target.path != CALLBACK_PATH or self._done.is_set():
                await _respond(stream, "404 Not Found", "Nothing here.")
                return
            first = {k: v[0] for k, v in parse_qs(target.query).items() if v}
            if "error" in first:
                self._outcome = LoginError(f"sign-in was not completed: {first['error']}")
                await _respond(stream, "200 OK", "Sign-in was not completed.")
            elif "code" in first:
                self._outcome = AuthorizationCodeResult(
                    code=first["code"], state=first.get("state"), iss=first.get("iss")
                )
                await _respond(stream, "200 OK", "Signed in. Ledgerline has saved your sign-in.")
            else:
                await _respond(stream, "400 Bad Request", "That doesn't look like a sign-in reply.")
                return
            self._done.set()


async def wait_for_callback(
    listener: anyio.abc.Listener[anyio.abc.SocketStream], wait_seconds: float
) -> AuthorizationCodeResult:
    """Serve the listener until one sign-in reply arrives (or ``wait_seconds`` pass)."""
    server = CallbackServer(listener)
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(server.serve)
            try:
                result = await server.result(wait_seconds)
            finally:
                tg.cancel_scope.cancel()
    except BaseExceptionGroup as group:
        raise _plain(group) from None
    return result


def _plain(group: BaseExceptionGroup[BaseException]) -> BaseException:
    """The sign-in error inside a task group's exception group, so the person sees one plain message."""
    for leaf in _leaves(group):
        if isinstance(leaf, LoginError | OAuthFlowError | KeychainError):
            return leaf
    return group


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


async def login(
    url: str,
    *,
    open_browser: Opener = webbrowser.open,
    wait_seconds: float = LOGIN_TIMEOUT_SECONDS,
    say: Callable[[str], None] = print,
) -> None:
    """Sign in to ``url`` afresh and save the result in the keychain."""
    check_keychain()
    storage = SavedSignIn(url)
    await storage.forget()  # a fresh sign-in, and a fresh registration for this return address

    listener = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=0)
    port = listener.extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610 - anyio, not Django
    redirect = f"http://127.0.0.1:{port}{CALLBACK_PATH}"

    async def redirect_handler(authorization_url: str) -> None:
        say(f"Opening your browser to sign in. If it doesn't open, visit:\n  {authorization_url}")
        await anyio.to_thread.run_sync(open_browser, authorization_url)

    callback = CallbackServer(listener)

    async def callback_handler() -> AuthorizationCodeResult:
        return await callback.result(wait_seconds)

    provider = _SavedProvider(
        url, storage, redirect, redirect_handler=redirect_handler, callback_handler=callback_handler
    )
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(callback.serve)  # listening before the browser opens
            # Connecting is enough: the server answers 401 and the SDK runs the sign-in.
            async with (
                httpx2.AsyncClient(auth=provider) as http,
                Client(streamable_http_client(url, http_client=http)),
            ):
                pass
            tg.cancel_scope.cancel()
    except BaseExceptionGroup as group:
        raise _plain(group) from None
    finally:
        await listener.aclose()
    if not await storage.exists():
        raise LoginError(f"{url} didn't ask for a sign-in, so there is nothing to save")


# --- logout ----------------------------------------------------------------------------


async def logout(url: str) -> bool:
    """Forget the sign-in for ``url``. Returns True if the server confirmed it cancelled the tokens."""
    storage = SavedSignIn(url)
    tokens, client = await storage.get_tokens(), await storage.get_client_info()
    revoked = False
    if tokens and client:
        try:
            revoked = await _revoke(
                url, [t for t in (tokens.refresh_token, tokens.access_token) if t], client
            )
        except (httpx2.HTTPError, ValueError, KeyError) as e:
            log.warning(
                "couldn't tell %s to cancel the sign-in (%s); deleting it here anyway", url, type(e).__name__
            )
    await storage.forget()
    return revoked


async def _revoke(url: str, tokens: list[str], client: object) -> bool:
    """Find the server's revocation endpoint (RFC 9728 → RFC 8414) and revoke each token (RFC 7009)."""
    async with httpx2.AsyncClient(timeout=15.0) as http:
        auth_server: str | None = None
        for candidate in build_protected_resource_metadata_discovery_urls(None, url):
            response = await http.get(candidate)
            if response.status_code == 200:
                servers = response.json().get("authorization_servers") or []
                auth_server = str(servers[0]) if servers else None
                break
        endpoint: str | None = None
        for candidate in build_oauth_authorization_server_metadata_discovery_urls(auth_server, url):
            response = await http.get(candidate)
            if response.status_code == 200:
                endpoint = response.json().get("revocation_endpoint")
                break
        if not endpoint:
            return False
        form = {"client_id": str(getattr(client, "client_id", "") or "")}
        if secret := getattr(client, "client_secret", None):
            form["client_secret"] = str(secret)
        ok = True
        for token in tokens:
            response = await http.post(endpoint, data={**form, "token": token})
            ok = ok and response.status_code == 200
        return ok
