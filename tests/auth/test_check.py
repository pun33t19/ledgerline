"""Checking a saved sign-in against the server (Phase 5b): is "signed in" still true?"""

import io
import json

import anyio
import httpx2
import pytest

from ledgerline import cli
from ledgerline.auth.check import check_sign_in
from ledgerline.auth.keychain import SavedSignIn
from ledgerline.auth.oauth import _revoke, login
from tests.conftest import Spawn
from tests.memory_keyring import MemoryKeyring

pytestmark = pytest.mark.anyio


def scripted_browser(link: str) -> bool:
    response = httpx2.get(link, follow_redirects=True, timeout=10)
    assert "Signed in" in response.text
    return True


async def sign_in(url: str) -> None:
    await login(url, open_browser=scripted_browser, say=lambda _text: None)


async def access_token(url: str) -> str:
    tokens = await SavedSignIn(url).get_tokens()
    assert tokens is not None
    return tokens.access_token


async def test_a_good_sign_in_is_working_and_names_the_server(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected")
    await sign_in(url)

    result = await check_sign_in(url)

    assert (result.state, result.detail, result.renewed) == ("working", None, False)
    assert result.server == "private-notes 0.1.0"


async def test_an_expired_token_is_renewed_by_the_check(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected", "--token-ttl", "1")
    await sign_in(url)
    before = await access_token(url)

    await anyio.sleep(1.5)
    result = await check_sign_in(url)

    assert (result.state, result.renewed) == ("working", True)
    assert await access_token(url) != before  # the renewed token is saved, like the bridge does


async def test_a_sign_in_the_server_revoked_needs_signing_in_again(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    """The case a saved token alone gets wrong: the server forgot it, the keychain still has it."""
    url = http_server("demo-protected")
    await sign_in(url)
    storage = SavedSignIn(url)
    tokens, client = await storage.get_tokens(), await storage.get_client_info()
    assert tokens is not None
    assert client is not None
    assert tokens.refresh_token
    assert await _revoke(url, [tokens.refresh_token, tokens.access_token], client)  # at the server only

    result = await check_sign_in(url)

    assert result.state == "needs_sign_in"
    assert result.detail == "The server no longer accepts this sign-in. Sign in again."
    assert await storage.exists()  # the check reports; it never deletes your sign-in


async def test_no_saved_sign_in_needs_signing_in(keychain: MemoryKeyring) -> None:
    result = await check_sign_in("http://127.0.0.1:1/mcp")
    assert (result.state, result.detail) == ("needs_sign_in", "There's no saved sign-in for this server.")


async def test_a_server_that_is_gone_is_unreachable(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    await sign_in(url)
    dead = "http://127.0.0.1:1/mcp"
    for kind in ("tokens", "client"):  # the same sign-in, saved for an address nothing listens on
        keychain.items[("ledgerline", f"{dead} {kind}")] = keychain.items[("ledgerline", f"{url} {kind}")]

    result = await check_sign_in(dead)

    assert result.state == "unreachable"
    assert result.detail == "Couldn't reach 127.0.0.1:1. Check the address, and that the server is running."


async def test_the_result_never_carries_a_token(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    await sign_in(url)
    tokens = await SavedSignIn(url).get_tokens()
    assert tokens is not None

    text = json.dumps((await check_sign_in(url)).model_dump())

    assert tokens.access_token not in text
    assert tokens.refresh_token is None or tokens.refresh_token not in text


async def test_the_connections_command_can_check_too(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected", "--account", "alice@example.com")
    await sign_in(url)
    out = io.StringIO()

    assert await anyio.to_thread.run_sync(lambda: cli.run_connections(out, check=True)) == 0

    lines = out.getvalue().splitlines()
    assert lines[0].startswith(url)
    assert lines[1] == "    working: private-notes 0.1.0"
