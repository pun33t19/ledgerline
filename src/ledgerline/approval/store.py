"""Where requests for a person's approval wait (Phase 6, ADR-014, ADR-015).

Nothing is held open while a person decides. The proxy records a request and
answers the agent at once; a person approves or denies it here; an identical
retry then takes the approval with :meth:`ApprovalStore.use`, which can succeed
only once. Requests that nobody decides in time expire, which counts as a deny.

Two stores keep the same rules: :class:`PostgresApprovals` (next to the ledger,
the rules enforced by the database itself, see ``0002_approvals.sql``) and
:class:`MemoryApprovals` (Lab runs and tests).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast

import anyio

from ledgerline.jsonrpc import JSON

ApprovalKind = Literal["call", "tool"]
ApprovalStatus = Literal["pending", "approved", "denied", "expired"]
Decision = Literal["approved", "denied"]

TIMEOUT_BY = "ledgerline:timeout"
"""``decided_by`` of a request that expired."""

MAX_REASON = 1000
_ID_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"  # no l, o, 0, 1: easy to read out and type
_ID = re.compile(r"^ap-[a-z0-9]{8}$")
_KEY = re.compile(r"^[0-9a-f]{64}$")


class ApprovalError(ValueError):
    """A request that can't be decided or found; the message says why, for a person."""


@dataclass(frozen=True)
class Approval:
    id: str
    kind: ApprovalKind
    run_id: str
    server: str
    tool: str
    key: str
    """For a call: an HMAC of the tool and its canonical arguments. For a tool: its definition's SHA-256."""
    evidence: JSON
    """What the reviewer needs: the policy record, findings (never values) and taint; for a tool,
    its definition."""
    status: ApprovalStatus
    requested_at: datetime
    expires_at: datetime | None
    decided_by: str | None = None
    decided_at: datetime | None = None
    reason: str | None = None
    used_at: datetime | None = None


class ApprovalStore(Protocol):
    async def request(
        self,
        *,
        kind: ApprovalKind,
        run_id: str,
        server: str,
        tool: str,
        key: str,
        evidence: JSON,
        expires_in: timedelta | None,
    ) -> Approval:
        """Record a request, or return the one already pending for the same call or definition."""
        ...

    async def get(self, approval_id: str) -> Approval | None: ...

    async def find(
        self, *, status: ApprovalStatus | None = None, run_id: str | None = None
    ) -> list[Approval]:
        """Newest first."""
        ...

    async def decide(self, approval_id: str, decision: Decision, *, by: str, reason: str | None) -> Approval:
        """Approve or deny a pending request; raises :class:`ApprovalError` otherwise."""
        ...

    async def use(self, *, run_id: str, tool: str, key: str) -> Approval | None:
        """Take the approval for this call, once: the approved, unexpired, unused request, now marked used."""
        ...

    async def for_definition(self, *, server: str, tool: str, key: str) -> Approval | None:
        """The newest request about this tool definition (ADR-014): pending, approved or denied."""
        ...

    async def aclose(self) -> None: ...


def new_id() -> str:
    return "ap-" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(8))


def check_request(*, run_id: str, server: str, tool: str, key: str, expires_in: timedelta | None) -> None:
    if not (run_id and server and tool):
        raise ValueError("an approval request needs a run, a server and a tool")
    if not _KEY.fullmatch(key):
        raise ValueError("an approval key is 64 lowercase hex characters")
    if expires_in is not None and expires_in < timedelta(0):
        raise ValueError("an approval can't expire in the past")


def check_decision(approval_id: str, *, by: str, reason: str | None) -> None:
    if not _ID.fullmatch(approval_id):
        raise ApprovalError(f"{approval_id!r} isn't an approval id (they look like ap-7k3q9d2m)")
    if not by:
        raise ValueError("a decision needs to say who made it")
    if reason is not None and len(reason) > MAX_REASON:
        raise ApprovalError(f"keep the reason under {MAX_REASON} characters")


def explain(approval_id: str, found: Approval | None) -> ApprovalError:
    """Why ``approval_id`` couldn't be decided."""
    if found is None:
        return ApprovalError(f"No approval request {approval_id}.")
    if found.status == "expired":
        return ApprovalError(f"{approval_id} expired before anyone decided, so it counts as denied.")
    return ApprovalError(f"{approval_id} was already {found.status} by {found.decided_by}.")


