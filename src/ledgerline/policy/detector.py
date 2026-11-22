"""Find secrets in a tool call's arguments without keeping them (ADR-011).

The policy engine never sees argument values. It sees findings: what kind of
thing was found, which pattern matched, and where in the arguments, e.g.
``secret`` / ``credential-assignment`` at ``arguments.sidenote``. A
:class:`Finding` has no field for the matched text, so a secret can't leak
through one by accident, and a dictionary key that looks secret is never
written into a path either.

Detection is a blocklist: it catches secrets that *look* like secrets. A plain
password, the contents of a file, or a value that was encoded or split across
calls gets through, and a harmless value can be flagged. That's why a finding
leads to a person's approval, not an automatic block.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

SECRET = "secret"  # noqa: S105 - the name of a finding kind, not a password

# Long strings that look random: at least this many characters...
MIN_RANDOM_LENGTH = 32
# ...with at least this many bits of Shannon entropy per character, and both a
# digit and a letter. Hex (commit hashes, UUIDs) tops out at 4.0, so it is never
# flagged. Measured on random 32-character keys, this catches about 99% of them;
# 4.5 alone missed about a third. Requiring a digit keeps long English-like
# names such as the_quick_brown_fox_jumps_over_the_lazy_dog (4.39) unflagged,
# at the cost of missing random strings made only of letters.
MIN_RANDOM_BITS = 4.2

# Keys longer than this are never written into a path.
MAX_KEY_IN_PATH = 64

# A credential value shorter than this ("token=abc") isn't treated as a secret.
MIN_CREDENTIAL_VALUE = 6

# Known secret shapes. Repetition counts are bounded where a pattern could
# otherwise retry from every position of a long string (quadratic time).
_SHAPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
)

# ``NAME=value`` or ``NAME: value`` (optionally quoted, as in JSON or a query string).
# The value is only looked at (?=…), never consumed: in "for: FAKE_API_KEY=x…" the
# match on "for" must not swallow the real assignment that follows it.
_ASSIGNMENT = re.compile(
    rf"""\b([A-Za-z][A-Za-z0-9_.-]{{0,63}})['"]?\s*[=:]\s*['"]?(?=[^\s'",;&]{{{MIN_CREDENTIAL_VALUE},}})"""
)
# Words that make a name a credential: FAKE_API_KEY, apiKey, access_token, clientSecret.
_CREDENTIAL_WORDS = ("key", "token", "secret", "password", "passwd", "pwd")
_NAME_WORDS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")

# Runs of characters that random keys are made of.
_RANDOM_RUN = re.compile(rf"[A-Za-z0-9+/=_-]{{{MIN_RANDOM_LENGTH},}}")

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True, order=True)
class Finding:
    """Something found in the arguments. Deliberately holds no part of the value."""

    kind: str  # what it is: "secret"
    detail: str  # which pattern found it, e.g. "aws-access-key"
    path: str  # where: "arguments.sidenote", "arguments.items[2]"


def _is_credential_name(name: str) -> bool:
    if name.lower() == "key":  # on its own, usually a lookup key ("key": "user:42"), not a credential
        return False
    words = (w.lower() for part in re.split(r"[_.-]", name) for w in _NAME_WORDS.findall(part))
    return any(word.endswith(cred) for word in words for cred in _CREDENTIAL_WORDS)


def _entropy(text: str) -> float:
    """Shannon entropy in bits per character."""
    counts, n = Counter(text), len(text)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _patterns_in(text: str) -> Iterator[str]:
    """The names of the patterns that match ``text``."""
    for detail, shape in _SHAPES:
        if shape.search(text):
            yield detail
    if any(_is_credential_name(m.group(1)) for m in _ASSIGNMENT.finditer(text)):
        yield "credential-assignment"
    if any(_looks_random(run) for run in _RANDOM_RUN.findall(text)):
        yield "high-randomness"


def _looks_random(run: str) -> bool:
    has_digit = any(c.isdigit() for c in run)
    has_letter = any(c.isalpha() for c in run)
    return has_digit and has_letter and _entropy(run) >= MIN_RANDOM_BITS


def _key_label(key: str, index: int, secret: bool) -> str:
    """How a dictionary key appears in a path. Suspicious or long keys are replaced by their position."""
    if secret or len(key) > MAX_KEY_IN_PATH:
        return f"[<key {index}>]"
    if _IDENTIFIER.fullmatch(key):
        return f".{key}"
    return f"[{json.dumps(key, ensure_ascii=False)}]"


def scan(arguments: Any, root: str = "arguments") -> list[Finding]:
    """Every finding in ``arguments`` (a tool call's ``params.arguments``), sorted, without duplicates.

    Walks values and dictionary keys at every depth. It uses its own stack
    rather than recursion, so deeply nested arguments can't crash it.
    """
    found: set[Finding] = set()
    stack: list[tuple[str, Any]] = [(root, arguments)]
    while stack:
        path, value = stack.pop()
        if isinstance(value, str):
            found.update(Finding(SECRET, detail, path) for detail in _patterns_in(value))
        elif isinstance(value, dict):
            for index, (key, child) in enumerate(value.items()):
                key_text = str(key)
                key_patterns = list(_patterns_in(key_text))
                child_path = path + _key_label(key_text, index, bool(key_patterns))
                found.update(Finding(SECRET, detail, child_path) for detail in key_patterns)
                # The structured form of NAME=value: {"api_key": "…"}.
                if (
                    isinstance(child, str)
                    and len(child) >= MIN_CREDENTIAL_VALUE
                    and _is_credential_name(key_text)
                ):
                    found.add(Finding(SECRET, "credential-assignment", child_path))
                stack.append((child_path, child))
        elif isinstance(value, list):
            stack.extend((f"{path}[{i}]", child) for i, child in enumerate(value))
    return sorted(found)
