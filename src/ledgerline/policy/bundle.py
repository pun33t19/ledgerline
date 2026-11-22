"""A policy folder: the rulebook Ledgerline enforces (ADR-011, ADR-012).

    ledgerline-policy/
      rules.cedar      # one or more *.cedar files; every rule needs @id("…")
      settings.toml    # trusted tools and damaging overrides (optional)

Only top-level ``*.cedar`` files and ``settings.toml`` belong to the rulebook;
anything else in the folder is ignored and not hashed.

Loading checks everything and raises :class:`PolicyError` on any problem, so a
proxy refuses to start rather than run with a broken rulebook. The rulebook's
hash, ``bundle_sha256``, goes into every ledger entry the rules decide, and a
copy of each rulebook that is used is archived under that hash, so old
decisions can be re-run against the exact rules that made them.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cedarpy

from ledgerline.pin.canonical import sha256_hex

DEFAULT_POLICY_DIR = Path("ledgerline-policy")
SETTINGS_FILE = "settings.toml"
BUNDLE_FORMAT = 1

STARTER_RULES = """\
// Ledgerline starter rulebook (ADR-011). Every rule needs a stable @id.
// Rules see facts about a call, never raw argument values:
//   principal          Agent, with attribute `user`
//   action             Action::"call_tool"
//   resource           Tool, with attribute `damaging`
//   context.finding_kinds     set of strings, e.g. ["secret"]
//   context.finding_details   set of strings, e.g. ["credential-assignment"]
//   context.session_taint     true after an untrusted tool's result
//   context.approved_by_human true only when a person approved the call
// A forbid that ends in `unless { context.approved_by_human }` means
// "needs a person's approval"; without it, the call is denied outright.

@id("allow-tool-calls")
permit (principal, action == Action::"call_tool", resource);

@id("secret-in-arguments")
forbid (principal, action == Action::"call_tool", resource)
when { context.finding_kinds.contains("secret") }
unless { context.approved_by_human };

@id("damaging-call-after-untrusted-content")
forbid (principal, action == Action::"call_tool", resource)
when { context.session_taint && resource.damaging }
unless { context.approved_by_human };
"""

STARTER_SETTINGS = """\
# Ledgerline policy settings (ADR-011). Part of the rulebook: changing this
# file changes the rulebook's hash.

# Tools whose results never taint the session. Any other tool's result does.
trusted_tools = []
# trusted_tools = ["get_weather", "search_docs"]

# Whether a tool counts as damaging, overriding the hints in its approved
# definition (damaging unless readOnlyHint is true and openWorldHint is false).
[damaging]
# get_weather = false
# delete_file = true
"""


class PolicyError(ValueError):
    """The policy folder is missing or invalid, or a decision couldn't be made."""


@dataclass(frozen=True)
class PolicyBundle:
    path: Path
    sha256: str
    rules: str  # all *.cedar files, in file-name order
    rule_ids: tuple[str, ...]
    trusted_tools: frozenset[str]
    damaging_overrides: Mapping[str, bool]
    # The exact bytes that were hashed and parsed, so the archive matches them.
    files: Mapping[str, bytes] = field(repr=False)


def _rule_ids(text: str, name: str) -> list[str]:
    """The @id of every rule in one file; raises PolicyError if a rule can't be named."""
    try:
        parsed: dict[str, Any] = json.loads(cedarpy.policies_to_json_str(text))
    except ValueError as e:
        raise PolicyError(f"{name}: not valid Cedar: {e}") from None
    if parsed.get("templates") or parsed.get("templateLinks"):
        raise PolicyError(f"{name}: policy templates aren't supported")
    ids: list[str] = []
    for position, policy in enumerate(parsed.get("staticPolicies", {}).values(), start=1):
        rule_id = (policy.get("annotations") or {}).get("id")
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise PolicyError(f'{name}: rule {position} has no @id("…") annotation')
        ids.append(rule_id)
    return ids


