"""The real proxy with a Postgres ledger: a new tool and a held call, each approved by the reviewer role."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from ledgerline.approval.store import PostgresApprovals
from ledgerline.demo.client import Options, run
from ledgerline.policy.bundle import init_folder
from tests.conftest import BIN
from tests.ledger.test_proxy_ledger import LEDGERLINE, entries, verify

pytestmark = pytest.mark.anyio

SECRET = "FAKE_API_KEY=demo-not-a-real-key"


async def decide_all(url: str, status: str, decision: str) -> list[str]:
    store = PostgresApprovals(url)
    try:
        ids = [a.id for a in await store.find(status=status)]  # type: ignore[arg-type]
        for approval_id in ids:
            await store.decide(approval_id, decision, by="cli:reviewer", reason="test")  # type: ignore[arg-type]
        return ids
    finally:
        await store.aclose()


async def test_a_new_tool_then_a_held_call_each_wait_for_a_person(
    tmp_path: Path, pg_app_url: str, pg_reviewer_url: str
) -> None:
    init_folder(tmp_path / "policy")
    command = [
        LEDGERLINE, "proxy", "stdio", "--lock", str(tmp_path / "missing.lock"),
        "--policy", str(tmp_path / "policy"), "--ledger", pg_app_url, "--run-id", "approvals-1",
        "--digest-key", str(tmp_path / "digest.key"), "--", str(BIN / "demo-weather"),
    ]  # fmt: skip
    secret_args = json.dumps({"location": f"Pune {SECRET}", "unit": "celsius"})

    async def call(args: str) -> str:
        out = io.StringIO()
        await run(Options(call="get_weather", args=args, command=command), out)
        return out.getvalue()

    # No lock file: the tool is hidden and becomes a request for a person.
    first = await call('{"location":"Pune","unit":"celsius"}')
    assert "waits for a person's approval" in first
    [tool_request] = await decide_all(pg_reviewer_url, "pending", "approved")
    assert tool_request in first

    # The approved tool works; a call carrying a secret is held for a person in turn.
    held = await call(secret_args)
    [call_request] = await decide_all(pg_reviewer_url, "pending", "approved")
    assert call_request in held
    assert "make exactly the same call again" in held

    # The identical retry runs once, and the ledger says who approved it.
    ran = await call(secret_args)
    assert "needs a person's approval" not in ran
    recorded = [e for e in await entries(pg_app_url, "approvals-1") if e["kind"] == "request"]
    decisions = [e["decision"] for e in recorded]
    assert [d["effect"] for d in decisions] == ["deny", "deny", "allow"]  # type: ignore[index]
    assert decisions[0]["approval"]["id"] == tool_request  # type: ignore[index]
    held_record = decisions[1]["approval"]  # type: ignore[index]
    assert (held_record["id"], held_record["status"]) == (call_request, "pending")
    approved = decisions[2]["approval"]  # type: ignore[index]
    assert (approved["id"], approved["status"], approved["decided_by"]) == (
        call_request,
        "approved",
        "cli:reviewer",
    )
    assert all(e["schema_version"] == "0.4" for e in recorded)
    assert verify(pg_app_url, "approvals-1").returncode == 0

    # Used once: the same call again waits for a new approval.
    again = await call(secret_args)
    assert "needs a person's approval" in again
    assert call_request not in again
