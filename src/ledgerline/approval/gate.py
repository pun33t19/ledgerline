"""The approval gate: what happens to a call the rulebook says needs a person's approval (ADR-015).

The call is never held. Either a person already approved this exact call (same
tool, same arguments, same run), and it runs once; or a request is recorded and
the agent is answered at once:

- a 2026-07-28 client that declared URL elicitation gets ``input_required`` with a
  link to the approval card, and retries the call by itself afterwards;
- any other client gets a tool error naming the request, saying to ask the user
  and then make exactly the same call again.

On the retry, the client echoes Ledgerline's ``requestState`` and its answer to the
link. Those belong to Ledgerline, not the server, so :func:`strip_own_state`
removes them before anything is forwarded. They carry no authority: the answer to
the link is not a decision, and the request is found again by the call itself.
"""

from __future__ import annotations

import copy
import logging
from datetime import timedelta
from typing import Any

from ledgerline.approval.store import Approval, ApprovalStore
from ledgerline.jsonrpc import ENVELOPE_PREFIX, JSON, Message, is_modern, tool_error_result
from ledgerline.ledger.digest import Digester
from ledgerline.proxy.events import CONTROL_APPROVAL
from ledgerline.proxy.interceptor import Block, Decision, Forward

log = logging.getLogger("ledgerline.approval")

APPROVAL = CONTROL_APPROVAL
"""Evidence key: the approval record for the ledger (``decision.approval``)."""
STATE_PREFIX = "ledgerline-approval:"
INPUT_KEY = "ledgerline-approval"
CLIENT_CAPABILITIES = ENVELOPE_PREFIX + "clientCapabilities"
DEFAULT_EXPIRES_IN = timedelta(minutes=15)
DEFAULT_REVIEW_URL = "http://127.0.0.1:8765"

FAILED_MESSAGE = (
    "Blocked by Ledgerline: this call needs a person's approval, but the approval request couldn't be"
    " recorded, so the call was not run. Tell the user."
)


def record(a: Approval) -> JSON:
    """The approval as the ledger keeps it (``decision.approval``)."""

    def iso(t: Any) -> str | None:
        return None if t is None else t.isoformat()

    return {
        "id": a.id,
        "status": a.status,
        "expires_at": iso(a.expires_at),
        "decided_by": a.decided_by,
        "decided_at": iso(a.decided_at),
        "reason": a.reason,
    }


def has_own_state(request: Message) -> bool:
    state = request.params.get("requestState")
    return isinstance(state, str) and state.startswith(STATE_PREFIX)


def strip_own_state(body: JSON) -> JSON:
    """``body`` without Ledgerline's ``requestState`` and its answer to the approval link."""
    stripped = copy.deepcopy(body)
    params = stripped.get("params")
    if not isinstance(params, dict):
        return stripped
    params.pop("requestState", None)
    answers = params.get("inputResponses")
    if isinstance(answers, dict):
        answers.pop(INPUT_KEY, None)
        if not answers:
            params.pop("inputResponses")
    return stripped


def wants_url_elicitation(request: Message) -> bool:
    """A 2026-07-28 request whose client says it can open a link for the user."""
    if not is_modern(request):
        return False
    meta = request.params.get("_meta")
    caps = meta.get(CLIENT_CAPABILITIES) if isinstance(meta, dict) else None
    elicitation = caps.get("elicitation") if isinstance(caps, dict) else None
    return isinstance(elicitation, dict) and isinstance(elicitation.get("url"), dict)


class ApprovalGate:
    def __init__(
        self,
        store: ApprovalStore,
        *,
        run_id: str,
        server: str,
        digester: Digester,
        expires_in: timedelta = DEFAULT_EXPIRES_IN,
        review_url: str = DEFAULT_REVIEW_URL,
    ) -> None:
        self.store = store
        self.run_id = run_id
        self.server = server
        self.digester = digester
        self.expires_in = expires_in
        self.review_url = review_url.rstrip("/")

    def key(self, tool: str, arguments: Any) -> str:
        """Binds an approval to the exact call: an HMAC of the tool and its canonical arguments."""
        return self.digester.digest({"tool": tool, "arguments": arguments})

    def link(self, approval_id: str) -> str:
        return f"{self.review_url}/approvals/{approval_id}"

    async def check(self, request: Message, tool: str, evidence: JSON, why: str) -> Decision:
        """Let an approved identical call through once; otherwise ask, and answer at once.

        ``evidence`` is the policy step's evidence (kept with the request for the
        reviewer, without the raw facts); ``why`` says which rules and findings.
        """
        key = self.key(tool, request.params.get("arguments"))
        try:
            approved = await self.store.use(run_id=self.run_id, tool=tool, key=key)
            if approved is not None:
                log.info("call to %r runs once: approved as %s by %s", tool, approved.id, approved.decided_by)
                return Forward(evidence={**evidence, APPROVAL: record(approved)})
            asked = await self.store.request(
                kind="call",
                run_id=self.run_id,
                server=self.server,
                tool=tool,
                key=key,
                evidence=_for_reviewer(evidence, why),
                expires_in=self.expires_in,
            )
        except Exception as e:  # can't ask means no: the call isn't run (ADR-012's spirit)
            log.error("approval request for %r couldn't be recorded, call refused: %s", tool, e)
            return Block(
                tool_error_result(request, FAILED_MESSAGE),
                f"approval store unavailable: {type(e).__name__}",
                CONTROL_APPROVAL,
                evidence,
            )
        log.warning("call to %r waits for a person's approval: %s", tool, asked.id)
        return Block(
            self.reply(request, asked, why),
            f"waiting for approval {asked.id}",
            CONTROL_APPROVAL,
            {**evidence, APPROVAL: record(asked)},
        )

    def reply(self, request: Message, a: Approval, why: str) -> JSON:
        until = f" before {a.expires_at:%H:%M} UTC" if a.expires_at else ""
        if wants_url_elicitation(request):
            message = (
                f"Ledgerline: this call needs your approval ({why}). Open the link to review it;"
                f" the call runs once you approve it{until}."
            )
            elicit = {"mode": "url", "message": message, "url": self.link(a.id), "elicitationId": a.id}
            result: JSON = {
                "resultType": "input_required",
                "inputRequests": {INPUT_KEY: {"method": "elicitation/create", "params": elicit}},
                "requestState": STATE_PREFIX + a.id,
            }
            return {"jsonrpc": "2.0", "id": request.id, "result": result}
        text = (
            f"Blocked by Ledgerline: this call needs a person's approval ({why}), so it was not run yet."
            f" It is waiting as {a.id}. Ask the user to approve it (`ledgerline approvals approve {a.id}`,"
            f" or {self.link(a.id)}), then make exactly the same call again{until}."
        )
        return tool_error_result(request, text)


def _for_reviewer(evidence: JSON, why: str) -> JSON:
    """What the reviewer sees: the policy record without the raw facts, and the reason in words."""
    kept: JSON = {}
    for control, item in evidence.items():
        kept[control] = {k: v for k, v in item.items() if k != "facts"} if isinstance(item, dict) else item
    kept["why"] = why
    return kept