def _settings(data: bytes | None) -> tuple[frozenset[str], dict[str, bool]]:
    if data is None:
        return frozenset(), {}
    try:
        settings = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise PolicyError(f"{SETTINGS_FILE}: {e}") from None
    unknown = set(settings) - {"trusted_tools", "damaging"}
    if unknown:
        raise PolicyError(f"{SETTINGS_FILE}: unknown setting(s): {', '.join(sorted(unknown))}")
    trusted = settings.get("trusted_tools", [])
    if not isinstance(trusted, list) or not all(isinstance(t, str) for t in trusted):
        raise PolicyError(f"{SETTINGS_FILE}: trusted_tools must be a list of tool names")
    damaging = settings.get("damaging", {})
    if not isinstance(damaging, dict) or not all(isinstance(v, bool) for v in damaging.values()):
        raise PolicyError(f"{SETTINGS_FILE}: [damaging] entries must be true or false")
    return frozenset(trusted), dict(damaging)


def bundle_hash(files: Mapping[str, bytes]) -> str:
    """SHA-256 over the rulebook: each file's own hash, combined as RFC 8785 JSON."""
    return sha256_hex(
        {
            "format": BUNDLE_FORMAT,
            "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        }
    )


def load_bundle(path: Path = DEFAULT_POLICY_DIR) -> PolicyBundle:
    """Read and check a policy folder. Raises PolicyError if anything is wrong."""
    if not path.is_dir():
        raise PolicyError(f"{path}: policy folder not found; create one with `ledgerline policy init`")
    cedar_files = sorted(p for p in path.glob("*.cedar") if p.is_file())
    if not cedar_files:
        raise PolicyError(f"{path}: no *.cedar rule files")

    files: dict[str, bytes] = {p.name: p.read_bytes() for p in cedar_files}
    settings_path = path / SETTINGS_FILE
    if settings_path.is_file():
        files[SETTINGS_FILE] = settings_path.read_bytes()

    texts: list[str] = []
    ids: list[str] = []
    for cedar in cedar_files:
        try:
            text = files[cedar.name].decode("utf-8")
        except UnicodeDecodeError:
            raise PolicyError(f"{cedar.name}: not UTF-8 text") from None
        ids.extend(_rule_ids(text, cedar.name))
        texts.append(text)
    if not ids:
        raise PolicyError(f"{path}: the rule files contain no rules")
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise PolicyError(f"{path}: @id used more than once: {', '.join(duplicates)}")

    rules = "\n".join(texts)
    try:
        cedarpy.PolicySet.from_str(rules)  # the files must also parse together
    except ValueError as e:
        raise PolicyError(f"{path}: rules don't parse together: {e}") from None

    trusted, overrides = _settings(files.get(SETTINGS_FILE))
    return PolicyBundle(
        path=path,
        sha256=bundle_hash(files),
        rules=rules,
        rule_ids=tuple(ids),
        trusted_tools=trusted,
        damaging_overrides=overrides,
        files=files,
    )


def default_archive_dir() -> Path:
    """``~/.ledgerline/bundles``, next to the digest key (resolved when called, not at import)."""
    return Path.home() / ".ledgerline" / "bundles"


def archive(bundle: PolicyBundle, archive_dir: Path | None = None) -> Path:
    """Keep a copy of the rulebook under its hash; returns the copy's folder.

    The archive is content-addressed (like git objects), so a rulebook that is
    already there is left as it is.
    """
    archive_dir = archive_dir or default_archive_dir()
    target = archive_dir / bundle.sha256
    if target.is_dir():
        return target
    archive_dir.mkdir(parents=True, exist_ok=True)
    # Write into a temporary folder, then rename it into place in one step,
    # so a crash never leaves a half-written copy under the hash.
    tmp = Path(tempfile.mkdtemp(dir=archive_dir, prefix=f".{bundle.sha256[:12]}."))
    try:
        for name, data in bundle.files.items():
            (tmp / name).write_bytes(data)
        try:
            tmp.rename(target)
        except OSError:
            if not target.is_dir():  # someone else archiving the same rulebook is fine
                raise
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    return target


def init_folder(path: Path = DEFAULT_POLICY_DIR) -> None:
    """Create a policy folder with the starter rulebook. Never overwrites."""
    if path.exists():
        raise PolicyError(f"{path} already exists; not overwriting it")
    path.mkdir(parents=True)
    (path / "rules.cedar").write_text(STARTER_RULES, encoding="utf-8")
    (path / SETTINGS_FILE).write_text(STARTER_SETTINGS, encoding="utf-8")
