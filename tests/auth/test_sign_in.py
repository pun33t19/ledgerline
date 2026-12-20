"""Signing in (Phase 5b, slice 3): login, the bridge's silent renewal, logout, and where tokens may not go.

Every test swaps in an in-memory keychain, so nothing here touches the real one.
"""

import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import anyio
import httpx2
import keyring
import keyring.backend
import keyring.backends.fail
import keyring.errors
import pytest

from ledgerline import cli
from ledgerline.auth.identity import UNKNOWN, Account
from ledgerline.auth.keychain import KeychainError, SavedSignIn, connections, connections_file, saved_account
from ledgerline.auth.oauth import LoginError, bridge_auth, login, logout, wait_for_callback
from ledgerline.ledger.digest import Digester
from ledgerline.ledger.interceptor import LedgerInterceptor
from ledgerline.ledger.schema import SCHEMA_VERSION, Entry
from ledgerline.ledger.store import MemoryStore
from ledgerline.proxy.bridge import BridgeProxy
from ledgerline.proxy.interceptor import Chain, Interceptor
from ledgerline.proxy.stdio import Line
from tests.conftest import Spawn

pytestmark = pytest.mark.anyio

MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.items.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.items[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if self.items.pop((service, username), None) is None:
            raise keyring.errors.PasswordDeleteError("not found")


@pytest.fixture
def keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryKeyring]:
    monkeypatch.setenv("HOME", str(tmp_path))  # connections.json goes here too
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


def scripted_browser(link: str) -> bool:
    """Plays the person's browser: follows the sign-in link back to Ledgerline's loopback listener."""
    response = httpx2.get(link, follow_redirects=True, timeout=10)
    assert "Signed in" in response.text
    return True


async def sign_in(url: str) -> Account:
    return await login(url, open_browser=scripted_browser, say=lambda _text: None)


