"""``ledgerline policy init`` and ``ledgerline policy check`` as a person uses them."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from ledgerline.cli import build_parser, main, run_policy


def policy(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    return run_policy(build_parser().parse_args(["policy", *argv]), out), out.getvalue()


def test_init_then_check(tmp_path: Path) -> None:
    folder = tmp_path / "policy"
    code, text = policy("init", str(folder))
    assert code == 0
    assert f"ledgerline policy check {folder}" in text

    code, text = policy("check", str(folder))
    assert code == 0
    assert "3 rule(s), rulebook hash " in text
    assert "rule  secret-in-arguments" in text
    assert "trusted tools: (none" in text


def test_check_shows_settings(tmp_path: Path) -> None:
    folder = tmp_path / "policy"
    policy("init", str(folder))
    (folder / "settings.toml").write_text(
        'trusted_tools = ["get_weather"]\n[damaging]\nget_weather = false\n'
    )
    _, text = policy("check", str(folder))
    assert "trusted tools: get_weather" in text
    assert "get_weather: not damaging (override)" in text


def test_a_bad_folder_exits_with_an_error(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    folder = tmp_path / "policy"
    policy("init", str(folder))
    (folder / "rules.cedar").write_text("permit (principal, action, resource);")
    assert main(["policy", "check", str(folder)]) == 2
    assert "no @id" in caplog.text

    assert main(["policy", "init", str(folder)]) == 2
    assert "already exists" in caplog.text
