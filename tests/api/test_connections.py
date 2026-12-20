"""The Connections page's API (Phase 5b slice 5, UI-37): sign in from the page, list, sign out, no tokens."""

import json
import time
from typing import Any

import httpx2
import keyring
import keyring.backends.fail
import pytest
from starlette.testclient import TestClient

from tests.api.test_app import AUTH, make_client
from tests.conftest import Spawn
from tests.memory_keyring import MemoryKeyring

ELSEWHERE = "https://mcp.example.com/mcp"  # never contacted: each test stops before that


def servers(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/api/connections", headers=AUTH)
    assert response.status_code == 200
    return list(response.json()["servers"])


def row(client: TestClient, url: str) -> dict[str, Any]:
    (found,) = [s for s in servers(client) if s["url"] == url]
    return found


def wait_for(client: TestClient, url: str, done: Any, seconds: float = 15) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while True:
        current = row(client, url)
        if done(current) or time.monotonic() > deadline:
            return current
        time.sleep(0.1)


def approve(link: str) -> None:
    """Plays the person: opens the link the page showed and approves (the fake server approves at once)."""
    response = httpx2.get(link, follow_redirects=True, timeout=10)
    assert "Signed in" in response.text


def secrets_in(memory: MemoryKeyring) -> list[str]:
    found: list[str] = []
    for value in memory.items.values():
        token = json.loads(value).get("token") or {}
        found += [token[k] for k in ("access_token", "refresh_token") if token.get(k)]
    return found


def test_sign_in_from_the_page_then_sign_out(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected", "--account", "alice@example.com")
    with make_client() as client:
        empty = client.get("/api/connections", headers=AUTH).json()
        assert empty == {"servers": [], "keychain_problem": None}

        started = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH)
        assert started.status_code == 200
        link = started.json()["link"]
        waiting = row(client, url)
        assert waiting["signed_in"] is False
        assert waiting["sign_in"] == {"state": "waiting", "link": link, "error": None}

        approve(link)
        signed_in = wait_for(client, url, lambda s: s["signed_in"])
        assert signed_in["sign_in"] is None
        assert (signed_in["account"], signed_in["account_source"]) == ("alice@example.com", "id_token")
        assert signed_in["host"] == url.split("/")[2]

        listing = client.get("/api/connections", headers=AUTH).text
        tokens = secrets_in(keychain)
        assert tokens
        assert not any(token in listing for token in tokens)

        out = client.post("/api/connections/sign-out", json={"url": url}, headers=AUTH)
        assert out.json() == {"revoked": True}
        assert servers(client) == []
        assert keychain.items == {}


def test_a_sign_in_can_be_cancelled(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    with make_client() as client:
        client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).raise_for_status()
        assert row(client, url)["sign_in"]["state"] == "waiting"

        assert client.post("/api/connections/cancel", json={"url": url}, headers=AUTH).status_code == 204
        assert servers(client) == []


def test_starting_twice_gives_the_same_link(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    with make_client() as client:
        first = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).json()["link"]
        again = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).json()["link"]
        assert first == again
        client.post("/api/connections/cancel", json={"url": url}, headers=AUTH)


def test_a_server_that_cant_be_reached_is_reported_plainly(keychain: MemoryKeyring) -> None:
    url = "http://127.0.0.1:1/mcp"
    with make_client() as client:
        refused = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH)
        assert refused.status_code == 502
        assert refused.json()["detail"].startswith("Couldn't reach 127.0.0.1:1")
        assert row(client, url)["sign_in"]["state"] == "failed"

        client.post("/api/connections/cancel", json={"url": url}, headers=AUTH)  # dismiss
        assert servers(client) == []


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("mcp.example.com", "Enter the server's full address"),
        ("http://mcp.example.com/mcp", "Use https, or http only for a server on this machine"),
        ("ftp://mcp.example.com/mcp", "Use https"),
        ("https://me:secret@mcp.example.com/mcp", "Leave the user name and password out"),
        ("https://mcp.example.com/mcp#x", "Leave the #fragment out"),
    ],
)
def test_addresses_ledgerline_wont_sign_in_to(keychain: MemoryKeyring, url: str, why: str) -> None:
    with make_client() as client:
        refused = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH)
        assert refused.status_code == 400
        assert refused.json()["detail"].startswith(why)


def test_an_address_longer_than_2_kb_is_refused(keychain: MemoryKeyring) -> None:
    with make_client() as client:
        url = "https://mcp.example.com/" + "a" * 2048
        assert client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).status_code == 422


def test_without_a_keychain_the_page_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    previous = keyring.get_keyring()
    keyring.set_keyring(keyring.backends.fail.Keyring())  # type: ignore[no-untyped-call]
    try:
        with make_client() as client:
            listing = client.get("/api/connections", headers=AUTH).json()
            assert listing["keychain_problem"].startswith("There is no keychain on this machine")
            refused = client.post("/api/connections/sign-in", json={"url": ELSEWHERE}, headers=AUTH)
            assert refused.status_code == 503
    finally:
        keyring.set_keyring(previous)


def test_the_connections_api_needs_the_lab_token() -> None:
    with make_client() as client:
        assert client.get("/api/connections").status_code == 401
        assert client.post("/api/connections/sign-in", json={"url": ELSEWHERE}).status_code == 401


# --- Check: does the server still accept the sign-in? ---------------------------------------


def check(client: TestClient, url: str) -> dict[str, Any]:
    response = client.post("/api/connections/check", json={"url": url}, headers=AUTH)
    assert response.status_code == 200
    return dict(response.json())


def test_check_tells_a_working_sign_in_from_a_revoked_one(
    keychain: MemoryKeyring, http_server: Spawn
) -> None:
    url = http_server("demo-protected")
    with make_client() as client:
        approve(client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).json()["link"])
        wait_for(client, url, lambda s: s["signed_in"])
        assert row(client, url)["last_check"] is None  # never checked yet

        working = check(client, url)
        assert (working["state"], working["server"]) == ("working", "private-notes 0.1.0")
        assert row(client, url)["last_check"] == working  # remembered for the list

        # The server forgets the sign-in; the keychain still has it: only a check can tell.
        refresh = json.loads(keychain.items[("ledgerline", f"{url} tokens")])["token"]["refresh_token"]
        app = json.loads(keychain.items[("ledgerline", f"{url} client")])
        form = {"client_id": app["client_id"], "client_secret": app.get("client_secret", "")}
        form["token"] = refresh
        httpx2.post(url.replace("/mcp", "/revoke"), data=form).raise_for_status()
        assert row(client, url)["signed_in"] is True

        expired = check(client, url)
        assert expired["state"] == "needs_sign_in"
        assert row(client, url)["last_check"]["state"] == "needs_sign_in"

        client.post("/api/connections/sign-out", json={"url": url}, headers=AUTH)
        assert servers(client) == []


def test_a_new_sign_in_forgets_the_old_check(keychain: MemoryKeyring, http_server: Spawn) -> None:
    url = http_server("demo-protected")
    with make_client() as client:
        approve(client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).json()["link"])
        wait_for(client, url, lambda s: s["signed_in"])
        check(client, url)

        link = client.post("/api/connections/sign-in", json={"url": url}, headers=AUTH).json()["link"]
        checking = client.post("/api/connections/check", json={"url": url}, headers=AUTH)
        assert checking.status_code == 409  # not while a sign-in is going on
        approve(link)
        again = wait_for(client, url, lambda s: s["signed_in"] and s["sign_in"] is None)
        assert again["last_check"] is None
