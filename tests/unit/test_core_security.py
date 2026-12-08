"""Unit tests for the PBKDF2 password/PIN helpers in ``core/security.py``."""

from __future__ import annotations

import pytest

from core import security

VALID_PASSWORD = "Rahasia#2026"
VALID_PIN = "123456"


def test_hash_password_uses_production_work_factor() -> None:
    digest = security.hash_password(VALID_PASSWORD)

    assert digest.startswith(f"{security.ALGORITHM}$600000$")
    assert VALID_PASSWORD not in digest


def test_hash_password_uses_a_unique_salt(
    fast_hashing: int,
) -> None:
    first = security.hash_password(VALID_PASSWORD)
    second = security.hash_password(VALID_PASSWORD)

    assert first != second
    assert f"${fast_hashing}$" in first


def test_verify_password_accepts_the_correct_secret(fast_hashing: int) -> None:
    digest = security.hash_password(VALID_PASSWORD)

    assert security.verify_password(VALID_PASSWORD, digest) is True


@pytest.mark.parametrize(
    "candidate",
    ["Rahasia#2025", "rahasia#2026", "", None],
)
def test_verify_password_rejects_wrong_or_empty_secret(
    fast_hashing: int, candidate: str | None
) -> None:
    digest = security.hash_password(VALID_PASSWORD)

    assert security.verify_password(candidate, digest) is False


@pytest.mark.parametrize(
    "stored_hash",
    [
        None,
        "",
        "bukan-hash",
        f"{security.ALGORITHM}$abc$salt$digest",
        f"{security.ALGORITHM}$0$salt$digest",
        "sha1$1000$salt$digest",
        f"{security.ALGORITHM}$1000$$",
    ],
)
def test_verify_secret_rejects_malformed_digests(stored_hash: str | None) -> None:
    assert security.verify_secret(VALID_PASSWORD, stored_hash) is False


def test_hash_secret_rejects_empty_secret_and_invalid_rounds() -> None:
    with pytest.raises(ValueError, match="tidak boleh kosong"):
        security.hash_secret("")
    with pytest.raises(ValueError, match="lebih besar dari nol"):
        security.hash_secret(VALID_PASSWORD, iterations=0)


@pytest.mark.parametrize("raw_password", ["", "   ", "pendek", "1234567", None])
def test_hash_password_rejects_invalid_passwords(raw_password: str | None) -> None:
    with pytest.raises(ValueError):
        security.hash_password(raw_password)  # type: ignore[arg-type]


def test_hash_password_accepts_exactly_the_minimum_length(fast_hashing: int) -> None:
    raw_password = "a" * security.PASSWORD_MIN_LENGTH

    assert security.verify_password(raw_password, security.hash_password(raw_password))


def test_hash_pin_stores_digest_and_verifies(fast_hashing: int) -> None:
    digest = security.hash_pin(VALID_PIN)

    assert digest.startswith(security.ALGORITHM)
    assert VALID_PIN not in digest
    assert security.verify_pin(VALID_PIN, digest) is True


@pytest.mark.parametrize("raw_pin", ["12345", "1234567", "12a456", "", "   ", None])
def test_hash_pin_rejects_invalid_pins(raw_pin: str | None) -> None:
    with pytest.raises(ValueError):
        security.hash_pin(raw_pin)  # type: ignore[arg-type]


def test_hash_pin_strips_surrounding_spaces(fast_hashing: int) -> None:
    digest = security.hash_pin(f"  {VALID_PIN}  ")

    assert security.verify_pin(VALID_PIN, digest) is True


def test_normalise_pin_returns_clean_digits() -> None:
    assert security.normalise_pin(" 654321 ") == "654321"


def test_verify_pin_rejects_wrong_and_invalid_pins(fast_hashing: int) -> None:
    digest = security.hash_pin(VALID_PIN)

    assert security.verify_pin("654321", digest) is False
    assert security.verify_pin("12a456", digest) is False
    assert security.verify_pin(None, digest) is False
    assert security.verify_pin(VALID_PIN, None) is False
