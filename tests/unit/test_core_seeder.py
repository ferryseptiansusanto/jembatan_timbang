"""Unit tests for the ``core.seeder`` CLI wrapper (no database required)."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import OperationalError

from core import seeder


def test_main_returns_success_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seeder, "seed_default_admin", lambda: True)
    monkeypatch.setattr(seeder, "seed_default_cameras", lambda: 3)

    assert seeder.main() == 0


def test_main_seeds_the_cameras_after_the_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(
        seeder, "seed_default_admin", lambda: calls.append("admin") or True
    )
    monkeypatch.setattr(
        seeder, "seed_default_cameras", lambda: calls.append("cameras") or 3
    )

    assert seeder.main() == 0
    assert calls == ["admin", "cameras"]


def test_main_returns_failure_code_on_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_validation_error() -> bool:
        raise ValueError("PIN harus tepat 6 digit angka.")

    monkeypatch.setattr(seeder, "seed_default_admin", _raise_validation_error)

    assert seeder.main() == 1


def test_main_returns_failure_code_on_database_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_database_error() -> bool:
        raise OperationalError("SELECT 1", {}, Exception("koneksi terputus"))

    monkeypatch.setattr(seeder, "seed_default_admin", _raise_database_error)

    assert seeder.main() == 1


def test_resolve_credentials_falls_back_to_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = seeder.get_settings()
    monkeypatch.setattr(settings, "default_admin_username", "")
    monkeypatch.setattr(settings, "default_admin_full_name", "")
    monkeypatch.setattr(settings, "default_admin_password", "")
    monkeypatch.setattr(settings, "default_admin_pin", "")

    username, full_name, password, pin = seeder._resolve_credentials()

    assert username == seeder.FALLBACK_USERNAME
    assert full_name == seeder.FALLBACK_FULL_NAME
    assert password == seeder.FALLBACK_PASSWORD
    assert pin == seeder.FALLBACK_PIN


def test_seed_default_admin_opens_its_own_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeScope:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *_exc: object) -> bool:
            return False

    captured: dict[str, object] = {}

    def _fake_create(session: object, **kwargs: object) -> bool:
        captured["session"] = session
        captured.update(kwargs)
        return True

    monkeypatch.setattr(seeder, "session_scope", lambda: _FakeScope())
    monkeypatch.setattr(seeder, "_create_admin_if_missing", _fake_create)

    assert seeder.seed_default_admin() is True
    assert captured["username"] == seeder.get_settings().default_admin_username


def test_resolve_credentials_rejects_blank_username(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = seeder.get_settings()
    monkeypatch.setattr(settings, "default_admin_username", "   ")

    with pytest.raises(seeder.ConfigurationError, match="DEFAULT_ADMIN_USERNAME"):
        seeder._resolve_credentials()
