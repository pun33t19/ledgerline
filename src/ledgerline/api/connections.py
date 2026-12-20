"""The Connections page's backend (Phase 5b, UI-37): remote servers you're signed in to.

Signing in from the page runs the same ``login`` as ``ledgerline login``, inside
the ``ledgerline ui`` process, whose one-shot return listener sits on 127.0.0.1.
The server never opens a browser: the sign-in link goes back to the page, which
shows it as a link the person clicks, in the browser they are already using.

Tokens never leave this process: nothing here has a field that could carry one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

import anyio
import anyio.abc
import anyio.from_thread
import httpx2
from mcp.client.auth.exceptions import OAuthFlowError
from pydantic import BaseModel, Field

from ledgerline.auth.check import CheckResult, check_sign_in
from ledgerline.auth.identity import Account
from ledgerline.auth.keychain import KeychainError, SavedSignIn, check_keychain, connections
from ledgerline.auth.oauth import LoginError, login, logout, safe_endpoint

log = logging.getLogger("ledgerline.api.connections")

MAX_URL_LENGTH = 2048
LINK_WAIT_SECONDS = 20.0  # discovery and registration, before the sign-in page exists


# --- API models ------------------------------------------------------------------


class SignInState(BaseModel):
    state: Literal["waiting", "failed"]
    link: str | None = Field(description="Where to approve the sign-in, while waiting.")
    error: str | None = Field(description="Why it didn't finish, once failed.")


class ConnectionInfo(BaseModel):
    url: str
    host: str
    signed_in: bool
    signed_in_at: str | None
    account: str | None
    account_source: Literal["id_token", "userinfo", "none"]
    sign_in: SignInState | None = Field(description="A sign-in started from the page, if one is going on.")
    last_check: CheckResult | None = Field(
        description="The server's last answer on whether it still accepts the sign-in (kept in memory)."
    )


class Connections(BaseModel):
    servers: list[ConnectionInfo]
    keychain_problem: str | None = Field(description="Why sign-in can't work on this machine, if it can't.")


class ServerUrl(BaseModel):
    url: str = Field(max_length=MAX_URL_LENGTH)


class SignInStarted(BaseModel):
    link: str


class SignedOut(BaseModel):
    revoked: bool = Field(description="The server confirmed it cancelled the tokens.")


class SignInFailed(Exception):
    """A sign-in from the page couldn't start or didn't finish; the message says why, plainly."""


# --- URL rules ---------------------------------------------------------------------


def check_server_url(url: str) -> str:
    """The URL, if Ledgerline may sign in to it: https, or http to this machine; no password in it."""
    url = url.strip()
    parts = urlsplit(url)
    if not parts.hostname:
        raise ValueError("Enter the server's full address, like https://mcp.example.com/mcp.")
    if parts.username or parts.password:
        raise ValueError("Leave the user name and password out of the address.")
    if parts.fragment:
        raise ValueError("Leave the #fragment out of the address.")
    if not safe_endpoint(url):
        raise ValueError("Use https, or http only for a server on this machine (127.0.0.1 or localhost).")
    return url


# --- sign-ins started from the page --------------------------------------------------


@dataclass
class _SignIn:
    link: str | None = None
    error: str | None = None
    done: bool = False
    settled: anyio.Event = field(default_factory=anyio.Event)  # a link to show, or the end
    scope: anyio.CancelScope = field(default_factory=anyio.CancelScope)

    def state(self) -> SignInState:
        if self.error is not None:
            return SignInState(state="failed", link=None, error=self.error)
        return SignInState(state="waiting", link=self.link, error=None)


class SignIns:
    """At most one sign-in per server at a time, each running in the app's task group."""

    def __init__(self) -> None:
        self.tg: anyio.abc.TaskGroup | None = None
        self.jobs: dict[str, _SignIn] = {}
        self.checks: dict[str, CheckResult] = {}  # last answer per server, this process only
        self._checking: dict[str, anyio.Lock] = {}

    async def check(self, url: str) -> CheckResult:
        """Ask the server whether it still accepts the saved sign-in; one check per server at a time."""
        current = self.jobs.get(url)
        if current is not None and current.error is None and not current.done:
            raise SignInFailed("A sign-in to this server is in progress; check it once that's done.")
        lock = self._checking.setdefault(url, anyio.Lock())
        if lock.locked():  # a check is already running: share its answer
            async with lock:
                if url in self.checks:
                    return self.checks[url]
        async with lock:
            self.checks[url] = await check_sign_in(url)
            return self.checks[url]

    def forget_check(self, url: str) -> None:
        self.checks.pop(url, None)

    async def start(self, url: str) -> str:
        """Start signing in to ``url`` and return the link the person opens to approve it."""
        if self.tg is None:
            raise RuntimeError("SignIns used outside the app lifespan")
        current = self.jobs.get(url)
        if current is not None and current.error is None and not current.done:
            if current.link:
                return current.link  # already waiting: the same link again
            raise SignInFailed("A sign-in to this server is already starting.")
        job = self.jobs[url] = _SignIn()
        self.tg.start_soon(self._run, url, job)
        with anyio.move_on_after(LINK_WAIT_SECONDS):
            await job.settled.wait()
        if job.error is not None:
            raise SignInFailed(job.error)
        if job.link is None:
            job.scope.cancel()
            raise SignInFailed("The server didn't offer a sign-in page in time.")
        return job.link

    def cancel(self, url: str) -> None:
        """Stop a sign-in that is waiting, or forget one that failed."""
        job = self.jobs.pop(url, None)
        if job is not None:
            job.scope.cancel()

    async def _run(self, url: str, job: _SignIn) -> None:
        def show_link(link: str) -> bool:  # login calls this from a worker thread
            job.link = link
            anyio.from_thread.run_sync(job.settled.set)
            return True

        with job.scope:
            try:
                await login(url, open_browser=show_link, say=lambda _text: None)
            except Exception as e:  # report every failure on the page instead of dying silently
                job.error = _reason(url, e)
                if job.error.startswith("Sign-in failed"):
                    log.exception("sign-in to %s failed", url)
        job.done = True
        job.settled.set()
        if job.error is None and self.jobs.get(url) is job:
            del self.jobs[url]  # signed in (or cancelled): the list now says so
            self.forget_check(url)  # an earlier answer was about the old sign-in


