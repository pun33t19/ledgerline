"""The stdio-to-HTTP bridge: ``ledgerline proxy stdio --upstream-http URL`` (Phase 5b, ADR-010).

The host launches Ledgerline as if it were a local server; Ledgerline talks
Streamable HTTP to the remote one::

    host ──stdin──► ledgerline ──POST /mcp──► remote server
    host ◄─stdout── ledgerline ◄─JSON / SSE── remote server

Every message goes through the same interceptor chain as ``proxy stdio``
(pins, policy, the ledger). Unless an interceptor changes or blocks a message,
the bytes the remote server sent are what the host receives.

The bridge keeps the HTTP session details the host can't: the session id the
server hands out (``Mcp-Session-Id``), the negotiated protocol version, and the
routing headers (``Mcp-Method``, ``Mcp-Name``) that 2026-07-28 servers expect
to match the body. Static credentials (an API key) are added to every request
from a header file or an environment variable, never from the command line.
Sign-in (OAuth) arrives in a later slice as an ``auth`` hook on the HTTP client.

Ordering: client messages are sent upstream one at a time, in the order the
host wrote them, and the next one waits until the previous reply's headers have
arrived (so a new session id is known before it is needed). Each reply's body
is then relayed in the background, so a long-running call doesn't hold up the
messages behind it, including the host's answers to the server's own requests.
"""

from __future__ import annotations

import itertools
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path

import anyio
import anyio.abc
import httpx2
from mcp.client.auth.exceptions import OAuthFlowError
from mcp.shared.inbound import NAME_BEARING_METHODS, encode_header_value

from ledgerline.auth.oauth import not_signed_in
from ledgerline.jsonrpc import (
    INTERNAL_ERROR,
    INVALID_REQUEST,
    JSON,
    Kind,
    Message,
    ParseError,
    encode,
    error_response,
    parse,
    tool_error_result,
)
from ledgerline.proxy.events import CONTROL_PARSING, NO_EVENTS, Action, ProxyEvents
from ledgerline.proxy.interceptor import Block, Interceptor, Replace, UpstreamError
from ledgerline.proxy.sse import event_data, split_events
from ledgerline.proxy.stdio import Line, OversizedLine

log = logging.getLogger("ledgerline.bridge")

SendBytes = Callable[[bytes], Awaitable[None]]

# Connecting and each read must make progress; a streamed reply may stay open as long as the call runs.
UPSTREAM_TIMEOUT = httpx2.Timeout(30.0, read=None)
# How long the proxy waits for the server to answer a request of its own (e.g. the pin re-check).
CHECK_TIMEOUT_SECONDS = 30.0
# After the host hangs up, how long replies still in flight may take to finish.
SHUTDOWN_GRACE_SECONDS = 5.0

ENVELOPE_VERSION = "io.modelcontextprotocol/protocolVersion"

# Headers the bridge sets itself; a static header with one of these names is refused.
RESERVED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "content-type",
        "accept",
        "accept-encoding",
        "connection",
        "transfer-encoding",
        "mcp-session-id",
        "mcp-protocol-version",
        "mcp-method",
        "mcp-name",
    }
)


class HeaderError(ValueError):
    """A static header that can't be used (bad name, reserved name, missing value)."""


