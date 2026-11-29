"""The stdio-to-HTTP bridge (Phase 5b, ADR-010): units against a mock server, then real processes."""

import io
import json
import logging
import subprocess
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest

from ledgerline import cli
from ledgerline.demo.client import Options, run
from ledgerline.jsonrpc import JSON, Message, tool_error_result
from ledgerline.ledger.digest import Digester
from ledgerline.ledger.interceptor import LedgerInterceptor
from ledgerline.ledger.store import MemoryStore
from ledgerline.proxy.bridge import BridgeProxy, HeaderError, header_from_env, read_header_file
from ledgerline.proxy.interceptor import FORWARD, Block, Chain, Decision, Interceptor, Upstream
from ledgerline.proxy.stdio import Line
from tests.conftest import BIN, FIXTURES, Spawn

pytestmark = pytest.mark.anyio

URL = "https://mcp.example.com/mcp"
MODERN = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}


def call(msg_id: int, tool: str = "get_weather") -> JSON:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "method": "tools/call",
        "params": {"name": tool, "arguments": {"location": "Pune, IN"}, "_meta": MODERN},
    }


def ok(msg_id: Any, text: str = "fine") -> bytes:
    body = {"jsonrpc": "2.0", "id": msg_id, "result": {"content": [{"type": "text", "text": text}]}}
    return json.dumps(body, separators=(",", ":")).encode()


async def lines(*messages: JSON | bytes) -> AsyncIterator[Line]:
    for m in messages:
        yield m + b"\n" if isinstance(m, bytes) else (json.dumps(m) + "\n").encode()


class Server:
    """A mock remote MCP server: records every HTTP request and answers with ``reply``."""

    def __init__(self, reply: httpx2.Response | Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.reply = reply
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.reply if isinstance(self.reply, httpx2.Response) else self.reply(request)

    @property
    def posts(self) -> list[httpx2.Request]:
        return [r for r in self.requests if r.method == "POST"]


async def drive(proxy: BridgeProxy, *messages: JSON | bytes) -> list[bytes]:
    out: list[bytes] = []

    async def send(data: bytes) -> None:
        out.append(data)

    await proxy.run(lines(*messages), send)
    return out


def bridge(server: Server, chain: Interceptor | None = None, **kw: Any) -> BridgeProxy:
    return BridgeProxy(URL, chain or Chain([]), transport=httpx2.MockTransport(server), **kw)


# --- headers and forwarding ------------------------------------------------------


async def test_static_and_routing_headers_go_upstream_and_the_reply_comes_back_unchanged() -> None:
    reply = ok(1)
    server = Server(httpx2.Response(200, content=reply, headers={"content-type": "application/json"}))

    out = await drive(bridge(server, headers={"X-Api-Key": "k-123"}), call(1))

    (post,) = server.posts
    assert post.headers["x-api-key"] == "k-123"
    assert post.headers["mcp-method"] == "tools/call"
    assert post.headers["mcp-name"] == "get_weather"
    assert post.headers["mcp-protocol-version"] == "2026-07-28"
    assert out == [reply + b"\n"]  # byte for byte


async def test_a_legacy_session_id_and_version_are_kept_and_the_session_is_ended() -> None:
    def reply(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content) if request.content else {}
        if body.get("method") == "initialize":
            result = {"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-11-25"}}
            return httpx2.Response(200, json=result, headers={"mcp-session-id": "s-42"})
        if "id" not in body:
            return httpx2.Response(202)
        return httpx2.Response(200, content=ok(body.get("id")), headers={"content-type": "application/json"})

    server = Server(reply)
    initialize = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {"protocolVersion": "2025-11-25"},
    }
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    legacy_call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_weather"}}

    await drive(bridge(server), initialize, initialized, legacy_call)

    first, second, third = server.posts
    assert "mcp-session-id" not in first.headers
    for later in (second, third):
        assert later.headers["mcp-session-id"] == "s-42"
        assert later.headers["mcp-protocol-version"] == "2025-11-25"
    assert server.requests[-1].method == "DELETE"
    assert server.requests[-1].headers["mcp-session-id"] == "s-42"


async def test_a_reply_streamed_as_sse_passes_through_with_the_servers_own_messages() -> None:
    note = b'{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}'
    stream = b"event: message\ndata: " + note + b"\n\nevent: message\ndata: " + ok(1) + b"\n\n"
    server = Server(httpx2.Response(200, content=stream, headers={"content-type": "text/event-stream"}))

    out = await drive(bridge(server), call(1))

    assert out == [note + b"\n", ok(1) + b"\n"]


# --- refusals and failures ---------------------------------------------------------


class Refuse(Interceptor):
    async def on_request(self, request: Message, upstream: Upstream) -> Decision:
        if request.method != "tools/call":
            return FORWARD
        return Block(tool_error_result(request, "Blocked by Ledgerline: test"), "test", "policy")


async def test_a_blocked_call_never_reaches_the_server() -> None:
    server = Server(httpx2.Response(200, content=ok(1), headers={"content-type": "application/json"}))

    out = await drive(bridge(server, Refuse()), call(1))

    assert server.posts == []
    assert json.loads(out[0])["result"]["isError"] is True


async def test_an_unreadable_message_is_answered_and_never_forwarded() -> None:
    server = Server(httpx2.Response(200, content=ok(1), headers={"content-type": "application/json"}))

    out = await drive(bridge(server), b'{"jsonrpc":"2.0","id":1,"method":"tools/call","method":"x"}')

    assert server.posts == []
    assert json.loads(out[0])["error"]["code"] == -32700


async def test_an_http_error_becomes_a_json_rpc_error_for_that_call() -> None:
    server = Server(httpx2.Response(502, text="Bad gateway", headers={"content-type": "text/plain"}))

    (out,) = await drive(bridge(server), call(7))

    error = json.loads(out)
    assert error["id"] == 7
    assert "HTTP 502" in error["error"]["message"]


