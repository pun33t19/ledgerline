"""The ``ledgerline`` command.

    ledgerline pin [--lock FILE] [--yes] -- <server command>     approve a server's tools
    ledgerline pin [--lock FILE] [--yes] --http URL
    ledgerline proxy stdio [options] -- <server command>         run in front of a local server
    ledgerline proxy stdio [options] --upstream-http URL          the host launches it; it talks HTTP upstream
    ledgerline proxy http --upstream URL [--listen HOST:PORT] [options]
    ledgerline ui [--port PORT] [--no-browser]                    open the Attack Simulation Lab
    ledgerline verify --run RUN | --file ENTRIES.json             check a ledger chain
    ledgerline ledger migrate | runs | export --run RUN            manage the ledger database
    ledgerline approvals list | show ID | approve ID | deny ID     decide requests for a person's approval
    ledgerline policy init | check | test [DIR]                   create, check or test a policy folder
    ledgerline login URL | logout URL | connections               sign in to remote servers

Proxy options: --lock FILE, --no-verify-each-call, --policy DIR, and for the
ledger --ledger URL (or LEDGERLINE_DATABASE_URL), --run-id, --tenant, --user,
--digest-key FILE, --keep-args. With a ledger, new tools and calls the rulebook
holds for a person become approval requests: --approval-timeout MINUTES,
--review-url URL. A remote server's static key goes in
--header-file FILE or --header-env NAME=VARIABLE, never on the command line.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TextIO

import anyio
from mcp import StdioServerParameters
from mcp.client._transport import Transport
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from ledgerline import __version__
from ledgerline.approval.gate import DEFAULT_EXPIRES_IN, DEFAULT_REVIEW_URL, ApprovalGate
from ledgerline.approval.store import (
    Approval,
    ApprovalError,
    ApprovalStore,
    Decision,
    PostgresApprovals,
)
from ledgerline.ledger.digest import DEFAULT_KEY_FILE, Digester
from ledgerline.ledger.interceptor import LedgerInterceptor
from ledgerline.ledger.store import PostgresStore
from ledgerline.ledger.verify import VerifyResult, verify_chain
from ledgerline.pin.interceptor import PinInterceptor
from ledgerline.pin.lockfile import DEFAULT_LOCKFILE, Lockfile, LockfileError
from ledgerline.pin.pinning import Snapshot, compare, fetch_snapshot, print_review
from ledgerline.policy.bundle import (
    DEFAULT_POLICY_DIR,
    PolicyBundle,
    PolicyError,
    archive,
    init_folder,
    load_bundle,
)
from ledgerline.policy.engine import PolicyEngine
from ledgerline.policy.interceptor import PolicyInterceptor
from ledgerline.policy.testrunner import CASES_FILE, load_cases, run_cases
from ledgerline.proxy.interceptor import Chain, Interceptor

log = logging.getLogger("ledgerline")

DATABASE_ENV = "LEDGERLINE_DATABASE_URL"
REVIEWER_DATABASE_ENV = "LEDGERLINE_REVIEWER_DATABASE_URL"


def new_run_id() -> str:
    return f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def split_command(argv: list[str]) -> tuple[list[str], list[str]]:
    """Everything after the first ``--`` is a server command, passed through untouched."""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1 :]
    return argv, []


def add_header_options(parser: argparse.ArgumentParser, when: str) -> None:
    """Static credentials for a remote server: from a file or the environment, never from argv."""
    parser.add_argument(
        "--header-file",
        type=Path,
        action="append",
        default=[],
        metavar="FILE",
        help=f"{when}: send the 'Name: value' lines in FILE on every request (keep it chmod 600)",
    )
    parser.add_argument(
        "--header-env",
        action="append",
        default=[],
        metavar="NAME=VARIABLE",
        help=f"{when}: send header NAME with the value of environment variable VARIABLE",
    )


def static_headers(args: argparse.Namespace) -> dict[str, str]:
    """The headers from --header-file and --header-env (values are never logged)."""
    from ledgerline.proxy.bridge import header_from_env, read_header_file

    headers: dict[str, str] = {}
    for path in args.header_file:
        headers.update(read_header_file(path))
    for spec in args.header_env:
        name, value = header_from_env(spec, os.environ)
        headers[name] = value
    return headers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledgerline", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"ledgerline {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    ui = commands.add_parser("ui", help="open the Attack Simulation Lab in your browser")
    ui.add_argument("--port", type=int, default=8765, help="default: %(default)s")
    ui.add_argument("--no-browser", action="store_true", help="print the link but don't open a browser")
    ui.add_argument(
        "--dev", action="store_true", help="also accept the Vite dev server (http://127.0.0.1:5173)"
    )
    ui.add_argument(
        "--policy",
        type=Path,
        metavar="DIR",
        help="try your own policy folder in the Lab's what-if evaluator (default: the Lab's rulebook)",
    )

    pin = commands.add_parser("pin", help="review a server's tools and pin their definitions")
    pin.add_argument("--lock", type=Path, default=DEFAULT_LOCKFILE, help="lock file (default: %(default)s)")
    pin.add_argument("--http", metavar="URL", help="pin a Streamable HTTP server instead of a command")
    pin.add_argument("--yes", action="store_true", help="accept without asking (for scripts)")
    add_header_options(pin, "with --http")

    proxy = commands.add_parser("proxy", help="run the proxy in front of an MCP server")
    modes = proxy.add_subparsers(dest="mode", required=True)
    stdio = modes.add_parser(
        "stdio", help="front a local server started as a child process, or a remote one (--upstream-http)"
    )
    stdio.add_argument(
        "--upstream-http",
        metavar="URL",
        help="bridge to a Streamable HTTP server instead of starting one, e.g. https://mcp.example.com/mcp",
    )
    add_header_options(stdio, "with --upstream-http")
    http = modes.add_parser("http", help="front a Streamable HTTP server")
    http.add_argument(
        "--upstream", required=True, metavar="URL", help="the real server, e.g. http://127.0.0.1:8081/mcp"
    )
    http.add_argument("--listen", default="127.0.0.1:9000", metavar="HOST:PORT", help="default: %(default)s")
    http.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="HOST:PORT",
        help="extra Host header value to accept (needed when listening on a non-loopback address)",
    )
    for p in (stdio, http):
        p.add_argument("--lock", type=Path, default=DEFAULT_LOCKFILE, help="lock file (default: %(default)s)")
        p.add_argument(
            "--no-verify-each-call",
            dest="verify_each_call",
            action="store_false",
            help="don't re-fetch a tool's definition before each call (faster, misses silent rug pulls)",
        )
        p.add_argument(
            "--policy",
            type=Path,
            metavar="DIR",
            help="policy folder (rulebook) to check every call against; see `ledgerline policy init`",
        )
        p.add_argument(
            "--ledger",
            metavar="URL",
            default=os.environ.get(DATABASE_ENV),
            help=f"Postgres URL to record every tool call in (default: ${DATABASE_ENV})",
        )
        p.add_argument("--run-id", default=None, help="name of this session's chain (default: time + random)")
        p.add_argument("--tenant", default="default", help="default: %(default)s")
        p.add_argument("--user", default=None, help="who the agent acts for (default: your login name)")
        p.add_argument(
            "--digest-key",
            type=Path,
            default=DEFAULT_KEY_FILE,
            help="secret key for argument fingerprints, created if missing (default: %(default)s)",
        )
        p.add_argument(
            "--keep-args",
            action="store_true",
            help="also store raw arguments (erasable, apart from the chain)",
        )
        p.add_argument(
            "--approval-timeout",
            type=positive_minutes,
            default=DEFAULT_EXPIRES_IN,
            metavar="MINUTES",
            help="how long a call waits for a person before it counts as denied (default: 15)",
        )
        p.add_argument(
            "--review-url",
            default=DEFAULT_REVIEW_URL,
            metavar="URL",
            help="where people approve requests; the agent is sent there (default: %(default)s)",
        )

    login = commands.add_parser("login", help="sign in to a remote MCP server (opens your browser)")
    login.add_argument("url", metavar="URL", help="the server, e.g. https://mcp.example.com/mcp")
    login.add_argument(
        "--no-browser", action="store_true", help="print the sign-in link instead of opening it"
    )
    logout = commands.add_parser("logout", help="sign out of a remote MCP server and delete its tokens")
    logout.add_argument("url", metavar="URL")
    listing = commands.add_parser("connections", help="list the remote servers you are signed in to")
    listing.add_argument(
        "--check",
        action="store_true",
        help="ask each server whether it still accepts the sign-in (renews it if needed; no browser)",
    )

    verify = commands.add_parser("verify", help="check that a ledger chain is intact")
    source = verify.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", help="a run in the ledger database")
    source.add_argument("--file", type=Path, help="a JSON array of entries (from `ledgerline ledger export`)")
    verify.add_argument("--ledger", metavar="URL", default=os.environ.get(DATABASE_ENV))

    ledger = commands.add_parser("ledger", help="manage the ledger database")
    actions = ledger.add_subparsers(dest="action", required=True)
    migrate = actions.add_parser("migrate", help="create or upgrade the tables (run as the database owner)")
    migrate.add_argument(
        "--app-password-env",
        metavar="VAR",
        help="let the ledgerline_app role log in with the password in this environment variable",
    )
    migrate.add_argument(
        "--reviewer-password-env",
        metavar="VAR",
        help="let the ledgerline_reviewer role (decides approvals) log in with the password in this variable",
    )
    actions.add_parser("runs", help="list recorded runs")
    export = actions.add_parser("export", help="print a run's entries as JSON")
    export.add_argument("--run", required=True)
    for p in (migrate, *actions.choices.values()):
        if not any(a.dest == "ledger" for a in p._actions):
            p.add_argument("--ledger", metavar="URL", default=os.environ.get(DATABASE_ENV))

    approvals = commands.add_parser("approvals", help="list and decide requests for a person's approval")
    approval_actions = approvals.add_subparsers(dest="action", required=True)
    listing_approvals = approval_actions.add_parser("list", help="requests waiting for a decision")
    listing_approvals.add_argument("--all", action="store_true", help="also decided and expired requests")
    listing_approvals.add_argument("--run", help="only this run")
    show = approval_actions.add_parser(
        "show", help="one request in full: what was asked, the evidence, the decision"
    )
    show.add_argument("id", metavar="ID")
    for name, text in (("approve", "let the agent's identical retry run, once"), ("deny", "refuse it")):
        decide = approval_actions.add_parser(name, help=text)
        decide.add_argument("id", metavar="ID")
        decide.add_argument("--reason", help="why (kept with the decision)")
    for p in approval_actions.choices.values():
        p.add_argument(
            "--ledger",
            metavar="URL",
            default=os.environ.get(REVIEWER_DATABASE_ENV) or os.environ.get(DATABASE_ENV),
            help=f"the ledger database; deciding needs the reviewer role (default: ${REVIEWER_DATABASE_ENV},"
            f" then ${DATABASE_ENV})",
        )

    policy = commands.add_parser("policy", help="create or check a policy folder (the rulebook)")
    policy_actions = policy.add_subparsers(dest="action", required=True)
    for name, text in (
        ("init", "create a policy folder with the starter rulebook"),
        ("check", "check a policy folder and print its hash and rules"),
        ("test", "run the test cases (cases.yaml) against a policy folder"),
    ):
        p = policy_actions.add_parser(name, help=text)
        p.add_argument(
            "dir",
            nargs="?",
            type=Path,
            default=DEFAULT_POLICY_DIR,
            help="policy folder (default: %(default)s)",
        )
        if name == "test":
            p.add_argument("--cases", type=Path, metavar="FILE", help="cases file (default: DIR/cases.yaml)")
    return parser


def positive_minutes(text: str) -> timedelta:
    try:
        minutes = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number of minutes: {text!r}") from None
    if not 0 < minutes <= 7 * 24 * 60:
        raise argparse.ArgumentTypeError("give between 0 and 10080 minutes (a week)")
    return timedelta(minutes=minutes)


def load_lock(path: Path, *, approvals: bool) -> Lockfile:
    """The pins. Without a lock file, a proxy with approvals starts empty: every tool waits for a person."""
    if approvals and not path.exists():
        log.warning("%s not found: every tool stays hidden until a person approves it", path)
        return Lockfile()
    return Lockfile.load(path)


@dataclass
class Databases:
    """The ledger and the approvals, both in the ledger database."""

    url: str
    ledger: PostgresStore
    approvals: PostgresApprovals

    async def aclose(self) -> None:
        await self.ledger.aclose()
        await self.approvals.aclose()


def policy_step(
    args: argparse.Namespace, lock: Lockfile, gate: ApprovalGate | None = None
) -> PolicyInterceptor | None:
    """The policy check, if a policy folder was given. A bad folder raises PolicyError: no start (ADR-012)."""
    if args.policy is None:
        log.warning("no policy configured: calls aren't checked against a rulebook (use --policy DIR)")
        return None
    bundle = load_bundle(args.policy)
    kept = archive(bundle)
    log.info("checking calls against %s (rulebook %s, kept in %s)", args.policy, bundle.sha256[:12], kept)
    return PolicyInterceptor(PolicyEngine(bundle), lock=lock, user=args.user, approvals=gate)


def build_chain(args: argparse.Namespace, server: str) -> tuple[Interceptor, Databases | None]:
    """Pin check, then policy, wrapped by the ledger when one is configured (write-before-forward).

    With a ledger, approvals live in the same database (ADR-015): new or changed tools
    and calls the rulebook holds for a person become requests instead of plain refusals.
    """
    run_id = args.run_id or new_run_id()
    approvals = PostgresApprovals(args.ledger) if args.ledger else None
    digester = Digester.from_file(args.digest_key) if args.ledger else None
    lock = load_lock(args.lock, approvals=approvals is not None)
    links: list[Interceptor] = [
        PinInterceptor(
            lock, verify_each_call=args.verify_each_call, approvals=approvals, server=server, run_id=run_id
        )
    ]
    gate = None
    if approvals is not None and digester is not None:
        gate = ApprovalGate(
            approvals,
            run_id=run_id,
            server=server,
            digester=digester,
            expires_in=args.approval_timeout,
            review_url=args.review_url,
        )
    if policy := policy_step(args, lock, gate):
        links.append(policy)
    chain = Chain(links)
    if approvals is None or digester is None:
        log.warning("no ledger configured: tool calls are not recorded (use --ledger or $%s)", DATABASE_ENV)
        return chain, None

    def pinned_hash(name: str) -> str | None:
        pin = lock.tools.get(name)  # read at call time: approved tools are added as they are approved
        return pin.sha256 if pin else None

    store = PostgresStore(args.ledger)
    ledger = LedgerInterceptor(
        chain,
        store,
        run_id=run_id,
        server=server,
        digester=digester,
        tenant=args.tenant,
        user=args.user,
        tool_hash=pinned_hash,
        keep_args=args.keep_args,
    )
    log.info("recording tool calls in the ledger as run %s", run_id)
    return ledger, Databases(args.ledger, store, approvals)


def check_database(url: str) -> None:
    """Fail at startup, not on the first call, if the ledger database is unreachable."""
    import psycopg

    try:
        psycopg.connect(url, connect_timeout=5).close()
    except psycopg.Error as e:
        raise ValueError(f"can't reach the ledger database: {e}".strip()) from e


def run_pin(args: argparse.Namespace, command: list[str], out: TextIO = sys.stdout) -> int:
    transport: Transport | None
    if args.http and command:
        raise ValueError("use either --http or a server command, not both")
    if args.http:
        headers = static_headers(args)

        async def snapshot_http() -> Snapshot:
            import httpx2

            from ledgerline.auth.oauth import not_signed_in

            auth = await saved_sign_in(args.http)
            async with httpx2.AsyncClient(headers=headers, auth=auth) as http:
                if auth is None and await needs_sign_in(http, args.http):
                    raise ValueError(not_signed_in(args.http))
                return await fetch_snapshot(streamable_http_client(args.http, http_client=http))

        snapshot = anyio.run(snapshot_http)
        transport = None
    elif args.header_file or args.header_env:
        raise ValueError("--header-file and --header-env go with --http")
    elif command:
        transport = stdio_client(StdioServerParameters(command=command[0], args=command[1:]))
    else:
        raise ValueError("give a server command after -- or use --http")

    if transport is not None:
        snapshot = anyio.run(fetch_snapshot, transport)
    old = Lockfile.load(args.lock) if args.lock.exists() else None
    changes = compare(old, snapshot)
    print_review(out, snapshot, changes)

    if old is not None and not changes.any:
        print(f"\n{args.lock} is up to date.", file=out)
        return 0
    if not args.yes:
        answer = input(f"\nPin these definitions in {args.lock}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Nothing written.", file=out)
            return 1
    Lockfile(tools=snapshot.tools, server=snapshot.server).save(args.lock)
    print(f"\nWrote {len(snapshot.tools)} pin(s) to {args.lock}.", file=out)
    return 0


def run_proxy_stdio(args: argparse.Namespace, command: list[str]) -> int:
    from ledgerline.proxy.stdio import StdioProxy, stdin_lines, write_stdout

    if args.upstream_http:
        return run_bridge(args)
    if args.header_file or args.header_env:
        raise ValueError("--header-file and --header-env go with --upstream-http")
    chain, store = build_chain(args, server=" ".join(command))
    if store:
        check_database(store.url)
    proxy = StdioProxy(command, chain)

    async def run() -> int:
        try:
            return await proxy.run(stdin_lines(), write_stdout)
        finally:
            if store:
                await store.aclose()

    return anyio.run(run)


def run_bridge(args: argparse.Namespace) -> int:
    """stdio in, Streamable HTTP out (ADR-010): the host launches this like any local server."""
    from ledgerline.proxy.bridge import BridgeProxy
    from ledgerline.proxy.stdio import stdin_lines, write_stdout

    headers = static_headers(args)  # read before anything starts: a bad file stops us here
    chain, store = build_chain(args, server=args.upstream_http)
    if store:
        check_database(store.url)
    log.info("bridging stdio to %s", args.upstream_http)
    # The SDK logs a stack trace when a saved sign-in can't be renewed; the host gets a clear message instead.
    logging.getLogger("mcp.client.auth").setLevel(logging.CRITICAL)

    async def run() -> int:
        try:
            auth = await saved_sign_in(args.upstream_http)
            if auth is not None:
                log.info("using your saved sign-in for %s", args.upstream_http)
                if isinstance(chain, LedgerInterceptor):  # entries name the account (ADR-013)
                    chain.upstream_account = await signed_in_account(args.upstream_http)
            proxy = BridgeProxy(args.upstream_http, chain, headers=headers, auth=auth)
            return await proxy.run(stdin_lines(), write_stdout)
        finally:
            if store:
                await store.aclose()

    return anyio.run(run)


async def saved_sign_in(url: str) -> Any:
    """The keychain sign-in for ``url`` (an httpx2 auth), or None. No keychain counts as not signed in."""
    from ledgerline.auth.keychain import KeychainError
    from ledgerline.auth.oauth import bridge_auth

    try:
        return await bridge_auth(url)
    except KeychainError as e:
        log.warning("%s", e)
        return None


async def signed_in_account(url: str) -> dict[str, Any]:
    """The ledger's ``actor.upstream_account`` for a saved sign-in: who, and who said so."""
    from ledgerline.auth.identity import UNKNOWN
    from ledgerline.auth.keychain import saved_account

    account = await anyio.to_thread.run_sync(saved_account, url)
    return (account or UNKNOWN).record()


