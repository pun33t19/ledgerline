"""Shared pytest fixtures.

The Postgres fixtures start a throwaway Postgres 16 (testcontainers) for the database
tests. They are skipped when Docker isn't available, unless LEDGERLINE_REQUIRE_DOCKER=1
(CI sets it, so the database tests can never be skipped silently there).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import anyio
import keyring
import pytest

from ledgerline.ledger.migrate import migrate
from tests.memory_keyring import MemoryKeyring

BIN = Path(sys.executable).parent
FIXTURES = Path(__file__).parent.parent / "testdata" / "mcp"


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio (the MCP SDK's default)."""
    return "asyncio"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


Spawn = Callable[..., str]


@pytest.fixture
def spawn(tmp_path: Path) -> Iterator[Spawn]:
    """Start a long-running command that listens on a free port; returns its MCP URL.

    ``spawn("demo-rugpull", "--http", "{addr}")``: ``{addr}`` becomes 127.0.0.1:<port>.
    Every process is stopped when the test ends.
    """
    procs: list[subprocess.Popen[bytes]] = []

    def start(cmd: str, *args: str) -> str:
        port = free_port()
        addr = f"127.0.0.1:{port}"
        argv = [str(BIN / cmd), *(a.replace("{addr}", addr) for a in args)]
        log = (tmp_path / f"{cmd}-{port}.log").open("wb")
        proc = subprocess.Popen(argv, stderr=log)
        procs.append(proc)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    return f"http://{addr}/mcp"
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        pytest.fail(f"{cmd} did not start; see {log.name}")

    yield start
    for proc in procs:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture
def http_server(spawn: Spawn) -> Spawn:
    """Start a demo server over Streamable HTTP: ``http_server("demo-rugpull", "--after", "2")``."""

    def start(cmd: str, *args: str) -> str:
        return spawn(cmd, "--http", "{addr}", *args)

    return start


@pytest.fixture
def keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryKeyring]:
    """An in-memory keychain and a throwaway HOME (connections.json lives there), for sign-in tests."""
    monkeypatch.setenv("HOME", str(tmp_path))
    previous = keyring.get_keyring()
    memory = MemoryKeyring()
    keyring.set_keyring(memory)
    yield memory
    keyring.set_keyring(previous)


APP_PASSWORD = "ledgerline-test-app"
REVIEWER_PASSWORD = "ledgerline-test-reviewer"


def with_user(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit(parts._replace(netloc=f"{user}:{password}@{host}"))


@pytest.fixture(scope="session")
def pg_owner_url() -> Iterator[str]:
    try:
        from testcontainers.community.postgres import PostgresContainer

        container = PostgresContainer("postgres:16-alpine", driver=None)
        container.start()
    except Exception as e:
        if os.environ.get("LEDGERLINE_REQUIRE_DOCKER") == "1":
            raise
        pytest.skip(f"Postgres container unavailable (is Docker running?): {e}")
    try:
        url = container.get_connection_url()
        anyio.run(lambda: migrate(url, app_password=APP_PASSWORD, reviewer_password=REVIEWER_PASSWORD))
        yield url
    finally:
        container.stop()


@pytest.fixture(scope="session")
def pg_app_url(pg_owner_url: str) -> str:
    """The same database as the application role (INSERT/SELECT only)."""
    return with_user(pg_owner_url, "ledgerline_app", APP_PASSWORD)


@pytest.fixture(scope="session")
def pg_reviewer_url(pg_owner_url: str) -> str:
    """The same database as the reviewer role (reads and decides approvals only)."""
    return with_user(pg_owner_url, "ledgerline_reviewer", REVIEWER_PASSWORD)
