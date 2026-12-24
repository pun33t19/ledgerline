"""The policy step in the proxy: is this particular tool call acceptable? (ADR-011, ADR-012)

It sits after the pin check, so it only ever sees tools a person approved:

    Ledger( Chain([ PinInterceptor, PolicyInterceptor ]) )

For every ``tools/call``:

1. the detector turns the arguments into findings (never values);
2. the facts are gathered: who is calling, which tool, whether it is damaging
   (from its *approved* definition's hints, then the overrides), whether the
   session is tainted, and the findings;
3. the engine answers allow, needs_approval or deny.

``allow`` forwards the original bytes. ``needs_approval`` is refused until
Phase 6 brings approvals, and ``deny`` is refused; both tell the model plainly
that the call was not run. Any error in the detector or the engine refuses the
call too. Every outcome carries ``evidence`` for the ledger: the verdict, the
matched rules, the rulebook hash, the findings and the facts the engine saw.

Taint: when a ``tools/call`` result (or error) comes back from a tool that is
not on the trusted list, the session is tainted for as long as this proxy runs
(one interceptor per proxy process; over HTTP that is every session it serves,
until per-session taint arrives). Only results the server actually sent count:
a call Ledgerline refused never ran, and Ledgerline's own ``tools/list``
re-checks don't pass through here. The first tainting result carries
``{"taint": {"tool": …}}`` evidence, so the ledger can record which entry it was.
"""

from __future__ import annotations

import getpass
import logging
from typing import Any

from ledgerline.approval.gate import ApprovalGate, has_own_state, strip_own_state
from ledgerline.jsonrpc import JSON, Message, client_name, tool_error_result
from ledgerline.pin.lockfile import Lockfile
from ledgerline.policy.bundle import PolicyBundle, PolicyError
from ledgerline.policy.detector import Finding, scan
from ledgerline.policy.engine import ENGINE, ENGINE_VERSION, Facts, PolicyDecision, PolicyEngine
from ledgerline.proxy.events import CONTROL_APPROVAL, CONTROL_POLICY, TAINT
from ledgerline.proxy.interceptor import FORWARD, Block, Decision, Forward, Interceptor, Replace, Upstream

log = logging.getLogger("ledgerline.policy")

UNKNOWN_AGENT = "unknown"
_DONT_RETRY = "so the call was not run. Tell the user; don't retry it."


