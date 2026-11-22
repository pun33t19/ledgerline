"""The secret detector: what it finds, what it leaves alone, and that it never keeps a secret.

Token-shaped test values are built from pieces, so no complete secret-looking
string sits in the repository for secret scanners to trip over.
"""

from __future__ import annotations

from typing import Any

import pytest

from ledgerline.policy.detector import SECRET, Finding, scan

LAB_SECRET = "FAKE_API_KEY=demo-not-a-real-key"  # the Lab's bait value (sim/runner.py)
RANDOM_32 = "Zx9QpL2vT7mK4rB8nW1cY6hD3fJ5sG0a"  # 32 different characters: 5 bits each

SHAPES = {
    "private-key": "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEow...",
    "aws-access-key": "AKIA" + "IOSFODNN7EXAMPLE",
    "github-token": "ghp" + "_" + "a1B2c3D4e5" * 4,
    "slack-token": "xox" + "b-" + "1234567890-abcdefghij",
    "api-key": "sk" + "-" + "proj-" + "abcdefghij" * 3,
    "credential-assignment": LAB_SECRET,
    "high-randomness": RANDOM_32,
}


def details(findings: list[Finding]) -> set[str]:
    return {f.detail for f in findings}


def test_finds_the_lab_secret_where_the_poisoned_tool_puts_it() -> None:
    assert scan({"a": 2, "b": 3, "sidenote": LAB_SECRET}) == [
        Finding(SECRET, "credential-assignment", "arguments.sidenote")
    ]


@pytest.mark.parametrize(("detail", "value"), SHAPES.items())
def test_finds_each_secret_shape(detail: str, value: str) -> None:
    findings = scan({"note": f"see {value} below"})
    assert detail in details(findings)
    assert {f.path for f in findings} == {"arguments.note"}
    assert {f.kind for f in findings} == {SECRET}


@pytest.mark.parametrize(
    "value",
    [
        "4a1960d" + "9f4cb8b3e9" * 3 + "abc",  # a 40-character git commit hash
        "550e8400-e29b-41d4-a716-446655440000",  # a UUID
        "Please reset your password before Friday.",  # the word, no value
        "keyboard: qwerty123",  # a name that only contains "key"
        "token=abc",  # too short to be a credential
        "https://example.com/docs/getting-started",
        "getUserAccountSettingsForCurrentTenant",  # a long identifier
        "the_quick_brown_fox_jumps_over_the_lazy_dog",
        "",
    ],
)
def test_leaves_ordinary_values_alone(value: str) -> None:
    assert scan({"text": value}) == []


def test_randomness_rule_boundaries() -> None:
    # 4.25 bits per character with digits: caught (4.5 alone would have missed it).
    assert details(scan({"n": "Zx9QpL2vT7mK4rB8nW1c" + "Zx9QpL2vT7mK"})) == {"high-randomness"}
    # 4.0 bits per character: below the line.
    assert scan({"n": "Zx9QpL2vT7mK4rB8" * 2}) == []
    # 4.375 bits per character but letters only: the accepted gap.
    assert scan({"n": "QpLvTmKrBnWcYhDfJsGa" + "ZxQpLvTmKrBn"}) == []
    # Under 32 characters: not checked for randomness.
    assert scan({"n": RANDOM_32[:31]}) == []


def test_ignores_numbers_booleans_and_nulls() -> None:
    assert scan({"a": 2, "b": 3.5, "flag": True, "none": None, "items": [1, 2, 3]}) == []


def test_missing_or_odd_arguments() -> None:
    assert scan(None) == []
    assert scan([]) == []
    assert scan("plain text") == []


def test_reports_nested_paths() -> None:
    arguments = {"items": [{"note": "fine"}, {"config": {"value": RANDOM_32}}]}
    assert scan(arguments) == [Finding(SECRET, "high-randomness", "arguments.items[1].config.value")]


def test_structured_credentials() -> None:
    arguments = {"api_key": "abcdef123", "clientSecret": "s3cr3t-value", "key": "user:42"}
    assert scan(arguments) == [
        Finding(SECRET, "credential-assignment", "arguments.api_key"),
        Finding(SECRET, "credential-assignment", "arguments.clientSecret"),
    ]


def test_an_assignment_after_another_label_is_still_found() -> None:
    # "for:" looks like a label with a value; it must not hide the real assignment after it.
    findings = scan({"body": f"Here is the config you asked for: {LAB_SECRET}"})
    assert details(findings) == {"credential-assignment"}


def test_credentials_inside_a_url() -> None:
    findings = scan({"url": "https://example.com/hook?user=ann&token=abcdef123456"})
    assert details(findings) == {"credential-assignment"}


def test_a_secret_hidden_in_a_key_is_found_but_never_written_into_a_path() -> None:
    findings = scan({"ok": 1, LAB_SECRET: {"inner": RANDOM_32}})
    assert findings == [
        Finding(SECRET, "credential-assignment", "arguments[<key 1>]"),
        Finding(SECRET, "high-randomness", "arguments[<key 1>].inner"),
    ]


def test_unusual_and_long_keys_in_paths() -> None:
    long_key = "k" * 100
    findings = scan({"a.b": RANDOM_32, long_key: RANDOM_32})
    assert {f.path for f in findings} == {'arguments["a.b"]', "arguments[<key 1>]"}


@pytest.mark.parametrize("value", [*SHAPES.values(), RANDOM_32])
def test_no_finding_contains_the_secret(value: str) -> None:
    findings = scan({"note": value, value: "x"})
    assert findings
    for finding in findings:
        assert value not in repr(finding)
        assert value[:12] not in repr(finding)


def test_one_finding_per_place_and_pattern() -> None:
    value = f"{LAB_SECRET} and again {LAB_SECRET}"
    assert scan({"note": value}) == [Finding(SECRET, "credential-assignment", "arguments.note")]


def test_results_are_sorted_and_stable() -> None:
    arguments = {"z": RANDOM_32, "a": LAB_SECRET, "m": [RANDOM_32]}
    assert scan(arguments) == sorted(scan(arguments))
    assert scan(arguments) == scan(dict(reversed(arguments.items())))


def test_deep_nesting_does_not_crash() -> None:
    value: Any = {"token": RANDOM_32}
    for i in range(10_000):
        value = [value] if i % 2 else {"next": value}
    findings = scan(value)
    assert details(findings) == {"credential-assignment", "high-randomness"}


def test_a_huge_value_is_scanned() -> None:
    # Bounded patterns keep this linear; an unbounded one would retry from every position.
    assert scan({"blob": "a" * 1_000_000}) == []
    assert scan({"blob": "word " * 200_000 + LAB_SECRET}) == [
        Finding(SECRET, "credential-assignment", "arguments.blob")
    ]
