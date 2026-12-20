"""Saved sign-ins: tokens in the OS keychain, a list of servers (no secrets) beside it (ADR-010).

Each remote server gets two keychain items under the service ``ledgerline``,
keyed by the server's URL: its tokens (with the moment they expire) and the
app registration Ledgerline made with it. Nothing secret is ever written to a
file. A keychain can't be listed portably, so the servers you are signed in to
are also kept in ``~/.ledgerline/connections.json``: URL, time, and which
account it is when the server said (ADR-013).

``SavedSignIn`` is the MCP SDK's ``TokenStorage``, so the SDK's OAuth provider
reads and writes these items directly.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio
import keyring
import keyring.backends.fail
import keyring.errors
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from ledgerline.auth.identity import UNKNOWN, Account

SERVICE = "ledgerline"


class KeychainError(RuntimeError):
    """No usable keychain on this machine, or it refused the operation."""


def connections_file() -> Path:
    """``~/.ledgerline/connections.json`` (resolved when called, so tests can move HOME)."""
    return Path.home() / ".ledgerline" / "connections.json"


def check_keychain() -> None:
    """Fail clearly where there is no keychain: tokens are never kept in a plain file instead."""
    if isinstance(keyring.get_keyring(), keyring.backends.fail.Keyring):
        raise KeychainError(
            "there is no keychain on this machine to keep sign-in tokens in, and Ledgerline never "
            "writes them to a file (on Linux, install and unlock a Secret Service, e.g. GNOME Keyring)"
        )


def _get(name: str) -> Any:
    try:
        text = keyring.get_password(SERVICE, name)
    except keyring.errors.KeyringError as e:
        raise KeychainError(f"the keychain refused to read: {e}") from None
    return json.loads(text) if text else None


def _set(name: str, value: Any) -> None:
    check_keychain()
    try:
        keyring.set_password(SERVICE, name, json.dumps(value))
    except keyring.errors.KeyringError as e:
        raise KeychainError(f"the keychain refused to save: {e}") from None


def _delete(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass  # nothing was saved
    except keyring.errors.KeyringError as e:
        raise KeychainError(f"the keychain refused to delete: {e}") from None


class SavedSignIn:
    """One server's sign-in, as the SDK's ``TokenStorage``."""

    def __init__(self, url: str) -> None:
        self.url = url

    @property
    def _tokens(self) -> str:
        return f"{self.url} tokens"

    @property
    def _client(self) -> str:
        return f"{self.url} client"

    # --- TokenStorage --------------------------------------------------------------

    async def get_tokens(self) -> OAuthToken | None:
        saved = await anyio.to_thread.run_sync(_get, self._tokens)
        return OAuthToken.model_validate(saved["token"]) if saved else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        expires_at = time.time() + tokens.expires_in if tokens.expires_in else None
        value = {"token": tokens.model_dump(mode="json", exclude_none=True), "expires_at": expires_at}
        await anyio.to_thread.run_sync(_set, self._tokens, value)
        await anyio.to_thread.run_sync(_remember, self.url)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        saved = await anyio.to_thread.run_sync(_get, self._client)
        return OAuthClientInformationFull.model_validate(saved) if saved else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await anyio.to_thread.run_sync(
            _set, self._client, client_info.model_dump(mode="json", exclude_none=True)
        )

    # --- Ledgerline's own needs ---------------------------------------------------

    async def expires_at(self) -> float | None:
        """When the saved access token runs out (seconds since the epoch), if the server said."""
        saved = await anyio.to_thread.run_sync(_get, self._tokens)
        value = saved.get("expires_at") if saved else None
        return float(value) if isinstance(value, int | float) else None

    async def exists(self) -> bool:
        return await anyio.to_thread.run_sync(_get, self._tokens) is not None

    async def forget(self) -> None:
        """Delete this server's tokens and registration, and drop it from the list."""
        await anyio.to_thread.run_sync(_delete, self._tokens)
        await anyio.to_thread.run_sync(_delete, self._client)
        await anyio.to_thread.run_sync(_forget, self.url)


# --- the list of signed-in servers (no secrets) -------------------------------------


def connections() -> dict[str, dict[str, Any]]:
    """URL → {"signed_in_at", "account", "account_source"} for every server you are signed in to."""
    try:
        data = json.loads(connections_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    servers = data.get("servers") if isinstance(data, dict) else None
    return servers if isinstance(servers, dict) else {}


def _save_connections(servers: dict[str, dict[str, Any]]) -> None:
    path = connections_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"servers": servers}, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        Path(tmp).chmod(0o600)
        Path(tmp).replace(path)  # never a half-written file
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _remember(url: str) -> None:
    servers = connections()
    if url not in servers:
        servers[url] = {
            "signed_in_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            **_account_fields(UNKNOWN),  # set by remember_account once login knows (ADR-013)
        }
        _save_connections(servers)


def remember_account(url: str, account: Account) -> None:
    """Note which account the sign-in for ``url`` is. Does nothing if not signed in."""
    servers = connections()
    if isinstance(entry := servers.get(url), dict):
        entry.update(_account_fields(account))
        _save_connections(servers)


def saved_account(url: str) -> Account | None:
    """The account noted for ``url``; None if not signed in there."""
    entry = connections().get(url)
    return Account.from_saved(entry) if isinstance(entry, dict) else None


def _account_fields(account: Account) -> dict[str, Any]:
    return {"account": account.name, "account_source": account.source}


def _forget(url: str) -> None:
    servers = connections()
    if servers.pop(url, None) is not None:
        _save_connections(servers)