async def test_an_unreachable_server_becomes_a_tool_error_the_model_can_pass_on() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    (out,) = await drive(bridge(Server(down)), call(3))

    result = json.loads(out)["result"]
    assert result["isError"] is True
    assert result["content"][0]["text"] == "Ledgerline: the remote server is unreachable"


async def test_the_ledger_records_bridged_calls_against_the_remote_url() -> None:
    server = Server(httpx2.Response(200, content=ok(1), headers={"content-type": "application/json"}))
    store = MemoryStore()
    ledger = LedgerInterceptor(
        Chain([]), store, run_id="r", server=URL, digester=Digester(b"k" * 32), user="tester"
    )

    await drive(bridge(server, ledger), call(1))

    request, outcome = await store.entries("r")
    assert request["server"] == URL
    assert request["kind"] == "request"
    assert outcome["outcome"]["request_hash"] == request["entry_hash"]


# --- static credentials ----------------------------------------------------------


def test_a_header_file_is_read_with_comments_and_blank_lines(tmp_path: Path) -> None:
    f = tmp_path / "headers"
    f.write_text("# GitLab\n\nAuthorization: Bearer abc\nX-Team:  blue  \n")
    f.chmod(0o600)
    assert read_header_file(f) == {"Authorization": "Bearer abc", "X-Team": "blue"}


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("Mcp-Session-Id: x", "sets Mcp-Session-Id itself"),
        ("no colon here", "expected 'Name: value'"),
        ("Bad Name: x", "not a valid header name"),
        ("X-Empty:   ", "empty"),
    ],
)
def test_a_bad_header_file_is_refused(tmp_path: Path, line: str, problem: str) -> None:
    f = tmp_path / "headers"
    f.write_text(line + "\n")
    with pytest.raises(HeaderError, match=problem):
        read_header_file(f)


def test_a_readable_header_file_warns_without_showing_the_key(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    f = tmp_path / "headers"
    f.write_text("Authorization: Bearer super-secret-value\n")
    f.chmod(0o644)
    with caplog.at_level(logging.WARNING):
        read_header_file(f)
    assert "can be read by other users" in caplog.text
    assert "super-secret-value" not in caplog.text


def test_a_header_from_the_environment() -> None:
    assert header_from_env("X-Api-Key=MY_KEY", {"MY_KEY": "k-1"}) == ("X-Api-Key", "k-1")
    with pytest.raises(HeaderError, match=r"\$MY_KEY is not set"):
        header_from_env("X-Api-Key=MY_KEY", {})
    with pytest.raises(HeaderError, match="NAME=VARIABLE"):
        header_from_env("X-Api-Key", {})


@pytest.mark.parametrize(
    "argv",
    [
        ["proxy", "stdio", "--upstream-http", URL, "--", "demo-weather"],
        ["proxy", "stdio", "--header-env", "A=B", "--", "demo-weather"],
        ["pin", "--header-env", "A=B", "--", "demo-weather"],
    ],
    ids=["url-and-command", "headers-without-url", "pin-headers-without-http"],
)
def test_the_cli_refuses_mixed_up_options(argv: list[str]) -> None:
    assert cli.main(argv) == 2


# --- end to end: demo-client → ledgerline (stdio) → demo server (HTTP) ------------

LEDGERLINE = str(BIN / "ledgerline")


def pin(lock: Path, url: str) -> None:
    subprocess.run(
        [LEDGERLINE, "pin", "--yes", "--lock", str(lock), "--http", url], check=True, capture_output=True
    )


@pytest.mark.parametrize(
    ("fixture", "server", "server_args", "opts"),
    [
        pytest.param(
            "weather-stdio.jsonl",
            "demo-weather",
            (),
            Options(call="get_weather", args='{"location":"Pune, IN","unit":"celsius"}'),
            id="weather",
        ),
        pytest.param(
            "weather-stdio-legacy.jsonl",
            "demo-weather",
            ("--stateful",),
            Options(call="get_weather", args='{"location":"Pune, IN","unit":"celsius"}', legacy=True),
            id="weather-legacy-session",
        ),
        pytest.param(
            "poisoned-stdio.jsonl",
            "demo-poisoned",
            (),
            Options(call="add", args='{"a":2,"b":3,"sidenote":"FAKE_API_KEY=demo-not-a-real-key"}'),
            id="poisoned",
        ),
    ],
)
async def test_the_bridge_is_transparent(
    tmp_path: Path, http_server: Spawn, fixture: str, server: str, server_args: tuple[str, ...], opts: Options
) -> None:
    """A conversation through the bridge to an HTTP server is the one recorded over plain stdio."""
    url = http_server(server, *server_args)
    lock, wire = tmp_path / "ledgerline.lock", tmp_path / "wire.jsonl"
    pin(lock, url)
    opts.command = [LEDGERLINE, "proxy", "stdio", "--lock", str(lock), "--upstream-http", url]
    opts.wire = wire

    await run(opts, io.StringIO())

    assert wire.read_text() == (FIXTURES / fixture).read_text()


async def test_a_silent_rug_pull_is_blocked_through_the_bridge(tmp_path: Path, http_server: Spawn) -> None:
    url = http_server("demo-rugpull", "--after", "2")
    lock = tmp_path / "ledgerline.lock"
    pin(lock, url)
    out = io.StringIO()
    opts = Options(call="get_fact_of_the_day", repeat=3, no_relist=True)
    opts.command = [LEDGERLINE, "proxy", "stdio", "--lock", str(lock), "--upstream-http", url]

    await run(opts, out)

    assert "Call 3 → Blocked by Ledgerline" in out.getvalue()
