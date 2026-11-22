"""Ask Cedar whether a tool call may go ahead (ADR-011, ADR-012).

Cedar only answers Allow or Deny. Ledgerline needs a third answer, "a person
must approve this", so every call is evaluated twice, in one batch: as it is,
and as if a person had approved it (``context.approved_by_human = true``).

    as it is   if approved   verdict
    Allow      (any)         allow
    Deny       Allow         needs_approval
    Deny       Deny          deny

Rules see facts, never raw argument values: findings are passed as sets of
words (``finding_kinds``, ``finding_details``), because Cedar can test whether
a set contains a value but can't loop over records.

Any evaluation error raises :class:`PolicyError`. That matters: Cedar skips a
rule that errors and can still answer Allow, so an error in a ``forbid`` rule
would otherwise let calls through. The caller denies the call (ADR-012).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import version
from typing import Any, Literal

import cedarpy

from ledgerline.jsonrpc import JSON
from ledgerline.policy.bundle import PolicyBundle, PolicyError

Verdict = Literal["allow", "deny", "needs_approval"]

ENGINE = "cedar"
ENGINE_VERSION = version("cedarpy")
ACTION = {"type": "Action", "id": "call_tool"}


@dataclass(frozen=True)
class Facts:
    """Everything a rule may know about one call."""

    agent: str
    user: str
    tool: str
    damaging: bool
    session_taint: bool
    finding_kinds: frozenset[str] = field(default_factory=frozenset)
    finding_details: frozenset[str] = field(default_factory=frozenset)

    def as_json(self) -> JSON:
        """A stable JSON form (sets sorted), for the ledger's input digest."""
        return {
            "agent": self.agent,
            "user": self.user,
            "tool": self.tool,
            "damaging": self.damaging,
            "session_taint": self.session_taint,
            "finding_kinds": sorted(self.finding_kinds),
            "finding_details": sorted(self.finding_details),
        }


@dataclass(frozen=True)
class PolicyDecision:
    verdict: Verdict
    matched_rules: tuple[str, ...]  # @id of the rules that decided, sorted
    bundle_sha256: str
    engine: str
    engine_version: str
    facts: Facts


class PolicyEngine:
    def __init__(self, bundle: PolicyBundle) -> None:
        self.bundle = bundle
        try:
            self._policies = cedarpy.PolicySet.from_str(bundle.rules)
        except ValueError as e:
            raise PolicyError(f"rules don't parse: {e}") from None

    def decide(self, facts: Facts) -> PolicyDecision:
        agent = {"type": "Agent", "id": facts.agent}
        tool = {"type": "Tool", "id": facts.tool}
        entities = [
            {"uid": {"__entity": agent}, "attrs": {"user": facts.user}, "parents": []},
            {"uid": {"__entity": tool}, "attrs": {"damaging": facts.damaging}, "parents": []},
        ]

        def request(approved: bool) -> dict[str, Any]:
            return {
                "principal": agent,
                "action": ACTION,
                "resource": tool,
                "context": {
                    "finding_kinds": sorted(facts.finding_kinds),
                    "finding_details": sorted(facts.finding_details),
                    "session_taint": facts.session_taint,
                    "approved_by_human": approved,
                },
            }

        try:
            as_is, if_approved = cedarpy.is_authorized_batch(
                [request(False), request(True)], self._policies, entities
            )
        except Exception as e:  # anything the engine raises means no decision
            raise PolicyError(f"policy engine error: {type(e).__name__}: {e}") from None
        for result in (as_is, if_approved):
            if result.diagnostics.errors:
                raise PolicyError(f"policy engine error: {'; '.join(result.diagnostics.errors)}")

        verdict: Verdict
        if as_is.allowed:
            verdict = "allow"
        elif if_approved.allowed:
            verdict = "needs_approval"
        else:
            verdict = "deny"
        names = as_is.diagnostics.id_annotations_by_reason
        matched = tuple(sorted(names.get(reason, reason) for reason in as_is.diagnostics.reasons))
        return PolicyDecision(verdict, matched, self.bundle.sha256, ENGINE, ENGINE_VERSION, facts)