_TOKEN = frozenset("!#$%&'*+-.^_`|~0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _checked(name: str, value: str, where: str) -> tuple[str, str]:
    name = name.strip()
    if not name or not set(name) <= _TOKEN:
        raise HeaderError(f"{where}: {name!r} is not a valid header name")
    if name.lower() in RESERVED_HEADERS:
        raise HeaderError(f"{where}: Ledgerline sets {name} itself")
    value = value.strip()
    if not value or any(c in value for c in "\r\n\0"):
        raise HeaderError(f"{where}: the value of {name} is empty or contains a line break")
    return name, value


def read_header_file(path: Path) -> dict[str, str]:
    """``Name: value`` lines (``#`` comments and blank lines ignored). Values are never logged."""
    try:
        text = path.read_text(encoding="utf-8")
        mode = path.stat().st_mode
    except OSError as e:
        raise HeaderError(f"can't read {path}: {e.strerror}") from None
    if mode & 0o077:
        log.warning("%s can be read by other users; it holds credentials (chmod 600 %s)", path, path)
    headers: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, sep, value = line.partition(":")
        if not sep:
            raise HeaderError(f"{path}:{number}: expected 'Name: value'")
        key, val = _checked(name, value, f"{path}:{number}")
        headers[key] = val
    return headers


def header_from_env(spec: str, environ: Mapping[str, str]) -> tuple[str, str]:
    """``NAME=VAR``: header NAME gets the value of environment variable VAR."""
    name, sep, var = spec.partition("=")
    if not sep or not var:
        raise HeaderError(f"--header-env {spec!r}: expected NAME=VARIABLE")
    value = environ.get(var)
    if not value:
        raise HeaderError(f"--header-env {name}: ${var} is not set")
    return _checked(name, value, f"--header-env {name}")


def _protocol_version(message: Message) -> str | None:
    """The protocol version a 2026-07-28 message names in its envelope, if any."""
    meta = message.params.get("_meta")
    value = meta.get(ENVELOPE_VERSION) if isinstance(meta, dict) else None
    return value if isinstance(value, str) else None


async def _messages_in(response: httpx2.Response) -> AsyncIterator[tuple[Message | None, bytes]]:
    """Every JSON-RPC message in a reply, plain JSON or SSE, with the exact bytes it arrived as."""
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        async for event in split_events(response.aiter_bytes()):
            data = event_data(event)
            if data is None:
                continue
            try:
                yield parse(data), data
            except ParseError as e:
                log.error("dropping unreadable message from the server: %s", e)
                yield None, data
        return
    body = (await response.aread()).strip()
    if not body:
        return
    try:
        yield parse(body), body
    except ParseError as e:
        log.error("dropping unreadable message from the server: %s", e)
        yield None, body


class _Session:
    """What the bridge remembers about the HTTP session on the host's behalf."""

    def __init__(self, static_headers: Mapping[str, str]) -> None:
        self.static = dict(static_headers)
        self.id: str | None = None
        self.version: str | None = None  # negotiated by `initialize` (legacy protocol)

    def headers(self, message: Message | None = None, *, method: str | None = None) -> dict[str, str]:
        out = {
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "accept-encoding": "identity",  # the bridge reads every body, so ask for it uncompressed
            **self.static,
        }
        if self.id:
            out["mcp-session-id"] = self.id
        version = (_protocol_version(message) if message else None) or self.version
        if version:
            out["mcp-protocol-version"] = version
        method = method or (message.method if message else None)
        if method:
            out["mcp-method"] = method
            key = NAME_BEARING_METHODS.get(method)
            value = message.params.get(key) if message and key else None
            if value is not None:
                out["mcp-name"] = encode_header_value(str(value))
        return out

    def learn(self, response: httpx2.Response) -> None:
        if session_id := response.headers.get("mcp-session-id"):
            self.id = session_id


class _BridgeUpstream:
    """The proxy's own requests to the remote server (e.g. the pin check's ``tools/list``)."""

    def __init__(self, client: httpx2.AsyncClient, url: str, session: _Session, timeout: float) -> None:
        self._client = client
        self._url = url
        self._session = session
        self._timeout = timeout
        self._prefix = f"ledgerline-{secrets.token_hex(4)}-"
        self._counter = itertools.count(1)

    async def request(self, method: str, params: JSON, *, like: Message) -> JSON:
        request_id = f"{self._prefix}{next(self._counter)}"
        body = encode({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        headers = self._session.headers(parse(body.rstrip(b"\n")))
        if "mcp-protocol-version" not in headers and (version := _protocol_version(like)):
            headers["mcp-protocol-version"] = version
        try:
            with anyio.fail_after(self._timeout):
                async with self._client.stream("POST", self._url, headers=headers, content=body) as response:
                    if response.status_code == 401:
                        raise UpstreamError(not_signed_in(self._url))
                    if response.status_code >= 400:
                        raise UpstreamError(f"{method}: upstream HTTP {response.status_code}")
                    async for message, _raw in _messages_in(response):
                        if message and message.kind is Kind.RESPONSE and message.id == request_id:
                            if message.result is None:
                                raise UpstreamError(f"{method} failed: {message.body.get('error')}")
                            return message.result
        except TimeoutError:
            raise UpstreamError(f"no answer to {method} within {self._timeout:g}s") from None
        except OAuthFlowError:
            raise UpstreamError(not_signed_in(self._url)) from None
        except (httpx2.HTTPError, ParseError) as e:
            raise UpstreamError(f"{method}: {e}") from e
        raise UpstreamError(f"{method}: no response from upstream")


class BridgeProxy:
    def __init__(
        self,
        upstream_url: str,
        chain: Interceptor,
        *,
        headers: Mapping[str, str] | None = None,
        events: ProxyEvents = NO_EVENTS,
        strict_parsing: bool = True,
        check_timeout: float = CHECK_TIMEOUT_SECONDS,
        transport: httpx2.AsyncBaseTransport | None = None,
        auth: httpx2.Auth | None = None,
    ) -> None:
        self.upstream_url = upstream_url
        self.chain = chain
        self.events = events
        self.strict_parsing = strict_parsing
        self.check_timeout = check_timeout
        self._transport = transport  # tests pass a mock; normally the network
        self._auth = auth
        self._session = _Session(headers or {})
        self._in_flight: set[anyio.Event] = set()  # one per reply still being relayed

    async def run(self, client_lines: AsyncIterator[Line], send_to_client: SendBytes) -> int:
        """Relay until the host hangs up. Returns 0."""
        lock = anyio.Lock()

        async def to_client(data: bytes) -> None:
            async with lock:
                await send_to_client(data)

        async with httpx2.AsyncClient(
            timeout=UPSTREAM_TIMEOUT, transport=self._transport, auth=self._auth
        ) as client:
            upstream = _BridgeUpstream(client, self.upstream_url, self._session, self.check_timeout)
            async with anyio.create_task_group() as replies:
                await self._read_client(client_lines, client, upstream, replies, to_client)
                # The host hung up: let replies in flight finish, briefly.
                with anyio.move_on_after(SHUTDOWN_GRACE_SECONDS):
                    for done in list(self._in_flight):
                        await done.wait()
                replies.cancel_scope.cancel()
            await self._end_session(client)
        return 0

    async def _read_client(
        self,
        client_lines: AsyncIterator[Line],
        client: httpx2.AsyncClient,
        upstream: _BridgeUpstream,
        replies: anyio.abc.TaskGroup,
        to_client: SendBytes,
    ) -> None:
        events = self.events
        async for line in client_lines:
            if isinstance(line, OversizedLine):
                events.message("client→proxy", None, b"")
                events.decision("rejected", CONTROL_PARSING, "message too large", None)
                await self._reply(to_client, error_response(None, INVALID_REQUEST, "message too large"))
                continue
            try:
                message = parse(line.rstrip(b"\r\n"), strict=self.strict_parsing)
            except ParseError as e:
                # Never forward something we couldn't read: the server might read it differently.
                events.message("client→proxy", None, line)
                events.decision("rejected", CONTROL_PARSING, str(e), None)
                await self._reply(to_client, error_response(None, e.code, str(e)))
                continue

            events.message("client→proxy", message, line)
            self.chain.observe("client→server", message)
            body = line.rstrip(b"\r\n")
            if message.kind is Kind.REQUEST:
                decision = await self.chain.on_request(message, upstream)
                if isinstance(decision, Block):
                    events.decision("blocked", decision.control, decision.reason, message)
                    await self._reply(to_client, decision.response)
                    continue
                if isinstance(decision, Replace):
                    events.decision("replaced", decision.control, decision.reason, message)
                    body = encode(decision.body).rstrip(b"\n")
                    message = parse(body)

            events.message("proxy→server", message, body)
            response = await self._send(client, message, body)
            if isinstance(response, str):  # it never reached the server; the text says why
                if message.kind is Kind.REQUEST:
                    await self._reply(to_client, _refusal(message, response))
                continue
            request = message if message.kind is Kind.REQUEST else None
            if message.method == "initialize":
                # The negotiated version (and session) must be known before the host's next message goes out.
                await self._relay(response, request, to_client)
            else:
                done = anyio.Event()
                self._in_flight.add(done)

                async def relay(
                    r: httpx2.Response = response, q: Message | None = request, d: anyio.Event = done
                ) -> None:
                    try:
                        await self._relay(r, q, to_client)
                    finally:
                        self._in_flight.discard(d)
                        d.set()

                replies.start_soon(relay)

    async def _send(self, client: httpx2.AsyncClient, message: Message, body: bytes) -> httpx2.Response | str:
        """POST one message; returns once the reply's headers are in, or why it couldn't be sent."""
        request = client.build_request(
            "POST", self.upstream_url, headers=self._session.headers(message), content=body
        )
        try:
            response = await client.send(request, stream=True)
        except OAuthFlowError:
            # The saved sign-in can't be used or renewed. The bridge never signs in by itself.
            return not_signed_in(self.upstream_url)
        except httpx2.HTTPError as e:
            log.error("could not reach %s: %s", self.upstream_url, type(e).__name__)
            return "the remote server is unreachable"
        self._session.learn(response)
        return response

    async def _relay(self, response: httpx2.Response, request: Message | None, to_client: SendBytes) -> None:
        """Pass one reply to the host: the answer to ``request`` via the chain, anything else as it came."""
        answered = False
        try:
            if response.status_code == 401:  # the server wants a sign-in we don't have
                await response.aread()
                if request is not None:
                    answered = True
                    await self._reply(to_client, _refusal(request, not_signed_in(self.upstream_url)))
                return
            if response.status_code >= 400 and not response.headers.get("content-type", "").startswith(
                ("application/json", "text/event-stream")
            ):
                await response.aread()
                if request is not None:
                    await self._reply(
                        to_client,
                        error_response(
                            request.id,
                            INTERNAL_ERROR,
                            f"the remote server answered HTTP {response.status_code}",
                        ),
                    )
                return
            async for message, raw in _messages_in(response):
                if message is None:
                    continue
                if (
                    request is not None
                    and message.kind is Kind.RESPONSE
                    and message.id == request.id
                    and not answered
                ):
                    answered = True
                    await self._answer(request, message, raw, to_client)
                    continue
                self.chain.observe("server→client", message)
                self.events.message("server→proxy", message, raw)
                self.events.message("proxy→client", message, raw)
                await to_client(raw + b"\n")
        except httpx2.HTTPError as e:
            log.error("lost the reply from %s: %s", self.upstream_url, type(e).__name__)
        finally:
            await response.aclose()
        if request is not None and not answered:
            await self._reply(
                to_client, error_response(request.id, INTERNAL_ERROR, "the remote server sent no answer")
            )

    async def _answer(self, request: Message, response: Message, raw: bytes, to_client: SendBytes) -> None:
        if request.method == "initialize" and response.result is not None:
            version = response.result.get("protocolVersion")
            if isinstance(version, str):
                self._session.version = version
        self.chain.observe("server→client", response)
        self.events.message("server→proxy", response, raw)
        line = raw + b"\n"
        outgoing = response
        decision = await self.chain.on_response(request, response)
        if isinstance(decision, Replace | Block):
            action: Action = "replaced" if isinstance(decision, Replace) else "blocked"
            self.events.decision(action, decision.control, decision.reason, response)
            line = encode(decision.body if isinstance(decision, Replace) else decision.response)
            outgoing = parse(line.rstrip(b"\n"))
            self.chain.observe("proxy→client", outgoing)
        self.events.message("proxy→client", outgoing, line)
        await to_client(line)

    async def _end_session(self, client: httpx2.AsyncClient) -> None:
        """Tell a stateful server the session is over (best effort)."""
        if not self._session.id:
            return
        headers = {k: v for k, v in self._session.headers().items() if k != "content-type"}
        try:
            with anyio.move_on_after(SHUTDOWN_GRACE_SECONDS):
                await client.delete(self.upstream_url, headers=headers)
        except httpx2.HTTPError:
            pass

    async def _reply(self, to_client: SendBytes, body: JSON) -> None:
        data = encode(body)
        message = parse(data.rstrip(b"\n"))
        self.chain.observe("proxy→client", message)
        self.events.message("proxy→client", message, data)
        await to_client(data)


def _refusal(request: Message, text: str) -> JSON:
    """A tool call gets a tool error the model reads and passes on; anything else a protocol error."""
    if request.method == "tools/call":
        return tool_error_result(request, f"Ledgerline: {text}")
    return error_response(request.id, INTERNAL_ERROR, text)