def _reason(url: str, error: BaseException) -> str:
    """One plain sentence for the page, from whatever ``login`` raised."""
    leaves = _leaves(error)
    for leaf in leaves:
        if isinstance(leaf, LoginError | KeychainError | OAuthFlowError):
            text = str(leaf)
            return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")
    host = urlsplit(url).netloc
    for leaf in leaves:
        if isinstance(leaf, httpx2.ConnectError):
            return f"Couldn't reach {host}. Check the address, and that the server is running."
        if isinstance(leaf, httpx2.TimeoutException):
            return f"{host} didn't answer in time."
        if isinstance(leaf, httpx2.HTTPError):
            return f"Couldn't talk to {host} ({type(leaf).__name__})."
    return f"Sign-in failed ({type(leaves[0]).__name__})."


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


# --- what the page lists ---------------------------------------------------------------


def keychain_problem() -> str | None:
    try:
        check_keychain()
    except KeychainError as e:
        text = str(e)
        return text[:1].upper() + text[1:] + "."
    return None


async def list_connections(sign_ins: SignIns) -> Connections:
    problem = await anyio.to_thread.run_sync(keychain_problem)
    saved = await anyio.to_thread.run_sync(connections)
    servers: list[ConnectionInfo] = []
    for url in sorted(set(saved) | set(sign_ins.jobs)):
        entry = saved.get(url)
        account = Account.from_saved(entry) if isinstance(entry, dict) else None
        signed_in = False
        if account is not None and problem is None:
            try:
                signed_in = await SavedSignIn(url).exists()
            except KeychainError:
                signed_in = False
        job = sign_ins.jobs.get(url)
        when = entry.get("signed_in_at") if isinstance(entry, dict) else None
        servers.append(
            ConnectionInfo(
                url=url,
                host=urlsplit(url).netloc or url,
                signed_in=signed_in,
                signed_in_at=str(when) if when and signed_in else None,
                account=account.name if account and signed_in else None,
                account_source=account.source if account and signed_in else "none",
                sign_in=job.state() if job is not None else None,
                last_check=sign_ins.checks.get(url) if signed_in else None,
            )
        )
    return Connections(servers=servers, keychain_problem=problem)


async def sign_out(sign_ins: SignIns, url: str) -> SignedOut:
    sign_ins.cancel(url)
    sign_ins.forget_check(url)
    return SignedOut(revoked=await logout(url))
