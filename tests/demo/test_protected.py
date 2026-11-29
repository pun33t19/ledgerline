"""demo-protected and its fake sign-in server (Phase 5b): the server side of OAuth, end to end."""

import subprocess
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import AccessToken, AuthorizationParams
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from mcp.types import TextContent
from pydantic import AnyUrl

from ledgerline.demo.fake_oauth import FakeAuthorizationServer
from ledgerline.demo.servers.protected import build_server
from tests.conftest import BIN, Spawn

pytestmark = pytest.mark.anyio

REDIRECT = "http://127.0.0.1:1/callback"  # never listened on: the scripted browser reads the redirect itself


class MemoryTokens:
    """TokenStorage kept in memory (slice 3 puts it in the OS keychain)."""

    def __init__(self) -> None:
        self.tokens: OAuthToken | None = None
        self.client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


class ScriptedBrowser:
    """Plays the person's browser: opens the sign-in page, which the fake server approves at once."""

    def __init__(self) -> None:
        self.opened = 0
        self.result: AuthorizationCodeResult | None = None

    async def open(self, url: str) -> None:
        self.opened += 1
        async with httpx2.AsyncClient() as http:
            response = await http.get(url)
        query = parse_qs(urlparse(response.headers["location"]).query)
        self.result = AuthorizationCodeResult(code=query["code"][0], state=query.get("state", [None])[0])

    async def callback(self) -> AuthorizationCodeResult:
        assert self.result is not None
        return self.result


def sign_in_provider(url: str, storage: MemoryTokens, browser: ScriptedBrowser) -> OAuthClientProvider:
    return OAuthClientProvider(
        server_url=url,
        client_metadata=OAuthClientMetadata(
            redirect_uris=[AnyUrl(REDIRECT)],
            client_name="ledgerline-test",
            grant_types=["authorization_code", "refresh_token"],
        ),
        storage=storage,
        redirect_handler=browser.open,
        callback_handler=browser.callback,
    )


async def call(url: str, auth: httpx2.Auth, tool: str, args: dict[str, Any] | None = None) -> str:
    transport = streamable_http_client(url, http_client=httpx2.AsyncClient(auth=auth))
    async with Client(transport) as client:
        result = await client.call_tool(tool, args or {})
    return " ".join(c.text for c in result.content if isinstance(c, TextContent))


# --- the whole flow, against the real process ----------------------------------------


async def test_without_a_token_the_server_says_where_to_sign_in(http_server: Spawn) -> None:
    url = http_server("demo-protected")
    base = url.removesuffix("/mcp")
    async with httpx2.AsyncClient() as http:
        refused = await http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        resource = (await http.get(f"{base}/.well-known/oauth-protected-resource/mcp")).json()
        server = (await http.get(f"{base}/.well-known/oauth-authorization-server")).json()

    assert refused.status_code == 401
    assert (
        f'resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"'
        in refused.headers["www-authenticate"]
    )
    assert resource["resource"] == url
    assert resource["authorization_servers"] == [base]
    assert server["registration_endpoint"] == f"{base}/register"


async def test_signing_in_with_the_sdks_client_unlocks_the_tools(http_server: Spawn) -> None:
    url = http_server("demo-protected", "--account", "alice")
    storage, browser = MemoryTokens(), ScriptedBrowser()

    answer = await call(url, sign_in_provider(url, storage, browser), "whoami")

    assert answer == "Signed in as alice."
    assert browser.opened == 1
    assert storage.tokens is not None
    assert storage.tokens.refresh_token


async def test_an_expired_token_is_refreshed_without_signing_in_again(http_server: Spawn) -> None:
    import anyio

    url = http_server("demo-protected", "--token-ttl", "1")
    storage, browser = MemoryTokens(), ScriptedBrowser()
    auth = sign_in_provider(url, storage, browser)
    await call(url, auth, "whoami")
    first = storage.tokens

    await anyio.sleep(2.1)
    answer = await call(url, auth, "read_note", {"note_id": 1})

    assert answer.startswith("Planning:")
    assert browser.opened == 1  # refreshed, not a second sign-in
    assert storage.tokens is not None
    assert first is not None
    assert storage.tokens.access_token != first.access_token


