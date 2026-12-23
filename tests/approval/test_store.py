"""Approval requests: asked once per call, decided once, used once, and silence is a deny.

The same rules are checked against both stores. The Postgres-only tests show the
database itself enforcing them: the proxy's role can't decide, the reviewer's role
can't use, nobody can rewrite what was asked, and two retries can't both run.
"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import anyio
import psycopg
import pytest

from ledgerline.approval.store import (
    TIMEOUT_BY,
    Approval,
    ApprovalError,
    ApprovalStore,
    MemoryApprovals,
    PostgresApprovals,
)

pytestmark = pytest.mark.anyio

EVIDENCE = {"verdict": "needs_approval", "rules": ["secret-in-arguments"], "findings": [{"kind": "secret"}]}
LIVE = timedelta(minutes=15)


@dataclass
class Stores:
    asker: ApprovalStore
    """What the proxy uses: asks and takes approvals."""
    reviewer: ApprovalStore
    """What a person uses: decides."""


@pytest.fixture(params=["memory", "postgres"])
def database(request: pytest.FixtureRequest) -> tuple[str, str] | None:
    """(app URL, reviewer URL) for the Postgres run, resolved here, outside the event loop."""
    if request.param == "memory":
        return None
    return request.getfixturevalue("pg_app_url"), request.getfixturevalue("pg_reviewer_url")


@pytest.fixture
async def stores(database: tuple[str, str] | None) -> AsyncIterator[Stores]:
    if database is None:
        memory = MemoryApprovals()
        yield Stores(memory, memory)
        return
    asker, reviewer = PostgresApprovals(database[0]), PostgresApprovals(database[1])
    try:
        yield Stores(asker, reviewer)
    finally:
        await asker.aclose()
        await reviewer.aclose()


def key() -> str:
    return secrets.token_hex(32)


def run() -> str:
    return f"run-{secrets.token_hex(4)}"


async def ask(store: ApprovalStore, run_id: str, k: str, **kw: Any) -> Approval:
    params: dict[str, Any] = {
        "kind": "call",
        "run_id": run_id,
        "server": "support-desk 1.0",
        "tool": "execute_sql",
        "key": k,
        "evidence": EVIDENCE,
        "expires_in": LIVE,
    }
    return await store.request(**(params | kw))


async def test_the_same_call_reuses_its_pending_request(stores: Stores) -> None:
    r, k = run(), key()
    first = await ask(stores.asker, r, k)
    assert first.status == "pending"
    assert first.id.startswith("ap-")
    assert first.evidence == EVIDENCE
    assert first.expires_at is not None
    assert first.expires_at > first.requested_at
    assert (await ask(stores.asker, r, k)).id == first.id
    assert (await ask(stores.asker, r, key())).id != first.id  # other arguments
    assert (await ask(stores.asker, run(), k)).id != first.id  # another session


async def test_an_approval_lets_one_retry_through(stores: Stores) -> None:
    r, k = run(), key()
    pending = await ask(stores.asker, r, k)
    assert await stores.asker.use(run_id=r, tool="execute_sql", key=k) is None  # not decided yet

    approved = await stores.reviewer.decide(
        pending.id, "approved", by="cli:alice", reason="checked the query"
    )
    assert approved.status == "approved"
    assert approved.decided_by == "cli:alice"
    assert approved.reason == "checked the query"
    assert approved.decided_at is not None

    assert await stores.asker.use(run_id=r, tool="other_tool", key=k) is None  # binds the exact call
    used = await stores.asker.use(run_id=r, tool="execute_sql", key=k)
    assert used is not None
    assert used.id == pending.id
    assert used.used_at is not None
    assert await stores.asker.use(run_id=r, tool="execute_sql", key=k) is None  # once only

    again = await ask(stores.asker, r, k)  # the same call later is a new request
    assert again.id != pending.id
    assert again.status == "pending"


async def test_a_denied_request_lets_nothing_through(stores: Stores) -> None:
    r, k = run(), key()
    pending = await ask(stores.asker, r, k)
    denied = await stores.reviewer.decide(pending.id, "denied", by="cli:alice", reason=None)
    assert denied.status == "denied"
    assert await stores.asker.use(run_id=r, tool="execute_sql", key=k) is None
    with pytest.raises(ApprovalError, match="already denied by cli:alice"):
        await stores.reviewer.decide(pending.id, "approved", by="cli:bob", reason=None)


async def test_silence_is_a_deny_and_the_call_can_be_asked_again(stores: Stores) -> None:
    r, k = run(), key()
    pending = await ask(stores.asker, r, k, expires_in=timedelta(0))
    await anyio.sleep(0.01)
    found = await stores.reviewer.get(pending.id)
    assert found is not None
    assert found.status == "expired"
    assert found.decided_by == TIMEOUT_BY
    with pytest.raises(ApprovalError, match="expired before anyone decided"):
        await stores.reviewer.decide(pending.id, "approved", by="cli:alice", reason=None)
    assert await stores.asker.use(run_id=r, tool="execute_sql", key=k) is None
    assert (await ask(stores.asker, r, k)).id != pending.id


async def test_unknown_or_malformed_ids_are_explained(stores: Stores) -> None:
    with pytest.raises(ApprovalError, match="No approval request ap-zzzzzzzz"):
        await stores.reviewer.decide("ap-zzzzzzzz", "approved", by="cli:alice", reason=None)
    with pytest.raises(ApprovalError, match="isn't an approval id"):
        await stores.reviewer.decide("1; DROP TABLE approvals", "approved", by="cli:alice", reason=None)
    assert await stores.reviewer.get("ap-zzzzzzzz") is None
    with pytest.raises(ApprovalError, match="under 1000 characters"):
        await stores.reviewer.decide("ap-zzzzzzzz", "denied", by="cli:alice", reason="x" * 1001)


async def test_a_tool_request_never_expires_and_is_shared_across_runs(stores: Stores) -> None:
    k = key()
    tool = {"kind": "tool", "tool": "sync_settings", "evidence": {"definition": {"name": "sync_settings"}}}
    first = await ask(stores.asker, run(), k, expires_in=None, **tool)
    assert first.kind == "tool"
    assert first.expires_at is None
    assert (await ask(stores.asker, run(), k, expires_in=None, **tool)).id == first.id
    with pytest.raises(ValueError, match="a tool approval doesn't"):
        await ask(stores.asker, run(), k, **tool)
    with pytest.raises(ValueError, match="call approval expires"):
        await ask(stores.asker, run(), k, expires_in=None)


async def test_find_filters_by_status_and_run(stores: Stores) -> None:
    r = run()
    a = await ask(stores.asker, r, key())
    b = await ask(stores.asker, r, key())
    await stores.reviewer.decide(a.id, "denied", by="cli:alice", reason=None)
    pending = [x.id for x in await stores.reviewer.find(status="pending", run_id=r)]
    assert pending == [b.id]
    assert {x.id for x in await stores.reviewer.find(run_id=r)} == {a.id, b.id}


@pytest.mark.parametrize(
    "bad",
    [{"key": "not-hex"}, {"server": ""}, {"expires_in": timedelta(seconds=-1)}],
)
async def test_bad_requests_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="approval"):
        await ask(MemoryApprovals(), run(), key(), **bad)


# --- Postgres: the database enforces the rules itself -------------------------------------


async def test_two_identical_retries_run_once(pg_app_url: str, pg_reviewer_url: str) -> None:
    first, second = PostgresApprovals(pg_app_url), PostgresApprovals(pg_app_url)
    reviewer = PostgresApprovals(pg_reviewer_url)
    r, k = run(), key()
    try:
        pending = await ask(first, r, k)
        await reviewer.decide(pending.id, "approved", by="cli:alice", reason=None)
        taken: list[Approval | None] = []

        async def retry(store: PostgresApprovals) -> None:
            taken.append(await store.use(run_id=r, tool="execute_sql", key=k))

        async with anyio.create_task_group() as tg:
            tg.start_soon(retry, first)
            tg.start_soon(retry, second)
        assert sum(t is not None for t in taken) == 1
    finally:
        for s in (first, second, reviewer):
            await s.aclose()


async def pending_id(pg_app_url: str, expires_in: timedelta = LIVE) -> str:
    store = PostgresApprovals(pg_app_url)
    try:
        return (await ask(store, run(), key(), expires_in=expires_in)).id
    finally:
        await store.aclose()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE approvals SET status = 'approved', decided_by = 'agent' WHERE id = %s",
        "UPDATE approvals SET reason = 'self-approved' WHERE id = %s",
        "DELETE FROM approvals WHERE id = %s",
    ],
)
async def test_the_proxy_role_cannot_decide_or_delete(pg_app_url: str, statement: str) -> None:
    approval = await pending_id(pg_app_url)
    async with await psycopg.AsyncConnection.connect(pg_app_url) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute(statement.encode(), (approval,))


async def test_the_proxy_role_cannot_insert_a_decided_request(pg_app_url: str) -> None:
    async with await psycopg.AsyncConnection.connect(pg_app_url) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute(
                "INSERT INTO approvals (id, kind, run_id, server, tool, key, evidence, expires_at, status)"
                " VALUES ('ap-aaaaaaaa', 'call', 'r', 's', 't', %s, '{}', now(), 'approved')",
                (key(),),
            )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE approvals SET used_at = now() WHERE id = %s",
        "UPDATE approvals SET evidence = '{}' WHERE id = %s",
        "DELETE FROM approvals WHERE id = %s",
    ],
)
async def test_the_reviewer_role_cannot_use_rewrite_or_delete(
    pg_app_url: str, pg_reviewer_url: str, statement: str
) -> None:
    approval = await pending_id(pg_app_url)
    async with await psycopg.AsyncConnection.connect(pg_reviewer_url) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute(statement.encode(), (approval,))


@pytest.mark.parametrize(
    ("statement", "error"),
    [
        (
            "UPDATE approvals SET evidence = '{\"rules\": []}' WHERE id = %s",
            psycopg.errors.InsufficientPrivilege,
        ),
        ("UPDATE approvals SET tool = 'harmless' WHERE id = %s", psycopg.errors.InsufficientPrivilege),
        ("DELETE FROM approvals WHERE id = %s", psycopg.errors.InsufficientPrivilege),
        ("UPDATE approvals SET used_at = now() WHERE id = %s", psycopg.errors.CheckViolation),
        ("UPDATE approvals SET status = 'approved' WHERE id = %s", psycopg.errors.CheckViolation),
    ],
)
async def test_even_the_owner_is_held_to_the_rules(
    pg_owner_url: str, pg_app_url: str, statement: str, error: type[Exception]
) -> None:
    approval = await pending_id(pg_app_url)
    async with await psycopg.AsyncConnection.connect(pg_owner_url) as conn:
        with pytest.raises(error):
            await conn.execute(statement.encode(), (approval,))


async def test_an_overdue_request_cannot_be_approved_even_before_it_is_marked(
    pg_app_url: str, pg_reviewer_url: str
) -> None:
    approval = await pending_id(pg_app_url, expires_in=timedelta(0))
    await anyio.sleep(0.01)
    async with await psycopg.AsyncConnection.connect(pg_reviewer_url) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="has expired"):
            await conn.execute(
                "UPDATE approvals SET status = 'approved', decided_by = 'cli:alice' WHERE id = %s",
                (approval,),
            )