class MemoryApprovals:
    """The same rules in memory, for Lab runs and tests. ``now`` lets tests move the clock."""

    def __init__(self, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self._rows: dict[str, Approval] = {}

    def _expire(self) -> None:
        now = self._now()
        for a in list(self._rows.values()):
            if a.status == "pending" and a.expires_at is not None and a.expires_at <= now:
                self._rows[a.id] = replace(a, status="expired", decided_by=TIMEOUT_BY, decided_at=now)

    async def request(
        self,
        *,
        kind: ApprovalKind,
        run_id: str,
        server: str,
        tool: str,
        key: str,
        evidence: JSON,
        expires_in: timedelta | None,
    ) -> Approval:
        check_request(run_id=run_id, server=server, tool=tool, key=key, expires_in=expires_in)
        if (kind == "call") != (expires_in is not None):
            raise ValueError("a call approval expires (silence = deny); a tool approval doesn't")
        self._expire()
        for a in self._rows.values():
            same = (a.run_id == run_id) if kind == "call" else (a.server == server)
            if a.kind == kind and a.status == "pending" and same and a.tool == tool and a.key == key:
                return a
        now = self._now()
        approval = Approval(
            id=new_id(),
            kind=kind,
            run_id=run_id,
            server=server,
            tool=tool,
            key=key,
            evidence=dict(evidence),
            status="pending",
            requested_at=now,
            expires_at=None if expires_in is None else now + expires_in,
        )
        self._rows[approval.id] = approval
        return approval

    async def get(self, approval_id: str) -> Approval | None:
        self._expire()
        return self._rows.get(approval_id)

    async def find(
        self, *, status: ApprovalStatus | None = None, run_id: str | None = None
    ) -> list[Approval]:
        self._expire()
        rows = [
            a
            for a in self._rows.values()
            if (status is None or a.status == status) and (run_id is None or a.run_id == run_id)
        ]
        return sorted(rows, key=lambda a: a.requested_at, reverse=True)

    async def decide(self, approval_id: str, decision: Decision, *, by: str, reason: str | None) -> Approval:
        check_decision(approval_id, by=by, reason=reason)
        self._expire()
        found = self._rows.get(approval_id)
        if found is None or found.status != "pending":
            raise explain(approval_id, found)
        decided = replace(found, status=decision, decided_by=by, decided_at=self._now(), reason=reason)
        self._rows[approval_id] = decided
        return decided

    async def use(self, *, run_id: str, tool: str, key: str) -> Approval | None:
        now = self._now()
        ready = [
            a
            for a in self._rows.values()
            if a.kind == "call"
            and a.status == "approved"
            and a.used_at is None
            and (a.run_id, a.tool, a.key) == (run_id, tool, key)
            and (a.expires_at is None or a.expires_at > now)
        ]
        if not ready:
            return None
        taken = replace(min(ready, key=lambda a: cast("datetime", a.decided_at)), used_at=now)
        self._rows[taken.id] = taken
        return taken

    async def for_definition(self, *, server: str, tool: str, key: str) -> Approval | None:
        wanted = ("tool", server, tool, key)
        asked = [a for a in self._rows.values() if (a.kind, a.server, a.tool, a.key) == wanted]
        return max(asked, key=lambda a: a.requested_at) if asked else None

    async def aclose(self) -> None:
        return None


_ASK_CALL = (
    "INSERT INTO approvals (id, kind, run_id, server, tool, key, evidence, expires_at)"
    " VALUES (%s, 'call', %s, %s, %s, %s, %s, now() + make_interval(secs => %s))"
    " ON CONFLICT (run_id, tool, key) WHERE kind = 'call' AND status = 'pending' DO NOTHING RETURNING *"
)
_ASK_TOOL = (
    "INSERT INTO approvals (id, kind, run_id, server, tool, key, evidence)"
    " VALUES (%s, 'tool', %s, %s, %s, %s, %s)"
    " ON CONFLICT (server, tool, key) WHERE kind = 'tool' AND status = 'pending' DO NOTHING RETURNING *"
)
_PENDING_CALL = (
    "SELECT * FROM approvals"
    " WHERE kind = 'call' AND run_id = %s AND tool = %s AND key = %s AND status = 'pending'"
)
_PENDING_TOOL = (
    "SELECT * FROM approvals"
    " WHERE kind = 'tool' AND server = %s AND tool = %s AND key = %s AND status = 'pending'"
)
_GET = "SELECT * FROM approvals WHERE id = %s"
_DEFINITION = (
    "SELECT * FROM approvals WHERE kind = 'tool' AND server = %s AND tool = %s AND key = %s"
    " ORDER BY requested_at DESC, id LIMIT 1"
)
_FIND = (
    "SELECT * FROM approvals"
    " WHERE (%s::text IS NULL OR status = %s) AND (%s::text IS NULL OR run_id = %s)"
    " ORDER BY requested_at DESC, id"
)
_DECIDE = (
    "UPDATE approvals SET status = %s, decided_by = %s, reason = %s"
    " WHERE id = %s AND status = 'pending' RETURNING *"
)
# The inner SELECT locks the row, and SKIP LOCKED makes a concurrent retry find nothing,
# so of two identical retries exactly one gets the approval.
_USE = (
    "UPDATE approvals SET used_at = now() WHERE id = ("
    " SELECT id FROM approvals"
    " WHERE kind = 'call' AND run_id = %s AND tool = %s AND key = %s"
    " AND status = 'approved' AND used_at IS NULL AND (expires_at IS NULL OR expires_at > now())"
    " ORDER BY decided_at LIMIT 1 FOR UPDATE SKIP LOCKED"
    ") RETURNING *"
)


class PostgresApprovals:
    """Approvals in the ledger database. Connect as ``ledgerline_app`` to ask and use,
    as ``ledgerline_reviewer`` to decide; the database refuses anything else."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._conn: Any = None
        self._lock = anyio.Lock()

    async def _connection(self) -> Any:
        import psycopg
        from psycopg.rows import dict_row

        if self._conn is None or self._conn.closed:
            self._conn = await psycopg.AsyncConnection.connect(self.url, row_factory=dict_row)
        return self._conn

    async def _fetch(self, query: str, params: tuple[Any, ...] = ()) -> list[Approval]:
        """Run ``query`` in one transaction, after expiring overdue requests."""
        async with self._lock:
            conn = await self._connection()
            async with conn.transaction():
                await conn.execute("SELECT approvals_expire()")
                cur = await conn.execute(query.encode(), params)
                return [Approval(**row) for row in await cur.fetchall()]

    async def request(
        self,
        *,
        kind: ApprovalKind,
        run_id: str,
        server: str,
        tool: str,
        key: str,
        evidence: JSON,
        expires_in: timedelta | None,
    ) -> Approval:
        from psycopg.errors import UniqueViolation
        from psycopg.types.json import Jsonb

        check_request(run_id=run_id, server=server, tool=tool, key=key, expires_in=expires_in)
        if (kind == "call") != (expires_in is not None):
            raise ValueError("a call approval expires (silence = deny); a tool approval doesn't")
        for _ in range(3):  # a fresh id colliding with an old one, or a decision in between: ask again
            try:
                if expires_in is not None:
                    ask = (new_id(), run_id, server, tool, key, Jsonb(evidence), expires_in.total_seconds())
                    rows = await self._fetch(_ASK_CALL, ask)
                else:
                    rows = await self._fetch(
                        _ASK_TOOL, (new_id(), run_id, server, tool, key, Jsonb(evidence))
                    )
            except UniqueViolation:
                continue
            if rows:
                return rows[0]
            if kind == "call":
                rows = await self._fetch(_PENDING_CALL, (run_id, tool, key))
            else:
                rows = await self._fetch(_PENDING_TOOL, (server, tool, key))
            if rows:
                return rows[0]
        raise ApprovalError("couldn't record the approval request; try again")

    async def get(self, approval_id: str) -> Approval | None:
        rows = await self._fetch(_GET, (approval_id,))
        return rows[0] if rows else None

    async def find(
        self, *, status: ApprovalStatus | None = None, run_id: str | None = None
    ) -> list[Approval]:
        return await self._fetch(_FIND, (status, status, run_id, run_id))

    async def decide(self, approval_id: str, decision: Decision, *, by: str, reason: str | None) -> Approval:
        check_decision(approval_id, by=by, reason=reason)
        rows = await self._fetch(_DECIDE, (decision, by, reason, approval_id))
        if rows:
            return rows[0]
        raise explain(approval_id, await self.get(approval_id))

    async def use(self, *, run_id: str, tool: str, key: str) -> Approval | None:
        rows = await self._fetch(_USE, (run_id, tool, key))
        return rows[0] if rows else None

    async def for_definition(self, *, server: str, tool: str, key: str) -> Approval | None:
        rows = await self._fetch(_DEFINITION, (server, tool, key))
        return rows[0] if rows else None

    async def aclose(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
