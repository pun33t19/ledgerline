"""`ledgerline approvals`: list, show, approve and deny from the terminal."""

from __future__ import annotations

import io
import secrets
from datetime import timedelta

import anyio
import pytest

from ledgerline.approval.store import Approval, MemoryApprovals, PostgresApprovals
from ledgerline.cli import build_parser, main, run_approvals

EVIDENCE = {"verdict": "needs_approval", "rules": ["secret-in-arguments"]}


def request(store: MemoryApprovals | PostgresApprovals, run_id: str = "run-cli") -> Approval:
    async def ask() -> Approval:
        try:
            return await store.request(
                kind="call",
                run_id=run_id,
                server="support-desk 1.0",
                tool="execute_sql",
                key=secrets.token_hex(32),
                evidence=EVIDENCE,
                expires_in=timedelta(minutes=15),
            )
        finally:
            if isinstance(store, PostgresApprovals):
                await store.aclose()

    return anyio.run(ask)


def approvals(store: MemoryApprovals, *argv: str) -> str:
    out = io.StringIO()
    assert run_approvals(build_parser().parse_args(["approvals", *argv]), out, store) == 0
    return out.getvalue()


def test_list_shows_what_waits() -> None:
    store = MemoryApprovals()
    assert approvals(store, "list") == "No requests waiting for a decision.\n"
    a = request(store)
    listed = approvals(store, "list")
    assert a.id in listed
    assert "execute_sql  run run-cli  pending, expires in 1" in listed  # 14 or 15 min


def test_show_prints_the_evidence() -> None:
    store = MemoryApprovals()
    a = request(store)
    shown = approvals(store, "show", a.id)
    assert "server     support-desk 1.0" in shown
    assert '"secret-in-arguments"' in shown


def test_approve_and_deny_record_who_and_why() -> None:
    store = MemoryApprovals()
    a, b = request(store), request(store)
    assert f"Approved {a.id} (execute_sql, run run-cli)" in approvals(
        store, "approve", a.id, "--reason", "ok"
    )
    assert f"Denied {b.id}" in approvals(store, "deny", b.id)
    decided = anyio.run(lambda: store.get(a.id))
    assert decided is not None
    assert decided.status == "approved"
    assert decided.reason == "ok"
    assert decided.decided_by is not None
    assert decided.decided_by.startswith("cli:")
    assert approvals(store, "list") == "No requests waiting for a decision.\n"
    assert "denied by cli:" in approvals(store, "list", "--all")


def test_mistakes_exit_2_with_a_reason(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LEDGERLINE_DATABASE_URL", raising=False)
    monkeypatch.delenv("LEDGERLINE_REVIEWER_DATABASE_URL", raising=False)
    assert main(["approvals", "list"]) == 2
    assert "give the ledger database" in caplog.text

    store = MemoryApprovals()
    args = build_parser().parse_args(["approvals", "approve", "ap-zzzzzzzz"])
    with pytest.raises(ValueError, match="No approval request ap-zzzzzzzz"):
        run_approvals(args, io.StringIO(), store)


def test_deciding_needs_the_reviewer_role(pg_app_url: str, pg_reviewer_url: str) -> None:
    a = request(PostgresApprovals(pg_app_url), run_id=f"run-{secrets.token_hex(4)}")
    as_proxy = build_parser().parse_args(["approvals", "approve", a.id, "--ledger", pg_app_url])
    with pytest.raises(ValueError, match="Connect as ledgerline_reviewer"):
        run_approvals(as_proxy, io.StringIO())

    out = io.StringIO()
    as_reviewer = build_parser().parse_args(["approvals", "approve", a.id, "--ledger", pg_reviewer_url])
    assert run_approvals(as_reviewer, out) == 0
    assert f"Approved {a.id}" in out.getvalue()
