"""An in-memory keychain for tests, so nothing touches the real one.

pytest swaps it in with ``keyring.set_keyring``; the Playwright run's
``ledgerline ui`` loads it with ``PYTHON_KEYRING_BACKEND=tests.memory_keyring.MemoryKeyring``.
Tokens kept here vanish when the process ends.
"""

import keyring.backend
import keyring.errors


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
