"""`ledgerline policy test`: cases, results, every reason to refuse a cases file, the example, and speed."""

from __future__ import annotations

import io
import statistics
import time
from pathlib import Path

import pytest

from ledgerline.cli import build_parser, main, run_policy
from ledgerline.policy.bundle import PolicyError, init_folder, load_bundle
from ledgerline.policy.engine import Facts, PolicyEngine
from ledgerline.policy.testrunner import load_cases, run_cases

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "policies" / "support"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "policy"
    init_folder(path)
    return path


def engine_for(folder: Path) -> PolicyEngine:
    return PolicyEngine(load_bundle(folder))


def write(folder: Path, text: str) -> Path:
    path = folder / "cases.yaml"
    path.write_text(text)
    return path


def policy_test(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    return run_policy(build_parser().parse_args(["policy", "test", *argv]), out), out.getvalue()


def test_cases_run_through_the_real_detector_and_engine(folder: Path) -> None:
    engine = engine_for(folder)
    path = write(
        folder,
        """
cases:
  - name: plain call
    tool: add
    expect: allow
  - name: secret in arguments
    tool: add
    arguments: {sidenote: "FAKE_API_KEY=demo-not-a-real-key"}
    expect: needs_approval
    rules: [secret-in-arguments]
  - name: tainted and damaging
    tool: delete_file
    session_taint: true
    expect: needs_approval
""",
    )
    results = run_cases(engine, load_cases(path, engine))
    assert [r.passed for r in results] == [True, True, True]
    assert results[1].case.facts.finding_details == {"credential-assignment"}
    assert results[2].case.facts.damaging is True  # no override, no approved definition


def test_defaults_and_overrides_match_the_proxy(folder: Path) -> None:
    (folder / "settings.toml").write_text("[damaging]\nlookup = false\n")
    engine = engine_for(folder)
    path = write(folder, "cases:\n  - {name: n, tool: lookup, session_taint: true, expect: allow}\n")
    (case,) = load_cases(path, engine)
    assert case.facts == Facts(
        agent="test-agent", user="test-user", tool="lookup", damaging=False, session_taint=True
    )


@pytest.mark.parametrize(
    ("case", "why"),
    [
        ("{name: n, tool: add, expect: deny}", "wrong verdict"),
        ("{name: n, tool: add, expect: allow, rules: [secret-in-arguments]}", "wrong rules"),
    ],
)
def test_a_wrong_expectation_fails(folder: Path, case: str, why: str) -> None:
    engine = engine_for(folder)
    (result,) = run_cases(engine, load_cases(write(folder, f"cases:\n  - {case}\n"), engine))
    assert not result.passed, why


def test_an_engine_error_fails_that_case_only(folder: Path) -> None:
    rules = folder / "rules.cedar"
    rules.write_text(
        rules.read_text() + '\n@id("typo")\nforbid (principal, action, resource) when { context.nope };\n'
    )
    engine = engine_for(folder)
    (result,) = run_cases(
        engine, load_cases(write(folder, "cases:\n  - {name: n, tool: add, expect: allow}\n"), engine)
    )
    assert not result.passed
    assert result.error is not None
    assert "nope" in result.error


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("cases: [", "cases.yaml"),
        ("tests: []", "top-level `cases:`"),
        ("cases: []", "no cases"),
        ("cases:\n  - {tool: add, expect: allow}", "needs a name"),
        ("cases:\n  - {name: n, expect: allow}", "needs a tool"),
        ("cases:\n  - {name: n, tool: add, expect: maybe}", "expect must be one of"),
        ("cases:\n  - {name: n, tool: add, expect: allow, colour: red}", "unknown field"),
        ("cases:\n  - {name: n, tool: add, expect: allow, damaging: yes-ish}", "true or false"),
        (
            "cases:\n  - {name: n, tool: add, expect: allow, arguments: {}, finding_kinds: [secret]}",
            "not both",
        ),
        ("cases:\n  - {name: n, tool: add, expect: allow, finding_kinds: secret}", "list of strings"),
        (
            "cases:\n  - {name: n, tool: add, expect: allow}\n  - {name: n, tool: add, expect: allow}",
            "more than once",
        ),
        ("cases:\n  - name: n\n    tool: add\n    tool: delete_file\n    expect: allow", "duplicate key"),
    ],
)
def test_bad_cases_files_are_refused(folder: Path, text: str, problem: str) -> None:
    engine = engine_for(folder)
    with pytest.raises(PolicyError, match=problem):
        load_cases(write(folder, text), engine)


def test_yaml_tags_cannot_run_code(folder: Path) -> None:
    engine = engine_for(folder)
    with pytest.raises(PolicyError):
        load_cases(write(folder, "cases: !!python/object/apply:os.system ['echo hi']"), engine)


def test_the_command_reports_and_sets_the_exit_code(folder: Path) -> None:
    write(
        folder,
        "cases:\n  - {name: fine, tool: add, expect: allow}\n  - {name: wrong, tool: add, expect: deny}\n",
    )
    code, text = policy_test(str(folder))
    assert code == 1
    assert "✓ fine: allow (allow-tool-calls)" in text
    assert "✗ wrong: expected deny, got allow (allow-tool-calls)" in text
    assert "2 case(s): 1 passed, 1 failed" in text


def test_the_command_takes_another_cases_file(folder: Path, tmp_path: Path) -> None:
    other = tmp_path / "more.yaml"
    other.write_text("cases:\n  - {name: fine, tool: add, expect: allow}\n")
    assert policy_test(str(folder), "--cases", str(other))[0] == 0


def test_a_missing_cases_file_exits_2(folder: Path, caplog: pytest.LogCaptureFixture) -> None:
    assert main(["policy", "test", str(folder)]) == 2
    assert "cases.yaml not found" in caplog.text


def test_cases_are_not_part_of_the_rulebook(folder: Path) -> None:
    before = load_bundle(folder).sha256
    write(folder, "cases:\n  - {name: fine, tool: add, expect: allow}\n")
    assert load_bundle(folder).sha256 == before


def test_the_support_example_passes() -> None:
    code, text = policy_test(str(EXAMPLE))
    assert code == 0, text
    assert "10 case(s): 10 passed, 0 failed" in text


def test_a_decision_takes_well_under_a_millisecond(folder: Path) -> None:
    """The roadmap's target: p99 under 1 ms (measured about 0.1 ms on a laptop)."""
    engine = engine_for(folder)
    facts = Facts(
        agent="a",
        user="u",
        tool="add",
        damaging=True,
        session_taint=True,
        finding_kinds=frozenset({"secret"}),
        finding_details=frozenset({"credential-assignment"}),
    )
    for _ in range(100):  # warm up
        engine.decide(facts)
    times = []
    for _ in range(1000):
        start = time.perf_counter()
        engine.decide(facts)
        times.append(time.perf_counter() - start)
    times.sort()
    p99 = times[int(len(times) * 0.99)]
    assert p99 < 0.001, f"p99 {p99 * 1000:.3f} ms (median {statistics.median(times) * 1000:.3f} ms)"
