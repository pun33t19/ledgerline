"""The engine's three verdicts with the starter rulebook, custom rules, and errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from ledgerline.policy.bundle import PolicyError, init_folder, load_bundle
from ledgerline.policy.engine import ENGINE, ENGINE_VERSION, Facts, PolicyEngine

SECRET = frozenset({"secret"})


def facts(**changes: object) -> Facts:
    base: dict[str, object] = {
        "agent": "claude-code 2.1.0",
        "user": "ann",
        "tool": "add",
        "damaging": False,
        "session_taint": False,
    }
    return Facts(**{**base, **changes})  # type: ignore[arg-type]


def engine_with(tmp_path: Path, extra: str = "", replace: str | None = None) -> PolicyEngine:
    folder = tmp_path / "policy"
    init_folder(folder)
    rules = folder / "rules.cedar"
    if replace is not None:
        rules.write_text(replace)
    elif extra:
        rules.write_text(rules.read_text() + extra)
    return PolicyEngine(load_bundle(folder))


@pytest.fixture
def starter(tmp_path: Path) -> PolicyEngine:
    return engine_with(tmp_path)


def test_an_ordinary_call_is_allowed(starter: PolicyEngine) -> None:
    decision = starter.decide(facts())
    assert decision.verdict == "allow"
    assert decision.matched_rules == ("allow-tool-calls",)
    assert decision.bundle_sha256 == starter.bundle.sha256
    assert (decision.engine, decision.engine_version) == (ENGINE, ENGINE_VERSION)


def test_a_secret_finding_needs_approval(starter: PolicyEngine) -> None:
    decision = starter.decide(
        facts(finding_kinds=SECRET, finding_details=frozenset({"credential-assignment"}))
    )
    assert decision.verdict == "needs_approval"
    assert decision.matched_rules == ("secret-in-arguments",)


def test_a_damaging_call_in_a_tainted_session_needs_approval(starter: PolicyEngine) -> None:
    decision = starter.decide(facts(session_taint=True, damaging=True))
    assert decision.verdict == "needs_approval"
    assert decision.matched_rules == ("damaging-call-after-untrusted-content",)


@pytest.mark.parametrize(("taint", "damaging"), [(True, False), (False, True)])
def test_taint_or_damage_alone_is_allowed(starter: PolicyEngine, taint: bool, damaging: bool) -> None:
    assert starter.decide(facts(session_taint=taint, damaging=damaging)).verdict == "allow"


def test_both_reasons_are_reported(starter: PolicyEngine) -> None:
    decision = starter.decide(facts(finding_kinds=SECRET, session_taint=True, damaging=True))
    assert decision.verdict == "needs_approval"
    assert decision.matched_rules == ("damaging-call-after-untrusted-content", "secret-in-arguments")


def test_a_forbid_without_unless_denies_outright(tmp_path: Path) -> None:
    engine = engine_with(
        tmp_path, '\n@id("no-deletes")\nforbid (principal, action, resource == Tool::"delete_file");\n'
    )
    decision = engine.decide(facts(tool="delete_file"))
    assert decision.verdict == "deny"
    assert decision.matched_rules == ("no-deletes",)
    # A person's approval can't override it either: the verdict is deny, not needs_approval.
    assert engine.decide(facts(tool="delete_file", finding_kinds=SECRET)).verdict == "deny"


def test_nothing_permitted_means_deny(tmp_path: Path) -> None:
    engine = engine_with(
        tmp_path, replace='@id("only-weather")\npermit (principal, action, resource == Tool::"w");\n'
    )
    decision = engine.decide(facts(tool="add"))
    assert decision.verdict == "deny"
    assert decision.matched_rules == ()  # default deny: no rule decided it


def test_rules_can_name_users_and_agents(tmp_path: Path) -> None:
    engine = engine_with(
        tmp_path,
        '\n@id("bob-blocked")\nforbid (principal, action, resource) when { principal.user == "bob" };\n',
    )
    assert engine.decide(facts(user="bob")).verdict == "deny"
    assert engine.decide(facts(user="ann")).verdict == "allow"


def test_unusual_names_are_passed_safely(starter: PolicyEngine) -> None:
    decision = starter.decide(facts(agent='weird "agent"\n', tool='tool"; forbid'))
    assert decision.verdict == "allow"


def test_an_error_in_a_rule_raises_instead_of_allowing(tmp_path: Path) -> None:
    # Cedar skips a rule that errors and would answer Allow; the engine must refuse instead (ADR-012).
    engine = engine_with(
        tmp_path, '\n@id("typo")\nforbid (principal, action, resource) when { context.no_such_fact };\n'
    )
    with pytest.raises(PolicyError, match="policy engine error"):
        engine.decide(facts())


def test_facts_have_a_stable_json_form() -> None:
    a = facts(finding_kinds=frozenset({"secret", "other"}))
    b = facts(finding_kinds=frozenset({"other", "secret"}))
    assert a.as_json() == b.as_json()
    assert a.as_json()["finding_kinds"] == ["other", "secret"]
