"""Which account a sign-in is (Phase 5b slice 4, ADR-013): reading ID tokens and userinfo claims."""

from typing import Any

import pytest

from ledgerline.auth.identity import UNKNOWN, Account, from_id_token, name_from_claims
from ledgerline.auth.oauth import _safe_endpoint
from ledgerline.demo.fake_oauth import unsigned_jwt

ISSUER = "https://auth.example.com"
CLIENT = "client-123"
NOW = 1_800_000_000


def id_token(**changes: Any) -> str:
    claims = {"iss": ISSUER, "aud": CLIENT, "exp": NOW + 600, "sub": "u-42", "email": "alice@example.com"}
    claims |= changes
    return unsigned_jwt({k: v for k, v in claims.items() if v is not None})


def read(token: str) -> str | None:
    return from_id_token(token, issuer=ISSUER, client_id=CLIENT, now=NOW)


def test_an_id_token_meant_for_us_names_the_account() -> None:
    assert read(id_token()) == "alice@example.com"
    assert read(id_token(aud=["other-app", CLIENT])) == "alice@example.com"
    assert read(id_token(iss=ISSUER + "/")) == "alice@example.com"  # a root issuer, with its slash


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"iss": "https://evil.example.com"}, "issued by another server"),
        ({"iss": None}, "no issuer"),
        ({"aud": "other-app"}, "issued to another app"),
        ({"aud": ["other-app"]}, "issued to other apps"),
        ({"exp": NOW - 61}, "expired (beyond the clock skew)"),
        ({"exp": None}, "no expiry"),
        ({"exp": True}, "an expiry that isn't a number"),
    ],
)
def test_an_id_token_not_meant_for_us_is_ignored(changes: dict[str, Any], why: str) -> None:
    assert read(id_token(**changes)) is None, why


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b", "a.!!!.c", "a.bnVsbA.c", "a.W10.c"])
def test_something_that_isnt_an_id_token_is_ignored(token: str) -> None:
    assert read(token) is None


def test_the_most_readable_name_wins() -> None:
    assert name_from_claims({"sub": "u-42", "preferred_username": "alice", "email": "a@x.io"}) == "a@x.io"
    assert name_from_claims({"sub": "u-42", "email": "a@x.io", "email_verified": False}) == "u-42"
    assert name_from_claims({"sub": "u-42", "preferred_username": "alice"}) == "alice"
    assert name_from_claims({"sub": "u-42"}) == "u-42"
    assert name_from_claims({}) is None


def test_names_that_could_mislead_a_reader_are_refused() -> None:
    assert name_from_claims({"sub": "alice\x1b[2K"}) is None  # a terminal escape
    assert name_from_claims({"sub": "x" * 257}) is None
    assert name_from_claims({"preferred_username": "bad\nname", "sub": "u-42"}) == "u-42"
    assert name_from_claims({"sub": 42}) is None


def test_a_saved_account_reads_back_and_anything_odd_is_unknown() -> None:
    saved = {"account": "alice", "account_source": "userinfo"}
    assert Account.from_saved(saved) == Account("alice", "userinfo")
    assert Account.from_saved({"account": None, "account_source": None}) == UNKNOWN  # saved by slice 3
    assert Account.from_saved({"account": "alice", "account_source": "made-up"}) == UNKNOWN
    assert Account.from_saved({"account": "alice", "account_source": "none"}) == UNKNOWN
    assert Account("alice", "id_token").record() == {"account": "alice", "source": "id_token"}


@pytest.mark.parametrize(
    ("url", "safe"),
    [
        ("https://auth.example.com/userinfo", True),
        ("http://127.0.0.1:8095/userinfo", True),
        ("http://localhost/userinfo", True),
        ("http://[::1]/userinfo", True),
        ("http://auth.example.com/userinfo", False),
        ("http://10.0.0.5/userinfo", False),
        ("ftp://auth.example.com/userinfo", False),
    ],
)
def test_a_token_is_only_sent_over_https_or_to_this_machine(url: str, safe: bool) -> None:
    assert _safe_endpoint(url) is safe
