"""Unit tests for ``core.config`` (Task 0.1.1).

Covers the happy path (environment values are read), the edge case (defaults when
no environment is present) and the security requirement that credentials are
masked before they can reach a log line.
"""

from __future__ import annotations

import pytest

from core.config import Settings, get_settings, get_test_database_url, mask_database_url

TEST_DATABASE_URL = "postgresql+psycopg://app:rahasia123@10.0.0.5:5432/timbang"


def test_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("TEST_DATABASE_URL", f"{TEST_DATABASE_URL}_test")
    monkeypatch.setenv("BASE_IMAGE_URL", "//nas-timbang/images")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = Settings()

    assert settings.database_url == TEST_DATABASE_URL
    assert settings.test_database_url.endswith("_test")
    assert settings.base_image_url == "//nas-timbang/images"
    assert settings.log_level == "DEBUG"


def test_settings_defaults_without_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("DATABASE_URL", "TEST_DATABASE_URL", "BASE_IMAGE_URL"):
        monkeypatch.delenv(variable, raising=False)

    settings = Settings(_env_file=None)

    assert settings.database_url == ""
    assert settings.test_database_url == ""
    assert settings.base_image_url == ""
    assert settings.database_echo is False
    assert settings.app_name == "Jembatan Timbang"


def test_mask_database_url_hides_password() -> None:
    masked = mask_database_url(TEST_DATABASE_URL)

    assert masked == "postgresql+psycopg://app:***@10.0.0.5:5432/timbang"
    assert "rahasia123" not in masked


@pytest.mark.parametrize("value", ["", None])
def test_mask_database_url_handles_empty_value(value: str | None) -> None:
    assert mask_database_url(value) == "<empty>"


def test_mask_database_url_keeps_url_without_credentials() -> None:
    url = "postgresql+psycopg://10.0.0.5:5432/timbang"

    assert mask_database_url(url) == url


def test_mask_database_url_hides_malformed_value() -> None:
    assert mask_database_url("bukan-url-database") == "***"


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_get_test_database_url_prefers_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("TEST_DATABASE_URL", f"{TEST_DATABASE_URL}_test")
    get_settings.cache_clear()

    try:
        assert get_test_database_url() == f"{TEST_DATABASE_URL}_test"
    finally:
        get_settings.cache_clear()


def test_get_test_database_url_falls_back_to_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("TEST_DATABASE_URL", "")
    get_settings.cache_clear()

    try:
        assert get_test_database_url() == TEST_DATABASE_URL
    finally:
        get_settings.cache_clear()
