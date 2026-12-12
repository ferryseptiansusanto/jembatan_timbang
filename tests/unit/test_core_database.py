"""Unit tests for ``core.database`` engine configuration (Task 0.1.1).

Happy path: a valid PostgreSQL URL builds an engine with the pooling defaults from
``.cline/rules/05-2-db-postgresql.md``. Edge case: bare ``postgres://`` URLs are
upgraded to the ``psycopg`` driver. Negative cases: empty, non PostgreSQL, legacy
``psycopg2`` drivers, and URLs without a database name are rejected, and an
unreachable server raises a friendly error without leaking the password.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text

from core.database import (
    EXPECTED_SCHEMA_REVISION,
    MAX_OVERFLOW,
    POOL_SIZE,
    SCHEMA_READ_FAILED_MESSAGE,
    check_connection,
    create_database_engine,
    normalise_database_url,
    read_schema_revision,
    verify_connection,
    verify_schema_revision,
)
from core.exceptions import (
    ConfigurationError,
    DatabaseConnectionError,
    MigrationError,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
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


# ---------------------------------------------------------------------------
# Schema revision guard (Task 5.5.2)
# ---------------------------------------------------------------------------
@pytest.fixture
def sqlite_engine() -> Iterator[Engine]:
    """In-memory engine standing in for the ``alembic_version`` table."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    try:
        yield engine
    finally:
        engine.dispose()


def test_read_schema_revision_returns_none_without_the_table(
    sqlite_engine: Engine,
) -> None:
    assert read_schema_revision(sqlite_engine) is None


def test_read_schema_revision_returns_the_stored_revision(
    sqlite_engine: Engine,
) -> None:
    _write_version(sqlite_engine, EXPECTED_SCHEMA_REVISION)

    assert read_schema_revision(sqlite_engine) == EXPECTED_SCHEMA_REVISION


def test_verify_schema_revision_accepts_the_expected_head(
    sqlite_engine: Engine,
) -> None:
    _write_version(sqlite_engine, EXPECTED_SCHEMA_REVISION)

    assert verify_schema_revision(sqlite_engine) == EXPECTED_SCHEMA_REVISION


def test_verify_schema_revision_rejects_a_missing_schema(
    sqlite_engine: Engine,
) -> None:
    with pytest.raises(MigrationError) as exc_info:
        verify_schema_revision(sqlite_engine)

    assert "belum dimigrasikan" in str(exc_info.value)
    assert "alembic upgrade head" in str(exc_info.value)


def test_verify_schema_revision_rejects_a_stale_schema(
    sqlite_engine: Engine,
) -> None:
    _write_version(sqlite_engine, "b7f1c2d3e4a5")

    with pytest.raises(MigrationError) as exc_info:
        verify_schema_revision(sqlite_engine)

    message = str(exc_info.value)
    assert "b7f1c2d3e4a5" in message
    assert EXPECTED_SCHEMA_REVISION in message


def test_verify_schema_revision_translates_a_broken_table(
    sqlite_engine: Engine,
) -> None:
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (noted TEXT)"))
        connection.execute(text("INSERT INTO alembic_version VALUES ('x')"))

    with pytest.raises(MigrationError) as exc_info:
        verify_schema_revision(sqlite_engine)

    assert SCHEMA_READ_FAILED_MESSAGE in str(exc_info.value)


def test_expected_schema_revision_is_the_packaged_alembic_head() -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location", str(PROJECT_ROOT / "alembic")
    )

    assert ScriptDirectory.from_config(config).get_heads() == [
        EXPECTED_SCHEMA_REVISION
    ]


def test_read_schema_revision_maps_an_unreachable_server_to_a_friendly_error(
) -> None:
    engine = create_database_engine(UNREACHABLE_URL)
    try:
        with pytest.raises(DatabaseConnectionError) as exc_info:
            read_schema_revision(engine)

        assert "rahasia" not in str(exc_info.value)
    finally:
        engine.dispose()


def _write_version(engine: Engine, revision: str) -> None:
    """Create the ``alembic_version`` table holding ``revision``."""
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num TEXT)"))
        connection.execute(
            text("INSERT INTO alembic_version VALUES (:revision)"),
            {"revision": revision},
        )
