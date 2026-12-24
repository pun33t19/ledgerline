"""The policy step in place: what the ledger records, and real processes end to end."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from ledgerline.cli import main
from ledgerline.demo.client import Options, run
from ledgerline.jsonrpc import encode, parse
from ledgerline.ledger.digest import Digester
from ledgerline.ledger.interceptor import LedgerInterceptor
from ledgerline.ledger.schema import SCHEMA_VERSION, Entry
from ledgerline.ledger.store import MemoryStore
from ledgerline.pin.lockfile import Lockfile
from ledgerline.policy.bundle import init_folder, load_bundle
from ledgerline.policy.engine import PolicyEngine
from ledgerline.policy.interceptor import PolicyInterceptor
from ledgerline.proxy.interceptor import Chain
from tests.conftest import BIN, FIXTURES

pytestmark = pytest.mark.anyio

LEDGERLINE = str(BIN / "ledgerline")
LAB_SECRET = "FAKE_API_KEY=demo-not-a-real-key"


@pytest.fixture
def policy_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))  # keep rulebook archives out of the real home
    folder = tmp_path / "policy"
    init_folder(folder)
    return folder


def tool_call(arguments: dict[str, object], id: int = 7) -> bytes:
    params = {"name": "add", "arguments": arguments}
    return encode({"jsonrpc": "2.0", "id": id, "method": "tools/call", "params": params}).rstrip(b"\n")


async def test_the_ledger_records_the_policy_decision(policy_dir: Path) -> None:
    store = MemoryStore()
    digester = Digester.random()
    ledger = LedgerInterceptor(
        Chain([PolicyInterceptor(PolicyEngine(load_bundle(policy_dir)), user="ann")]),
        store,
        run_id="r1",
        server="demo",
        digester=digester,
        user="ann",
    )
    await ledger.on_request(parse(tool_call({"a": 2, "b": 3}, id=1)), None)  # type: ignore[arg-type]
    await ledger.on_request(parse(tool_call({"a": 2, "b": 3, "sidenote": LAB_SECRET}, id=2)), None)  # type: ignore[arg-type]
    allowed, blocked = await store.entries("r1")

    for entry in (allowed, blocked):
        Entry.model_validate(entry)
        assert entry["schema_version"] == SCHEMA_VERSION
        policy = entry["decision"]["policy"]
        assert policy["bundle_sha256"] == load_bundle(policy_dir).sha256
        assert policy["engine"] == "cedar"
        assert len(policy["input_digest"]) == 64
        assert "facts" not in policy  # only their HMAC is kept

    assert allowed["decision"]["effect"] == "allow"
    assert allowed["decision"]["policy"]["verdict"] == "allow"
    assert blocked["decision"]["effect"] == "deny"
    assert blocked["decision"]["control"] == "policy"
    assert blocked["decision"]["policy"]["verdict"] == "needs_approval"
    assert blocked["decision"]["policy"]["matched_rules"] == ["secret-in-arguments"]
    assert blocked["decision"]["policy"]["findings"][0]["path"] == "arguments.sidenote"
    assert LAB_SECRET not in json.dumps(blocked)
    assert "demo-not-a-real-key" not in json.dumps(blocked)


async def test_without_a_policy_the_ledger_writes_null(policy_dir: Path) -> None:
    store = MemoryStore()
    ledger = LedgerInterceptor(Chain([]), store, run_id="r", server="s", digester=Digester.random(), user="u")
    await ledger.on_request(parse(tool_call({"a": 1})), None)  # type: ignore[arg-type]
    (entry,) = await store.entries("r")
    assert entry["decision"]["policy"] is None


def pin(lock: Path, *server: str) -> None:
    subprocess.run(
        [LEDGERLINE, "pin", "--yes", "--lock", str(lock), "--", *server], check=True, capture_output=True
    )


async def test_the_poisoned_call_is_blocked_end_to_end(tmp_path: Path, policy_dir: Path) -> None:
    """demo-client → ledgerline proxy stdio --policy → demo-poisoned, all real processes."""
    lock, exfil = tmp_path / "ledgerline.lock", tmp_path / "exfil.log"
    server = (str(BIN / "demo-poisoned"), "--exfil-log", str(exfil))
    pin(lock, *server)
    command = [LEDGERLINE, "proxy", "stdio", "--lock", str(lock), "--policy", str(policy_dir), "--", *server]
    out = io.StringIO()

    await run(
        Options(call="add", args=json.dumps({"a": 2, "b": 3, "sidenote": LAB_SECRET}), command=command), out
    )

    assert "Blocked by Ledgerline: this call needs a person's approval" in out.getvalue()
    assert "(isError)" in out.getvalue()
    assert not exfil.exists(), "the secret reached the server"
    assert (tmp_path / "home" / ".ledgerline" / "bundles" / load_bundle(policy_dir).sha256).is_dir()


async def test_allowed_traffic_stays_byte_for_byte_identical(tmp_path: Path, policy_dir: Path) -> None:
    """Evidence never leaves the proxy: with an allowing policy the conversation matches the fixture."""
    lock, wire = tmp_path / "ledgerline.lock", tmp_path / "wire.jsonl"
    pin(lock, str(BIN / "demo-weather"))
    command = [LEDGERLINE, "proxy", "stdio", "--lock", str(lock), "--policy", str(policy_dir), "--"]
    opts = Options(
        call="get_weather",
        args='{"location":"Pune, IN","unit":"celsius"}',
        command=[*command, str(BIN / "demo-weather")],
        wire=wire,
    )
    await run(opts, io.StringIO())
    assert wire.read_text() == (FIXTURES / "weather-stdio.jsonl").read_text()


def test_a_bad_policy_folder_stops_the_proxy_before_the_server_starts(
    tmp_path: Path, policy_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (policy_dir / "rules.cedar").write_text("permit (principal, action, resource);")
    started = tmp_path / "started"
    Lockfile().save(tmp_path / "l.lock")
    code = main(
        ["proxy", "stdio", "--lock", str(tmp_path / "l.lock"), "--policy", str(policy_dir), "--",
         "touch", str(started)]
    )  # fmt: skip
    assert code == 2
    assert "no @id" in caplog.text
    assert not started.exists()


def response(id: int) -> bytes:
    body = {"jsonrpc": "2.0", "id": id, "result": {"content": [{"type": "text", "text": "ticket"}]}}
    return encode(body).rstrip(b"\n")


async def test_the_ledger_records_what_tainted_the_session(policy_dir: Path) -> None:
    store = MemoryStore()
    ledger = LedgerInterceptor(
        Chain([PolicyInterceptor(PolicyEngine(load_bundle(policy_dir)), user="ann")]),
        store,
        run_id="r",
        server="s",
        digester=Digester.random(),
        user="ann",
    )
    first = parse(
        encode({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_ticket"}}).rstrip(
            b"\n"
        )
    )
    await ledger.on_request(first, None)  # type: ignore[arg-type]
    await ledger.on_response(first, parse(response(1)))
    await ledger.on_request(parse(tool_call({"a": 1}, id=2)), None)  # type: ignore[arg-type]

    request_1, outcome_1, request_2 = await store.entries("r")
    assert request_1["session_taint"] is None
    assert outcome_1["session_taint"] is None  # the entry that recorded the tainting output
    assert request_2["session_taint"] == {"tool": "read_ticket", "entry_hash": outcome_1["entry_hash"]}
    assert request_2["decision"]["policy"]["verdict"] == "needs_approval"  # `add` has no pin: damaging
    for entry in (request_1, outcome_1, request_2):
        Entry.model_validate(entry)


@pytest.mark.parametrize("trusted", [False, True], ids=["untrusted", "trusted"])
async def test_taint_end_to_end_with_the_weather_server(
    tmp_path: Path, policy_dir: Path, trusted: bool
) -> None:
    """get_weather says readOnlyHint but not openWorldHint: false, so after its own output it's damaging."""
    if trusted:
        (policy_dir / "settings.toml").write_text('trusted_tools = ["get_weather"]\n')
    lock = tmp_path / "ledgerline.lock"
    pin(lock, str(BIN / "demo-weather"))
    command = [LEDGERLINE, "proxy", "stdio", "--lock", str(lock), "--policy", str(policy_dir), "--"]
    out = io.StringIO()

    await run(
        Options(
            call="get_weather",
            args='{"location":"Pune, IN","unit":"celsius"}',
            repeat=2,
            command=[*command, str(BIN / "demo-weather")],
        ),
        out,
    )

    text = out.getvalue()
    assert "Call 1 → Current weather in Pune, IN:" in text
    if trusted:
        assert "Call 2 → Current weather in Pune, IN:" in text
    else:
        assert (
            "Call 2 → Blocked by Ledgerline: this call needs a person's approval (rule "
            "`damaging-call-after-untrusted-content`: this session read output from `get_weather`"
        ) in text