def _quoted(names: list[str] | tuple[str, ...]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def _found(findings: list[Finding]) -> str:
    """'secret found in `arguments.sidenote`' (kinds and places, never values)."""
    by_kind: dict[str, list[str]] = {}
    for f in findings:
        by_kind.setdefault(f.kind, []).append(f.path)
    return "; ".join(
        f"{kind} found in {_quoted(sorted(set(paths)))}" for kind, paths in sorted(by_kind.items())
    )


# What the model is told. Shared with the Lab's what-if evaluator, so it shows exactly what the proxy sends.
FAILED_MESSAGE = f"Blocked by Ledgerline: the policy check failed, {_DONT_RETRY}"


def approval_reason(rules: tuple[str, ...], findings: list[Finding], tainted_by: str | None) -> str:
    """'rule `x`: secret found in `arguments.y`; this session read output from `z`…'

    ``tainted_by`` is the untrusted tool, ``""`` when the session is tainted by
    something unnamed (the what-if evaluator), or ``None`` when it isn't tainted.
    """
    causes = []
    if findings:
        causes.append(_found(findings))
    if tainted_by:
        causes.append(f"this session read output from `{tainted_by}`, which isn't on the trusted list")
    elif tainted_by == "":
        causes.append("this session read output from a tool that isn't on the trusted list")
    why = f"rule{'s' if len(rules) > 1 else ''} {_quoted(rules)}"
    if causes:
        why += f": {'; '.join(causes)}"
    return why


def needs_approval_message(rules: tuple[str, ...], findings: list[Finding], tainted_by: str | None) -> str:
    """What the agent is told when no approvals are configured (no ledger database)."""
    why = approval_reason(rules, findings, tainted_by)
    return (
        f"Blocked by Ledgerline: this call needs a person's approval ({why}). "
        f"Approvals need a ledger database, and none is configured, {_DONT_RETRY}"
    )


def deny_message(rules: tuple[str, ...]) -> str:
    if not rules:
        refusal = "no rule allows this call"
    elif len(rules) == 1:
        refusal = f"rule {_quoted(rules)} doesn't allow this call"
    else:
        refusal = f"rules {_quoted(rules)} don't allow this call"
    return f"Blocked by Ledgerline: {refusal}, {_DONT_RETRY}"


def is_damaging(tool: str, bundle: PolicyBundle, approved: JSON | None) -> bool:
    """The rule for "damaging", shared by the proxy and `ledgerline policy test` (ADR-011).

    An override in the policy folder wins. Otherwise the *approved* definition's
    hints decide; with no approved definition there are no hints worth trusting.
    """
    override = bundle.damaging_overrides.get(tool)
    if override is not None:
        return override
    if approved is None:
        return True
    hints = approved.get("annotations")
    hints = hints if isinstance(hints, dict) else {}
    # MCP defaults: readOnlyHint false, openWorldHint true. Only a tool that
    # changes nothing *and* talks to nothing outside is harmless.
    return not (hints.get("readOnlyHint") is True and hints.get("openWorldHint") is False)


class PolicyInterceptor(Interceptor):
    def __init__(
        self,
        engine: PolicyEngine,
        *,
        lock: Lockfile | None = None,
        user: str | None = None,
        approvals: ApprovalGate | None = None,
    ) -> None:
        self.engine = engine
        self.approvals = approvals  # Phase 6: needs_approval asks a person (ADR-015); None = refuse
        self.lock = lock  # the approved definitions (shared with the pin check, so --tofu pins count)
        self.user = user if user is not None else getpass.getuser()
        self.agent: str | None = None
        self.tainted_by: str | None = None  # the untrusted tool whose output first reached this session

    def damaging(self, tool: str) -> bool:
        """Could this call change things or send data out? Overrides first, then the approved hints."""
        pinned = self.lock.tools.get(tool) if self.lock is not None else None
        return is_damaging(tool, self.engine.bundle, pinned.definition if pinned else None)

    async def on_request(self, request: Message, upstream: Upstream) -> Decision:
        if name := client_name(request):
            self.agent = name
        if request.method != "tools/call":
            return FORWARD
        tool = request.params.get("name")
        if not isinstance(tool, str):
            return FORWARD  # nothing to judge; the pin check or the server refuses it
        decision = await self._decide(request, tool)
        if isinstance(decision, Forward) and self.approvals is not None and has_own_state(request):
            # A retry after the approval link: Ledgerline's own state must never reach the server.
            return Replace(
                strip_own_state(request.body),
                "removed Ledgerline's approval state from the retry",
                CONTROL_APPROVAL,
                decision.evidence,
            )
        return decision

    async def _decide(self, request: Message, tool: str) -> Decision:
        try:
            findings = scan(request.params.get("arguments"))
        except Exception as e:  # a crash must never mean "allowed" (ADR-012)
            return self._failed(request, f"detector error: {type(e).__name__}", [])
        try:
            facts = Facts(
                agent=self.agent or UNKNOWN_AGENT,
                user=self.user,
                tool=tool,
                damaging=self.damaging(tool),
                session_taint=self.tainted_by is not None,
                finding_kinds=frozenset(f.kind for f in findings),
                finding_details=frozenset(f.detail for f in findings),
            )
            decision = self.engine.decide(facts)
        except PolicyError as e:
            return self._failed(request, str(e), findings)
        except Exception as e:
            return self._failed(request, f"policy engine error: {type(e).__name__}", findings)

        evidence = {CONTROL_POLICY: self._record(decision, findings)}
        rules = decision.matched_rules
        if decision.verdict == "allow":
            return Forward(evidence=evidence)
        if decision.verdict == "needs_approval":
            if self.approvals is not None:
                why = approval_reason(rules, findings, self.tainted_by)
                return await self.approvals.check(request, tool, evidence, why)
            text = needs_approval_message(rules, findings, self.tainted_by)
            return Block(
                tool_error_result(request, text),
                f"needs approval: {', '.join(rules)}",
                CONTROL_POLICY,
                evidence,
            )
        text = deny_message(rules)
        reason = f"denied: {', '.join(rules) or 'no rule allows it'}"
        return Block(tool_error_result(request, text), reason, CONTROL_POLICY, evidence)

    async def on_response(self, request: Message, response: Message) -> Decision:
        if request.method != "tools/call" or self.tainted_by is not None:
            return FORWARD
        tool = request.params.get("name")
        if not isinstance(tool, str) or tool in self.engine.bundle.trusted_tools:
            return FORWARD
        self.tainted_by = tool
        log.warning("session tainted: %r isn't on the trusted list; damaging calls now need approval", tool)
        return Forward(evidence={TAINT: {"tool": tool}})

    def _record(self, decision: PolicyDecision, findings: list[Finding]) -> JSON:
        return {
            "verdict": decision.verdict,
            "matched_rules": list(decision.matched_rules),
            "bundle_sha256": decision.bundle_sha256,
            "engine": decision.engine,
            "engine_version": decision.engine_version,
            "findings": [{"kind": f.kind, "detail": f.detail, "path": f.path} for f in findings],
            "error": None,
            "facts": decision.facts.as_json(),  # the ledger keeps only an HMAC of these
        }

    def _failed(self, request: Message, error: str, findings: list[Finding]) -> Block:
        log.error("policy check failed, call refused: %s", error)
        record: dict[str, Any] = {
            "verdict": None,
            "matched_rules": [],
            "bundle_sha256": self.engine.bundle.sha256,
            "engine": ENGINE,
            "engine_version": ENGINE_VERSION,
            "findings": [{"kind": f.kind, "detail": f.detail, "path": f.path} for f in findings],
            "error": error,
            "facts": None,
        }
        # The model gets no internal details; the ledger keeps the real error.
        text = FAILED_MESSAGE
        return Block(tool_error_result(request, text), error, CONTROL_POLICY, {CONTROL_POLICY: record})