def tool_call(msg_id: int, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    params = {"name": tool, "arguments": arguments or {}, "_meta": MODERN}
    return {"jsonrpc": "2.0", "id": msg_id, "method": "tools/call", "params": params}


async def through_bridge(url: str, *messages: dict[str, Any], chain: Interceptor | None = None) -> list[Any]:
    """Messages sent through a freshly launched bridge (as a host would launch it), answers parsed."""
    out: list[Any] = []

    async def lines() -> AsyncIterator[Line]:
        for m in messages:
            yield (json.dumps(m) + "\n").encode()

    async def send(data: bytes) -> None:
        out.append(json.loads(data))

    proxy = BridgeProxy(url, chain or Chain([]), auth=await bridge_auth(url))
    await proxy.run(lines(), send)
    return out


def text(answer: Any) -> str:
    return " ".join(c["text"] for c in answer["result"]["content"])


async def saved_access_token(url: str) -> str:
    tokens = await SavedSignIn(url).get_tokens()
    assert tokens is not None
    return tokens.access_token


# --- login, then the bridge ----------------------------------------------------------


async def test_login_saves_a_sign_in_that_the_bridge_uses(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected", "--account", "alice")

    await sign_in(url)
    (answer,) = await through_bridge(url, tool_call(1, "whoami"))

    assert text(answer) == "Signed in as alice."
    assert url in connections()


async def test_tokens_live_in_the_keychain_and_nowhere_else(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected")
    await sign_in(url)
    token = await saved_access_token(url)

    assert any(token in value for value in keychain.items.values())
    listing = connections_file().read_text()
    assert token not in listing
    assert "refresh" not in listing


async def test_an_expired_token_is_renewed_by_a_newly_launched_bridge(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected", "--token-ttl", "2")
    await sign_in(url)
    before = await saved_access_token(url)

    await anyio.sleep(2.5)  # the saved token has expired; a new launch knows only what the keychain says
    (answer,) = await through_bridge(url, tool_call(1, "read_note", {"note_id": 2}))

    assert text(answer).startswith("Reminder:")
    assert await saved_access_token(url) != before  # renewed and saved, with no browser involved


async def test_without_a_sign_in_the_bridge_says_how_to_sign_in(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected")

    (answer,) = await through_bridge(url, tool_call(1, "whoami"))

    assert answer["result"]["isError"] is True
    assert f"Run `ledgerline login {url}`" in text(answer)


async def test_logout_cancels_the_tokens_with_the_server(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    await sign_in(url)
    token = await saved_access_token(url)

    assert await logout(url) is True

    assert keychain.items == {}
    assert connections() == {}
    async with httpx2.AsyncClient() as http:
        refused = await http.post(
            url,
            headers={"authorization": f"Bearer {token}", "accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
    assert refused.status_code == 401
    (answer,) = await through_bridge(url, tool_call(1, "whoami"))
    assert "Not signed in" in text(answer)


async def test_the_token_never_reaches_the_logs_or_the_ledger(
    keychain: MemoryKeyring, http_server: Spawn, caplog: pytest.LogCaptureFixture
) -> None:
    url = http_server("demo-protected")
    store = MemoryStore()
    ledger = LedgerInterceptor(
        Chain([]), store, run_id="r", server=url, digester=Digester(b"k" * 32), user="t"
    )

    with caplog.at_level(logging.DEBUG):
        await sign_in(url)
        await through_bridge(url, tool_call(1, "whoami"), chain=ledger)
    token = await saved_access_token(url)

    entries = await store.entries("r")
    assert len(entries) == 2
    assert token not in json.dumps(entries)
    assert token not in caplog.text


# --- which account (slice 4, ADR-013) ------------------------------------------------------


@pytest.mark.parametrize(
    ("identity", "account", "expected"),
    [
        ("id-token", "alice@example.com", Account("alice@example.com", "id_token")),
        ("userinfo", "bob", Account("bob", "userinfo")),
        ("none", "carol", UNKNOWN),
    ],
)
async def test_login_learns_which_account_and_says_who_told_it(
    keychain: MemoryKeyring, http_server: Spawn, identity: str, account: str, expected: Account
) -> None:
    url = http_server("demo-protected", "--account", account, "--identity", identity)

    assert await sign_in(url) == expected
    assert saved_account(url) == expected
    (answer,) = await through_bridge(url, tool_call(1, "whoami"))
    assert text(answer) == f"Signed in as {account}."  # the sign-in works the same in every mode


async def test_the_connections_list_shows_the_account(keychain: MemoryKeyring, http_server: Spawn) -> None:
    named = http_server("demo-protected", "--account", "alice@example.com")
    unnamed = http_server("demo-protected", "--identity", "none")
    await sign_in(named)
    await sign_in(unnamed)

    out = io.StringIO()
    assert cli.run_connections(out) == 0

    lines = dict(line.split("  ", 1) for line in out.getvalue().splitlines())
    assert lines[named].endswith("as alice@example.com (from the ID token)")
    assert lines[unnamed].endswith("as an account the server didn't name")
    assert set(connections()[named]) == {"signed_in_at", "account", "account_source"}  # nothing secret


async def test_ledger_entries_name_the_upstream_account_never_the_token(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected", "--account", "alice@example.com")
    await sign_in(url)
    store = MemoryStore()
    ledger = LedgerInterceptor(
        Chain([]),
        store,
        run_id="r",
        server=url,
        digester=Digester(b"k" * 32),
        user="t",
        upstream_account=await cli.signed_in_account(url),
    )

    await through_bridge(url, tool_call(1, "whoami"), chain=ledger)

    entries = await store.entries("r")
    assert [e["kind"] for e in entries] == ["request", "outcome"]
    for entry in entries:
        Entry.model_validate(entry)
        assert entry["schema_version"] == SCHEMA_VERSION
        assert entry["actor"]["upstream_account"] == {"account": "alice@example.com", "source": "id_token"}
    assert await saved_access_token(url) not in json.dumps(entries)


# --- the sign-in step's own edges -------------------------------------------------------


async def test_login_gives_up_when_nothing_comes_back(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    with pytest.raises(LoginError, match="no sign-in came back"):
        await login(url, open_browser=lambda _link: True, wait_seconds=0.5, say=lambda _text: None)
    assert connections() == {}


async def test_the_return_listener_ignores_other_paths_and_reports_a_refusal() -> None:
    listener = await anyio.create_tcp_listener(local_host="127.0.0.1", local_port=0)
    port = listener.extra(anyio.abc.SocketAttribute.local_port)  # noqa: S610 - anyio, not Django

    async def browser() -> None:
        async with httpx2.AsyncClient() as http:
            assert (await http.get(f"http://127.0.0.1:{port}/favicon.ico")).status_code == 404
            await http.get(f"http://127.0.0.1:{port}/callback?error=access_denied&state=s")

    async with anyio.create_task_group() as tg:
        tg.start_soon(browser)
        with pytest.raises(LoginError, match="access_denied"):
            await wait_for_callback(listener, 5)
    await listener.aclose()


async def test_with_no_keychain_there_is_no_sign_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    previous = keyring.get_keyring()
    keyring.set_keyring(keyring.backends.fail.Keyring())  # type: ignore[no-untyped-call]
    try:
        with pytest.raises(KeychainError, match="never writes them to a file"):
            await login("http://127.0.0.1:1/mcp", open_browser=lambda _link: True, say=lambda _text: None)
    finally:
        keyring.set_keyring(previous)


def test_the_commands_with_nothing_signed_in(
    keychain: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["connections"]) == 0
    assert "Not signed in to any remote server" in capsys.readouterr().out
    assert cli.main(["logout", "http://127.0.0.1:1/mcp"]) == 0
    assert "nothing to do" in capsys.readouterr().out


async def test_pin_reads_a_protected_server_with_the_saved_sign_in(
    keychain: MemoryKeyring, http_server: Spawn, tmp_path: Path
) -> None:
    url = http_server("demo-protected")
    lock = tmp_path / "ledgerline.lock"

    assert await anyio.to_thread.run_sync(cli.main, ["pin", "--yes", "--lock", str(lock), "--http", url]) == 2
    await sign_in(url)
    assert await anyio.to_thread.run_sync(cli.main, ["pin", "--yes", "--lock", str(lock), "--http", url]) == 0
    assert set(json.loads(lock.read_text())["tools"]) == {"whoami", "read_note"}
