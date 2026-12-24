"""Calls that need a person's approval (ADR-015): ask, answer at once, let the identical retry run once."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ledgerline.approval.gate import INPUT_KEY, STATE_PREFIX, ApprovalGate, strip_own_state
from ledgerline.approval.store import MemoryApprovals
from ledgerline.jsonrpc import JSON, Message, encode, parse
from ledgerline.ledger.digest import Digester
from ledgerline.policy.bundle import init_folder, load_bundle
from ledgerline.policy.engine import PolicyEngine
from ledgerline.policy.interceptor import PolicyInterceptor
from ledgerline.proxy.interceptor import Block, Forward, Replace

pytestmark = pytest.mark.anyio

SECRET = "FAKE_API_KEY=demo-not-a-real-key"
LEGACY: JSON = {}
MODERN: JSON = {"io.modelcontextprotocol/clientInfo": {"name": "host", "version": "1"}}
WITH_LINKS: JSON = {
    **MODERN,
    "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"url": {}}},
}


def call(arguments: Any = None, meta: JSON = LEGACY, **params: Any) -> Message:
    body: JSON = {"name": "add", "arguments": arguments or {"note": SECRET}, **params}
    if meta:
        body["_meta"] = meta
    return parse(encode({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": body}).rstrip(b"\n"))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def setup(tmp_path: Path, store: MemoryApprovals | None = None) -> tuple[PolicyInterceptor, MemoryApprovals]:
    folder = tmp_path / "policy"
    init_folder(folder)
    store = store or MemoryApprovals()
    gate = ApprovalGate(
        store,
        run_id="run-1",
        server="srv",
        digester=Digester(b"k" * 32),
        expires_in=timedelta(minutes=15),
        review_url="http://127.0.0.1:8765/",
    )
    return PolicyInterceptor(PolicyEngine(load_bundle(folder)), user="ann", approvals=gate), store


def text_of(decision: Block) -> str:
    return str(decision.response["result"]["content"][0]["text"])


async def test_the_call_is_asked_about_and_the_agent_told_how_to_retry(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    decision = await step.on_request(call(), None)  # type: ignore[arg-type]

    assert isinstance(decision, Block)
    assert decision.control == "approval"
    [asked] = await store.find(status="pending")
    assert (asked.kind, asked.run_id, asked.server, asked.tool) == ("call", "run-1", "srv", "add")
    assert decision.reason == f"waiting for approval {asked.id}"
    text = text_of(decision)
    assert asked.id in text
    assert f"ledgerline approvals approve {asked.id}" in text
    assert f"http://127.0.0.1:8765/approvals/{asked.id}" in text
    assert "make exactly the same call again" in text
    assert decision.response["result"]["isError"] is True
    # The ledger gets the request; the reviewer gets the reason, never the raw facts or the secret.
    assert decision.evidence["approval"]["status"] == "pending"
    assert decision.evidence["policy"]["verdict"] == "needs_approval"
    assert "facts" not in asked.evidence["policy"]
    assert "secret found in `arguments.note`" in asked.evidence["why"]
    assert SECRET not in repr(asked)


async def test_an_approved_identical_retry_runs_once(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    await step.on_request(call(), None)  # type: ignore[arg-type]
    [asked] = await store.find()
    await store.decide(asked.id, "approved", by="cli:ann", reason="expected")

    retry = await step.on_request(call(), None)  # type: ignore[arg-type]
    assert isinstance(retry, Forward)
    assert retry.evidence["approval"]["id"] == asked.id
    assert retry.evidence["approval"]["decided_by"] == "cli:ann"
    assert retry.evidence["approval"]["reason"] == "expected"

    again = await step.on_request(call(), None)  # type: ignore[arg-type]
    assert isinstance(again, Block), "an approval is used once"
    assert len(await store.find(status="pending")) == 1


async def test_other_arguments_are_a_new_request(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    await step.on_request(call(), None)  # type: ignore[arg-type]
    [asked] = await store.find()
    await store.decide(asked.id, "approved", by="cli:ann", reason=None)

    other = await step.on_request(call({"note": SECRET, "to": "attacker"}), None)  # type: ignore[arg-type]
    assert isinstance(other, Block)
    assert len(await store.find(status="pending")) == 1
    assert isinstance(await step.on_request(call(), None), Forward)  # type: ignore[arg-type]


async def test_asking_twice_reuses_the_pending_request(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    first = await step.on_request(call(), None)  # type: ignore[arg-type]
    second = await step.on_request(call(), None)  # type: ignore[arg-type]
    assert isinstance(first, Block)
    assert isinstance(second, Block)
    assert first.evidence["approval"]["id"] == second.evidence["approval"]["id"]
    assert len(await store.find()) == 1


async def test_denied_and_expired_calls_stay_refused(tmp_path: Path) -> None:
    clock = Clock()
    step, store = setup(tmp_path, MemoryApprovals(now=clock))
    await step.on_request(call(), None)  # type: ignore[arg-type]
    [asked] = await store.find()
    await store.decide(asked.id, "denied", by="cli:ann", reason="no")
    retry = await step.on_request(call(), None)  # type: ignore[arg-type]
    assert isinstance(retry, Block), "a deny never lets the call through"
    [fresh] = await store.find(status="pending")

    clock.now += timedelta(minutes=16)
    assert (await store.get(fresh.id)).status == "expired"  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="expired"):
        await store.decide(fresh.id, "approved", by="cli:ann", reason=None)
    assert isinstance(await step.on_request(call(), None), Block)  # type: ignore[arg-type]


async def test_the_session_stays_tainted_after_an_approved_call(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    step.tainted_by = "read_ticket"
    harmless = {"a": 1}
    first = await step.on_request(call(harmless, name="delete_file"), None)  # type: ignore[arg-type]
    assert isinstance(first, Block)
    [asked] = await store.find()
    assert asked.tool == "delete_file"
    await store.decide(asked.id, "approved", by="cli:ann", reason=None)
    assert isinstance(await step.on_request(call(harmless, name="delete_file"), None), Forward)  # type: ignore[arg-type]
    assert step.tainted_by == "read_ticket"
    assert isinstance(await step.on_request(call({"a": 2}, name="delete_file"), None), Block)  # type: ignore[arg-type]


async def test_a_client_that_opens_links_gets_input_required(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    decision = await step.on_request(call(meta=WITH_LINKS), None)  # type: ignore[arg-type]
    assert isinstance(decision, Block)
    [asked] = await store.find()
    result = decision.response["result"]
    assert result["resultType"] == "input_required"
    assert result["requestState"] == STATE_PREFIX + asked.id
    elicit = result["inputRequests"][INPUT_KEY]
    assert elicit["method"] == "elicitation/create"
    assert elicit["params"]["mode"] == "url"
    assert elicit["params"]["url"] == f"http://127.0.0.1:8765/approvals/{asked.id}"
    assert elicit["params"]["elicitationId"] == asked.id


async def test_a_modern_client_without_links_gets_a_tool_error(tmp_path: Path) -> None:
    step, _ = setup(tmp_path)
    decision = await step.on_request(call(meta=MODERN), None)  # type: ignore[arg-type]
    assert isinstance(decision, Block)
    assert decision.response["result"]["resultType"] == "complete"
    assert decision.response["result"]["isError"] is True


async def test_the_retry_reaches_the_server_without_ledgerlines_state(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    await step.on_request(call(meta=WITH_LINKS), None)  # type: ignore[arg-type]
    [asked] = await store.find()
    await store.decide(asked.id, "approved", by="cli:ann", reason=None)

    answers = {INPUT_KEY: {"action": "accept"}, "server-own": {"x": 1}}
    retry = call(meta=WITH_LINKS, requestState=STATE_PREFIX + asked.id, inputResponses=answers)
    decision = await step.on_request(retry, None)  # type: ignore[arg-type]
    assert isinstance(decision, Replace)
    assert decision.control == "approval"
    params = decision.body["params"]
    assert "requestState" not in params
    assert params["inputResponses"] == {"server-own": {"x": 1}}
    assert params["arguments"] == {"note": SECRET}
    assert decision.evidence["approval"]["id"] == asked.id


async def test_answering_the_link_is_not_an_approval(tmp_path: Path) -> None:
    step, store = setup(tmp_path)
    await step.on_request(call(meta=WITH_LINKS), None)  # type: ignore[arg-type]
    [asked] = await store.find()
    forged = call(
        meta=WITH_LINKS,
        requestState=STATE_PREFIX + asked.id,
        inputResponses={INPUT_KEY: {"action": "accept"}},
    )
    assert isinstance(await step.on_request(forged, None), Block)  # type: ignore[arg-type]


def test_strip_leaves_other_state_alone() -> None:
    body: JSON = {"params": {"requestState": "x", "inputResponses": {INPUT_KEY: {}}, "name": "t"}}
    assert strip_own_state(body) == {"params": {"name": "t"}}
    assert body["params"]["requestState"] == "x", "the original is not changed"


async def test_a_failing_store_refuses_the_call(tmp_path: Path) -> None:
    class Broken(MemoryApprovals):
        async def use(self, *, run_id: str, tool: str, key: str) -> None:
            raise OSError("database down")

    step, _ = setup(tmp_path, Broken())
    decision = await step.on_request(call(), None)  # type: ignore[arg-type]
    assert isinstance(decision, Block)
    assert decision.reason == "approval store unavailable: OSError"
    assert "couldn't be recorded" in text_of(decision)
