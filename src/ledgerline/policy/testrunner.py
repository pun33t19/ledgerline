"""``ledgerline policy test``: check a rulebook against written cases, like unit tests for rules.

Cases live in ``cases.yaml`` next to the rules. They are not part of the
rulebook: ``load_bundle`` never reads them, so editing a test doesn't change the
rulebook's hash. Each case describes one call and the verdict it should get::

    cases:
      - name: a secret in the arguments needs a person
        tool: add
        arguments: {a: 2, b: 3, sidenote: "FAKE_API_KEY=demo-not-a-real-key"}
        expect: needs_approval
        rules: [secret-in-arguments]        # optional: the rules that must have decided

      - name: after reading a ticket, running SQL needs a person
        tool: execute_sql
        session_taint: true
        expect: needs_approval

``arguments`` go through the real detector, so a case tests the detector too;
or give ``finding_kinds`` / ``finding_details`` directly. ``damaging`` is worked
out the way the proxy does (overrides, else damaging, since a case has no
approved definition) unless a case sets it. The facts then go through the same
engine the proxy uses.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ledgerline.policy.bundle import PolicyError
from ledgerline.policy.detector import scan
from ledgerline.policy.engine import Facts, PolicyDecision, PolicyEngine, Verdict
from ledgerline.policy.interceptor import is_damaging

CASES_FILE = "cases.yaml"
VERDICTS: tuple[Verdict, ...] = ("allow", "deny", "needs_approval")
_FIELDS = {
    "name",
    "tool",
    "arguments",
    "finding_kinds",
    "finding_details",
    "damaging",
    "session_taint",
    "user",
    "agent",
    "expect",
    "rules",
}


class _StrictLoader(yaml.SafeLoader):
    """``yaml.safe_load`` that refuses duplicate keys, which YAML would otherwise silently overwrite."""


def _no_duplicates(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicates)


@dataclass(frozen=True)
class Case:
    name: str
    facts: Facts
    expect: Verdict
    rules: frozenset[str] | None  # None: don't check which rules decided


@dataclass(frozen=True)
class CaseResult:
    case: Case
    decision: PolicyDecision | None
    error: str | None

    @property
    def passed(self) -> bool:
        if self.decision is None:
            return False
        rules_ok = self.case.rules is None or set(self.decision.matched_rules) == self.case.rules
        return self.decision.verdict == self.case.expect and rules_ok


def _strings(value: Any, where: str) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise PolicyError(f"{where} must be a list of strings")
    return frozenset(value)


def _case(raw: Any, number: int, engine: PolicyEngine) -> Case:
    where = f"case {number}"
    if not isinstance(raw, dict):
        raise PolicyError(f"{where}: must be a mapping")
    unknown = set(raw) - _FIELDS
    if unknown:
        raise PolicyError(f"{where}: unknown field(s): {', '.join(sorted(map(str, unknown)))}")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise PolicyError(f"{where}: needs a name")
    where = f"case {number} ({name})"
    tool = raw.get("tool")
    if not isinstance(tool, str) or not tool:
        raise PolicyError(f"{where}: needs a tool")
    expect = raw.get("expect")
    if expect not in VERDICTS:
        raise PolicyError(f"{where}: expect must be one of {', '.join(VERDICTS)}")
    for flag in ("damaging", "session_taint"):
        if flag in raw and not isinstance(raw[flag], bool):
            raise PolicyError(f"{where}: {flag} must be true or false")
    for text in ("user", "agent"):
        if text in raw and not isinstance(raw[text], str):
            raise PolicyError(f"{where}: {text} must be text")

    if "arguments" in raw and ({"finding_kinds", "finding_details"} & set(raw)):
        raise PolicyError(f"{where}: give arguments or finding_kinds/finding_details, not both")
    if "arguments" in raw:
        findings = scan(raw["arguments"])
        kinds = frozenset(f.kind for f in findings)
        details = frozenset(f.detail for f in findings)
    else:
        kinds = _strings(raw.get("finding_kinds", []), f"{where}: finding_kinds")
        details = _strings(raw.get("finding_details", []), f"{where}: finding_details")

    damaging = raw["damaging"] if "damaging" in raw else is_damaging(tool, engine.bundle, None)
    facts = Facts(
        agent=raw.get("agent", "test-agent"),
        user=raw.get("user", "test-user"),
        tool=tool,
        damaging=damaging,
        session_taint=raw.get("session_taint", False),
        finding_kinds=kinds,
        finding_details=details,
    )
    rules = _strings(raw["rules"], f"{where}: rules") if "rules" in raw else None
    return Case(name=name, facts=facts, expect=expect, rules=rules)


def load_cases(path: Path, engine: PolicyEngine) -> list[Case]:
    """Read and check a cases file. Raises PolicyError if it can't be used."""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_StrictLoader)  # noqa: S506 - a SafeLoader
    except FileNotFoundError:
        raise PolicyError(f"{path} not found") from None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise PolicyError(f"{path}: {e}") from None
    if not isinstance(data, dict) or set(data) != {"cases"} or not isinstance(data["cases"], list):
        raise PolicyError(f"{path}: expected a top-level `cases:` list")
    if not data["cases"]:
        raise PolicyError(f"{path}: no cases")
    cases = [_case(raw, n, engine) for n, raw in enumerate(data["cases"], start=1)]
    names = [c.name for c in cases]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise PolicyError(f"{path}: case name used more than once: {', '.join(duplicates)}")
    return cases


def run_cases(engine: PolicyEngine, cases: list[Case]) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in cases:
        try:
            results.append(CaseResult(case, engine.decide(case.facts), None))
        except PolicyError as e:  # an engine error fails this case, not the whole run
            results.append(CaseResult(case, None, str(e)))
    return results