async def test_after_signing_out_the_old_token_is_refused(http_server: Spawn) -> None:
    url = http_server("demo-protected")
    storage, browser = MemoryTokens(), ScriptedBrowser()
    await call(url, sign_in_provider(url, storage, browser), "whoami")
    assert storage.tokens is not None
    assert storage.client is not None
    token = storage.tokens.access_token

    async with httpx2.AsyncClient() as http:
        revoked = await http.post(
            url.removesuffix("/mcp") + "/revoke",
            data={
                "token": token,
                "client_id": storage.client.client_id or "",
                "client_secret": storage.client.client_secret or "",
            },
        )
        after = await http.post(
            url,
            headers={"authorization": f"Bearer {token}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )

    assert revoked.status_code == 200
    assert after.status_code == 401


def test_it_refuses_to_listen_beyond_loopback() -> None:
    done = subprocess.run(
        [str(BIN / "demo-protected"), "--http", "0.0.0.0:8099"], capture_output=True, text=True
    )
    assert done.returncode == 2
    assert "only listens on loopback" in done.stderr


# --- in process: tokens bound to one server -------------------------------------------


async def test_a_token_issued_for_another_server_is_refused() -> None:
    base = "http://127.0.0.1:8095"
    auth = FakeAuthorizationServer()
    auth.access_tokens["elsewhere"] = AccessToken(
        token="elsewhere",  # noqa: S106 - a made-up token for this test
        client_id="c",
        scopes=[],
        resource="http://127.0.0.1:9999/mcp",
        subject="alice",
    )
    app = build_server(base, auth).streamable_http_app()
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=base) as http:
        response = await http.post(
            "/mcp",
            headers={"authorization": "Bearer elsewhere"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
    assert response.status_code == 401


# --- the fake sign-in server's own rules ------------------------------------------------


def client_info() -> OAuthClientInformationFull:
    return OAuthClientInformationFull(client_id="c-1", redirect_uris=[AnyUrl(REDIRECT)])


def params() -> AuthorizationParams:
    return AuthorizationParams(
        state="s",
        scopes=None,
        code_challenge="x" * 43,
        redirect_uri=AnyUrl(REDIRECT),
        redirect_uri_provided_explicitly=True,
        resource="http://127.0.0.1:8095/mcp",
    )


async def test_a_code_works_once_and_carries_the_account_and_resource() -> None:
    auth, client = FakeAuthorizationServer(account="bob"), client_info()
    redirect = await auth.authorize(client, params())
    code = parse_qs(urlparse(redirect).query)["code"][0]

    loaded = await auth.load_authorization_code(client, code)
    assert loaded is not None
    tokens = await auth.exchange_authorization_code(client, loaded)

    assert await auth.load_authorization_code(client, code) is None
    access = await auth.load_access_token(tokens.access_token)
    assert access is not None
    assert access.subject == "bob"
    assert access.resource == "http://127.0.0.1:8095/mcp"


async def test_refresh_tokens_rotate_and_revoking_ends_the_grant() -> None:
    auth, client = FakeAuthorizationServer(), client_info()
    code = parse_qs(urlparse(await auth.authorize(client, params())).query)["code"][0]
    loaded = await auth.load_authorization_code(client, code)
    assert loaded is not None
    first = await auth.exchange_authorization_code(client, loaded)
    assert first.refresh_token is not None

    old = await auth.load_refresh_token(client, first.refresh_token)
    assert old is not None
    second = await auth.exchange_refresh_token(client, old, [])
    assert await auth.load_refresh_token(client, first.refresh_token) is None  # used once

    current = await auth.load_access_token(second.access_token)
    assert current is not None
    await auth.revoke_token(current)
    assert await auth.load_access_token(second.access_token) is None
    assert second.refresh_token is not None
    assert await auth.load_refresh_token(client, second.refresh_token) is None
