"""Unit tests for ``core.database`` engine configuration (Task 0.1.1).

Happy path: a valid PostgreSQL URL builds an engine with the pooling defaults from
``.cline/rules/05-2-db-postgresql.md``. Edge case: bare ``postgres://`` URLs are
upgraded to the ``psycopg`` driver. Negative cases: empty, non PostgreSQL, legacy
``psycopg2`` drivers, and URLs without a database name are rejected, and an
unreachable server raises a friendly error without leaking the password.
"""

from __future__ import annotations

import pytest

from core.database import (
    MAX_OVERFLOW,
    POOL_SIZE,
    check_connection,
    create_database_engine,
    normalise_database_url,
    verify_connection,
)
from core.exceptions import ConfigurationError, DatabaseConnectionError

POSTGRES_URL = "postgresql+psycopg://weigh:rahasia@127.0.0.1:5432/timbang"
UNREACHABLE_URL = "postgresql+psycopg://weigh:rahasia@127.0.0.1:1/timbang"


def test_engine_applies_postgresql_pool_defaults() -> None:
    engine = create_database_engine(POSTGRES_URL, echo=False)
    try:
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg"
        assert engine.pool.size() == POOL_SIZE == 10
        assert engine.pool._max_overflow == MAX_OVERFLOW == 20
        assert engine.pool._pre_ping is True
    finally:
        engine.dispose()


def test_engine_creation_does_not_open_a_connection() -> None:
    engine = create_database_engine(POSTGRES_URL)
    try:
        assert engine.pool.checkedout() == 0
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "raw_url",
    [
        "postgres://weigh:rahasia@127.0.0.1:5432/timbang",
        "postgresql://weigh:rahasia@127.0.0.1:5432/timbang",
    ],
)
def test_bare_postgres_urls_are_upgraded_to_psycopg(raw_url: str) -> None:
    assert normalise_database_url(raw_url).startswith("postgresql+psycopg://")


def test_psycopg_url_is_kept_as_is() -> None:
    assert normalise_database_url(POSTGRES_URL) == POSTGRES_URL


def test_empty_url_raises_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        normalise_database_url("   ")

    assert "DATABASE_URL belum diatur" in str(exc_info.value)


def test_non_postgresql_backend_is_rejected() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        normalise_database_url("mysql+pymysql://weigh:rahasia@127.0.0.1:3306/timbang")

    assert "driver 'psycopg'" in str(exc_info.value)


def test_legacy_psycopg2_driver_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        normalise_database_url(
            "postgresql+psycopg2://weigh:rahasia@127.0.0.1:5432/timbang"
        )


def test_url_without_database_name_is_rejected() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        normalise_database_url("postgresql+psycopg://weigh:rahasia@127.0.0.1:5432")

    assert "nama database" in str(exc_info.value)


def test_malformed_url_is_rejected() -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        normalise_database_url("127.0.0.1:5432/timbang")

    assert "tidak valid" in str(exc_info.value) or "wajib memakai driver" in str(
        exc_info.value
    )


def test_check_connection_returns_false_when_server_unreachable() -> None:
    engine = create_database_engine(UNREACHABLE_URL)
    try:
        assert check_connection(engine) is False
    finally:
        engine.dispose()


def test_verify_connection_raises_friendly_error_and_masks_password() -> None:
    engine = create_database_engine(UNREACHABLE_URL)
    try:
        with pytest.raises(DatabaseConnectionError) as exc_info:
            verify_connection(engine)

        message = str(exc_info.value)
        assert "Gagal terhubung ke database PostgreSQL" in message
        assert "rahasia" not in message
        assert "***" in message
    finally:
        engine.dispose()
