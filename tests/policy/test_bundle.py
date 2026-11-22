"""Policy folders: the starter rulebook, the hash, and every reason to refuse one."""

from __future__ import annotations

from pathlib import Path

import pytest

from ledgerline.policy.bundle import (
    SETTINGS_FILE,
    PolicyError,
    archive,
    init_folder,
    load_bundle,
)

STARTER_IDS = ("allow-tool-calls", "secret-in-arguments", "damaging-call-after-untrusted-content")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "policy"
    init_folder(path)
    return path


def test_starter_rulebook_loads(folder: Path) -> None:
    bundle = load_bundle(folder)
    assert bundle.rule_ids == STARTER_IDS
    assert bundle.trusted_tools == frozenset()
    assert bundle.damaging_overrides == {}
    assert set(bundle.files) == {"rules.cedar", SETTINGS_FILE}
    assert len(bundle.sha256) == 64


def test_init_never_overwrites(folder: Path) -> None:
    with pytest.raises(PolicyError, match="already exists"):
        init_folder(folder)


def test_hash_is_stable_and_follows_every_byte(folder: Path) -> None:
    first = load_bundle(folder).sha256
    assert load_bundle(folder).sha256 == first

    rules = folder / "rules.cedar"
    rules.write_text(rules.read_text() + "\n// a comment\n")
    assert load_bundle(folder).sha256 != first


def test_settings_are_part_of_the_hash(folder: Path) -> None:
    first = load_bundle(folder).sha256
    (folder / SETTINGS_FILE).write_text('trusted_tools = ["get_weather"]\n')
    assert load_bundle(folder).sha256 != first


def test_hash_ignores_folder_name_and_other_files(folder: Path, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere"
    other.mkdir()
    for name in ("rules.cedar", SETTINGS_FILE):
        (other / name).write_bytes((folder / name).read_bytes())
    (other / "README.md").write_text("notes")
    assert load_bundle(other).sha256 == load_bundle(folder).sha256


def test_several_rule_files_load_in_name_order(folder: Path) -> None:
    (folder / "a-extra.cedar").write_text(
        '@id("extra")\nforbid (principal, action, resource == Tool::"rm");\n'
    )
    assert load_bundle(folder).rule_ids == ("extra", *STARTER_IDS)


def test_settings_are_read(folder: Path) -> None:
    (folder / SETTINGS_FILE).write_text(
        'trusted_tools = ["get_weather", "search_docs"]\n'
        "[damaging]\nget_weather = false\ndelete_file = true\n"
    )
    bundle = load_bundle(folder)
    assert bundle.trusted_tools == {"get_weather", "search_docs"}
    assert bundle.damaging_overrides == {"get_weather": False, "delete_file": True}


def test_settings_file_is_optional(folder: Path) -> None:
    (folder / SETTINGS_FILE).unlink()
    bundle = load_bundle(folder)
    assert bundle.trusted_tools == frozenset()
    assert set(bundle.files) == {"rules.cedar"}


@pytest.mark.parametrize(
    ("rules", "problem"),
    [
        ("permit (principal, action, resource);", "no @id"),
        ('@id("")\npermit (principal, action, resource);', "no @id"),
        ('@id("x")\npermit (principal, action, resource', "not valid Cedar"),
        (
            '@id("x")\npermit (principal, action, resource);\n'
            '@id("x")\nforbid (principal, action, resource);',
            "more than once",
        ),
        ("// only a comment\n", "no rules"),
        ('@id("t")\npermit (principal == ?principal, action, resource);', "templates"),
    ],
)
def test_bad_rules_are_refused(folder: Path, rules: str, problem: str) -> None:
    (folder / "rules.cedar").write_text(rules)
    with pytest.raises(PolicyError, match=problem):
        load_bundle(folder)


def test_duplicate_ids_across_files_are_refused(folder: Path) -> None:
    (folder / "more.cedar").write_text('@id("allow-tool-calls")\nforbid (principal, action, resource);\n')
    with pytest.raises(PolicyError, match="more than once: allow-tool-calls"):
        load_bundle(folder)


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        ("trusted_tools = [", SETTINGS_FILE),
        ('trusted_tool = ["x"]', "unknown setting"),
        ('trusted_tools = "get_weather"', "list of tool names"),
        ('[damaging]\nget_weather = "no"', "true or false"),
    ],
)
def test_bad_settings_are_refused(folder: Path, settings: str, problem: str) -> None:
    (folder / SETTINGS_FILE).write_text(settings)
    with pytest.raises(PolicyError, match=problem):
        load_bundle(folder)


def test_missing_or_empty_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PolicyError, match="not found"):
        load_bundle(tmp_path / "nope")
    with pytest.raises(PolicyError, match=r"no \*\.cedar"):
        load_bundle(tmp_path)


def test_archive_keeps_the_exact_rulebook_under_its_hash(folder: Path, tmp_path: Path) -> None:
    bundle = load_bundle(folder)
    store = tmp_path / "bundles"
    copy = archive(bundle, store)

    assert copy == store / bundle.sha256
    assert load_bundle(copy).sha256 == bundle.sha256
    assert archive(bundle, store) == copy  # already there: left as it is
    assert [p.name for p in store.iterdir()] == [bundle.sha256]  # no temporary folders left behind