async def needs_sign_in(http: Any, url: str) -> bool:
    """True if ``url`` refuses a request for want of a sign-in (HTTP 401)."""
    probe = {"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}}
    response = await http.post(url, json=probe, headers={"accept": "application/json, text/event-stream"})
    return bool(response.status_code == 401)


def run_login(args: argparse.Namespace, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    import webbrowser

    from ledgerline.auth.oauth import login

    def opener(link: str) -> bool:
        return False if args.no_browser else webbrowser.open(link)

    logging.getLogger("mcp.client.auth").setLevel(logging.CRITICAL)  # our own message says what failed

    account = anyio.run(
        lambda: login(args.url, open_browser=opener, say=lambda text: print(text, file=sys.stderr))
    )
    print(f"Signed in to {args.url} as {describe_account(account)}.", file=out)
    print("The bridge will use this sign-in and renew it on its own.", file=out)
    return 0


def run_logout(args: argparse.Namespace, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    from ledgerline.auth.keychain import connections
    from ledgerline.auth.oauth import logout

    if args.url not in connections():
        print(f"Not signed in to {args.url}; nothing to do.", file=out)
        return 0
    revoked = anyio.run(logout, args.url)
    note = (
        "the server cancelled the tokens"
        if revoked
        else "the server couldn't be told, so the tokens may still work there until they expire"
    )
    print(f"Signed out of {args.url} ({note}); the tokens are deleted here.", file=out)
    return 0


def run_connections(out: TextIO | None = None, *, check: bool = False) -> int:
    out = out or sys.stdout
    from ledgerline.auth.check import check_sign_in
    from ledgerline.auth.identity import UNKNOWN, Account
    from ledgerline.auth.keychain import connections

    servers = connections()
    if not servers:
        print("Not signed in to any remote server. Sign in with `ledgerline login URL`.", file=out)
        return 0
    for url, info in sorted(servers.items()):
        account = Account.from_saved(info) if isinstance(info, dict) else UNKNOWN
        when = info.get("signed_in_at", "?") if isinstance(info, dict) else "?"
        print(f"{url}  signed in {when}  as {describe_account(account)}", file=out)
        if check:
            print(f"    {describe_check(anyio.run(check_sign_in, url))}", file=out)
    return 0


def describe_check(result: Any) -> str:
    """One line for ``connections --check``: the result, then why or what answered."""
    label = {
        "working": "working",
        "needs_sign_in": "needs sign-in",
        "refused": "refused",
        "unreachable": "unreachable",
        "failed": "check failed",
    }[result.state]
    if result.state == "working":
        extra = [result.server or "the server answered", "renewed the token" if result.renewed else ""]
        return f"{label}: " + ", ".join(e for e in extra if e)
    return f"{label}: {result.detail}"


def describe_account(account: Any) -> str:
    """``alice@example.com (from the ID token)``, or a plain note that the server didn't say."""
    where = {"id_token": "the ID token", "userinfo": "the server's userinfo"}
    if account.name is None:
        return "an account the server didn't name"
    return f"{account.name} (from {where.get(account.source, account.source)})"


def run_proxy_http(args: argparse.Namespace) -> int:
    import uvicorn

    from ledgerline.api.security import LocalGuard, is_loopback, loopback_hosts
    from ledgerline.demo.common import parse_host_port
    from ledgerline.proxy.http import build_app

    host, port = parse_host_port(args.listen)
    allowed = set(args.allow_host) | (loopback_hosts(port) if is_loopback(host) else set())
    if not allowed:
        log.warning("listening on %s without --allow-host: Host header checks are off", host)
    # MCP clients aren't browsers, so any Origin header means a web page is trying to reach the proxy.
    guard = LocalGuard(allowed_hosts=allowed, allowed_origins=set(), token=None, add_security_headers=False)
    chain, store = build_chain(args, server=args.upstream)
    if store:
        check_database(store.url)
    app = build_app(args.upstream, chain, guard)
    log.info("proxying http://%s:%d/mcp → %s", host, port, args.upstream)
    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)
    return 0


def run_ui(args: argparse.Namespace) -> int:
    import secrets
    import webbrowser

    import uvicorn

    from ledgerline.api.app import create_app
    from ledgerline.api.security import LocalGuard, loopback_hosts, loopback_origins

    # A fixed token from the environment is for automated browser tests; normally it is random.
    token = os.environ.get("LEDGERLINE_UI_TOKEN") or secrets.token_urlsafe(24)
    origins = loopback_origins(args.port)
    if args.dev:
        origins |= loopback_origins(5173)
    guard = LocalGuard(allowed_hosts=loopback_hosts(args.port), allowed_origins=origins, token=token)
    app = create_app(guard, policy_dir=args.policy)  # a bad --policy folder stops here, before any link
    url = f"http://127.0.0.1:{args.port}/?token={token}"
    print(f"\n  Ledgerline Lab: {url}\n", file=sys.stderr)
    if args.dev:
        print(f"  Dev UI:         http://127.0.0.1:5173/?token={token}\n", file=sys.stderr)
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
    return 0


# What "expected" and "found" mean for each kind of break.
_LABELS = {
    "edited": ("Sealed as", "Contents hash to"),
    "broken_link": ("Previous entry", "This entry points to"),
    "bad_seq": ("Expected number", "Found number"),
    "wrong_run": ("Run", "This entry's run"),
}


def print_verify(result: VerifyResult, label: str, out: TextIO) -> None:
    if result.ok:
        print(f"✓ {label}: {result.count} entries, chain intact.", file=out)
        if result.head_hash:
            print(f"  Head hash: {result.head_hash}", file=out)
        return
    problem = result.problem
    if problem is None:  # a failed result always carries a problem
        return
    print(f"✗ {label}: {problem.message}", file=out)
    if result.verified:
        n = result.verified
        print(f"  Entries 1 to {n} are intact. Nothing from entry {n + 1} on can be trusted.", file=out)
    expected, found = _LABELS.get(problem.kind, ("Expected", "Found"))
    width = max(len(expected), len(found)) + 1
    if problem.expected:
        print(f"  {expected + ':':<{width}} {problem.expected}", file=out)
    if problem.found:
        print(f"  {found + ':':<{width}} {problem.found}", file=out)


def need_database(url: str | None) -> str:
    if not url:
        raise ValueError(f"give the ledger database with --ledger URL or ${DATABASE_ENV}")
    return url


def run_verify(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    if args.file:
        entries: Any = json.loads(args.file.read_text(encoding="utf-8"))
        if isinstance(entries, dict) and isinstance(entries.get("entries"), list):
            entries = entries["entries"]  # a test vector (spec/vectors/*.json)
        if not isinstance(entries, list):
            raise ValueError(f"{args.file} should hold a JSON array of ledger entries")
        result = verify_chain(entries)
        print_verify(result, str(args.file), out)
        return 0 if result.ok else 1

    store = PostgresStore(need_database(args.ledger))

    async def load() -> tuple[list[Any], list[int]]:
        try:
            return await store.entries(args.run), await store.link_breaks(args.run)
        finally:
            await store.aclose()

    entries, breaks = anyio.run(load)
    if not entries:
        raise ValueError(f"no entries for run {args.run!r}")
    result = verify_chain(entries)
    print_verify(result, f"run {args.run}", out)
    # A second, independent check, done by the database itself.
    if breaks:
        print(f"  SQL check (LAG): rows out of place at seq {', '.join(map(str, breaks))}.", file=out)
    else:
        print("  SQL check (LAG): every row follows the one before it.", file=out)
    return 0 if result.ok and not breaks else 1


def run_ledger(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    url = need_database(args.ledger)
    if args.action == "migrate":
        from ledgerline.ledger.migrate import migrate

        def password(var: str | None) -> str | None:
            if not var:
                return None
            value = os.environ.get(var)
            if not value:
                raise ValueError(f"${var} is empty")
            return value

        app, reviewer = password(args.app_password_env), password(args.reviewer_password_env)
        applied = anyio.run(lambda: migrate(url, app_password=app, reviewer_password=reviewer))
        print(f"Applied {', '.join(applied)}." if applied else "The ledger schema is up to date.", file=out)
        return 0

    store = PostgresStore(url)
    if args.action == "runs":

        async def runs() -> list[tuple[str, int, str]]:
            try:
                return await store.runs()
            finally:
                await store.aclose()

        for run_id, count, last in anyio.run(runs):
            print(f"{run_id}  {count:>5} entries  last {last}", file=out)
        return 0

    async def export() -> list[Any]:
        try:
            return await store.entries(args.run)
        finally:
            await store.aclose()

    print(json.dumps(anyio.run(export), indent=2, ensure_ascii=False), file=out)
    return 0


def describe_approval(a: Approval, now: datetime) -> str:
    """One line: id, state, tool, run, and what happens next."""
    if a.status == "pending" and a.expires_at is not None:
        minutes = max(0, int((a.expires_at - now).total_seconds() // 60))
        state = f"pending, expires in {minutes} min"
    elif a.status == "pending":
        state = "pending"
    elif a.status == "approved":
        state = f"approved by {a.decided_by}" + (", used" if a.used_at else ", not used yet")
    elif a.status == "denied":
        state = f"denied by {a.decided_by}"
    else:
        state = "expired (counts as denied)"
    return f"{a.id}  {a.kind:<4}  {a.tool}  run {a.run_id}  {state}"


def show_approval(a: Approval, now: datetime, out: TextIO) -> None:
    def when(t: datetime | None) -> str:
        return "-" if t is None else f"{t.astimezone():%Y-%m-%d %H:%M:%S}"

    print(describe_approval(a, now), file=out)
    print(f"  server     {a.server}", file=out)
    print(f"  requested  {when(a.requested_at)}", file=out)
    print(f"  expires    {when(a.expires_at)}", file=out)
    print(f"  key        {a.key}", file=out)
    if a.decided_at:
        print(f"  decided    {when(a.decided_at)} by {a.decided_by}", file=out)
    if a.reason:
        print(f"  reason     {a.reason}", file=out)
    if a.used_at:
        print(f"  used       {when(a.used_at)}", file=out)
    print("  evidence", file=out)
    for line in json.dumps(a.evidence, indent=2, ensure_ascii=False).splitlines():
        print(f"    {line}", file=out)


def run_approvals(
    args: argparse.Namespace, out: TextIO = sys.stdout, store: ApprovalStore | None = None
) -> int:
    import getpass

    from psycopg.errors import InsufficientPrivilege

    approvals = store or PostgresApprovals(need_database(args.ledger))

    async def act() -> int:
        try:
            if args.action == "list":
                found = await approvals.find(status=None if args.all else "pending", run_id=args.run)
                if not found:
                    print("No requests waiting for a decision." if not args.all else "No requests.", file=out)
                now = datetime.now(UTC)
                for a in found:
                    print(describe_approval(a, now), file=out)
                return 0
            if args.action == "show":
                approval = await approvals.get(args.id)
                if approval is None:
                    raise ApprovalError(f"No approval request {args.id}.")
                show_approval(approval, datetime.now(UTC), out)
                return 0
            decision: Decision = "approved" if args.action == "approve" else "denied"
            try:
                a = await approvals.decide(
                    args.id, decision, by=f"cli:{getpass.getuser()}", reason=args.reason
                )
            except InsufficientPrivilege:
                raise ApprovalError(
                    "This database user can't decide approvals. Connect as ledgerline_reviewer"
                    f" (--ledger URL or ${REVIEWER_DATABASE_ENV})."
                ) from None
            if a.status == "approved":
                until = f" before {a.expires_at.astimezone():%H:%M}" if a.expires_at else ""
                print(
                    f"Approved {a.id} ({a.tool}, run {a.run_id}). The agent's identical call will run once"
                    f" if it comes{until}.",
                    file=out,
                )
            else:
                print(f"Denied {a.id} ({a.tool}, run {a.run_id}).", file=out)
            return 0
        finally:
            await approvals.aclose()

    return anyio.run(act)


def run_policy_tests(bundle: PolicyBundle, cases_file: Path, out: TextIO) -> int:
    """Exit code 0 if every case passes, 1 if any fails (2 for a bad file, via PolicyError)."""
    engine = PolicyEngine(bundle)
    results = run_cases(engine, load_cases(cases_file, engine))
    for r in results:
        if r.decision is None:
            print(f"✗ {r.case.name}: policy check failed: {r.error}", file=out)
            continue
        rules = f" ({', '.join(r.decision.matched_rules)})" if r.decision.matched_rules else ""
        if r.passed:
            print(f"✓ {r.case.name}: {r.decision.verdict}{rules}", file=out)
            continue
        wanted: str = r.case.expect
        if r.case.rules is not None:
            wanted += f" ({', '.join(sorted(r.case.rules))})"
        print(f"✗ {r.case.name}: expected {wanted}, got {r.decision.verdict}{rules}", file=out)
    failed = sum(not r.passed for r in results)
    print(
        f"\n{len(results)} case(s): {len(results) - failed} passed, {failed} failed "
        f"(rulebook {bundle.sha256[:12]})",
        file=out,
    )
    return 1 if failed else 0


def run_policy(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    if args.action == "init":
        init_folder(args.dir)
        print(
            f"Created {args.dir} with the starter rulebook. "
            f"Check it with `ledgerline policy check {args.dir}`.",
            file=out,
        )
        return 0
    bundle = load_bundle(args.dir)
    if args.action == "test":
        return run_policy_tests(bundle, args.cases or args.dir / CASES_FILE, out)
    print(f"✓ {args.dir}: {len(bundle.rule_ids)} rule(s), rulebook hash {bundle.sha256}", file=out)
    for rule_id in bundle.rule_ids:
        print(f"  rule  {rule_id}", file=out)
    trusted = ", ".join(sorted(bundle.trusted_tools)) or "(none: every tool's result taints the session)"
    print(f"  trusted tools: {trusted}", file=out)
    for tool, damaging in sorted(bundle.damaging_overrides.items()):
        print(f"  {tool}: {'damaging' if damaging else 'not damaging'} (override)", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    # Logs go to stderr: in stdio mode, stdout carries the protocol.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="ledgerline: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per upstream request is noise
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    own, command = split_command(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(own)

    try:
        if args.command == "pin":
            return run_pin(args, command)
        if args.command == "ui":
            return run_ui(args)
        if args.command == "login":
            return run_login(args)
        if args.command == "logout":
            return run_logout(args)
        if args.command == "connections":
            return run_connections(check=args.check)
        if args.command == "verify":
            return run_verify(args)
        if args.command == "ledger":
            return run_ledger(args)
        if args.command == "policy":
            return run_policy(args)
        if args.command == "approvals":
            return run_approvals(args)
        if args.mode == "stdio":
            if args.upstream_http and command:
                raise ValueError("use either --upstream-http or a server command after --, not both")
            if not command and not args.upstream_http:
                raise ValueError(
                    "give the server command after --, e.g. ledgerline proxy stdio -- demo-weather,"
                    " or --upstream-http URL"
                )
            return run_proxy_stdio(args, command)
        if command:
            raise ValueError("proxy http takes --upstream, not a command")
        return run_proxy_http(args)
    except (LockfileError, PolicyError, ValueError, OSError) as e:
        log.error("%s", e)
        return 2
    except Exception as e:  # sign-in failures (keychain, OAuth, network) end the command plainly
        from mcp.client.auth.exceptions import OAuthFlowError

        from ledgerline.auth.keychain import KeychainError
        from ledgerline.auth.oauth import LoginError

        if isinstance(e, LoginError | KeychainError | OAuthFlowError):
            log.error("sign-in failed: %s", e)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
