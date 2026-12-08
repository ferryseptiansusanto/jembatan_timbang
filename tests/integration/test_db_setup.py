"""Integration tests for the PostgreSQL engine configuration (Task 0.1.1).

All tests use the isolated test database from ``TEST_DATABASE_URL`` through the
fixtures in ``tests/conftest.py`` and are skipped when that database is not
reachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from core import database as database_module
from core.database import (
    MAX_OVERFLOW,
    POOL_SIZE,
    check_connection,
    dispose_engine,
    get_engine,
    get_session_factory,
    session_scope,
    verify_connection,
)

pytestmark = pytest.mark.integration

PROBE_TABLE = "t0_1_1_session_probe"


def test_engine_connects_to_postgresql(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        version = connection.execute(text("SELECT version()")).scalar_one()

    assert isinstance(version, str)
    assert version.startswith("PostgreSQL")


def test_select_one_returns_one(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


def test_check_and_verify_connection_succeed(db_engine: Engine) -> None:
    assert check_connection(db_engine) is True
    verify_connection(db_engine)


def test_pool_defaults_match_postgresql_rule(db_engine: Engine) -> None:
    assert db_engine.dialect.driver == "psycopg"
    assert db_engine.pool.size() == POOL_SIZE == 10
    assert db_engine.pool._max_overflow == MAX_OVERFLOW == 20
    assert db_engine.pool._pre_ping is True


def test_session_fixture_is_usable_for_queries(db_session: Session) -> None:
    db_session.execute(
        text("CREATE TEMPORARY TABLE probe_t0_1_1 (value integer) ON COMMIT DROP")
    )
    db_session.execute(text("INSERT INTO probe_t0_1_1 (value) VALUES (42)"))

    assert db_session.execute(
        text("SELECT count(*) FROM probe_t0_1_1")
    ).scalar_one() == 1


def test_rollback_discards_transaction_changes(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(
            text("CREATE TEMPORARY TABLE probe_rollback (value integer) ON COMMIT DROP")
        )
        connection.execute(text("INSERT INTO probe_rollback (value) VALUES (1)"))
        assert (
            connection.execute(text("SELECT count(*) FROM probe_rollback")).scalar_one()
            == 1
        )

        transaction.rollback()

        assert connection.execute(
            text("SELECT to_regclass('pg_temp.probe_rollback')")
        ).scalar() is None


@pytest.fixture
def shared_engine(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Engine]:
    """Point the process wide engine helpers at the isolated test database."""
    monkeypatch.setattr(
        database_module,
        "get_settings",
        lambda: SimpleNamespace(database_url=test_database_url, database_echo=False),
    )
    dispose_engine()
    yield get_engine()
    dispose_engine()


@pytest.fixture
def probe_table(shared_engine: Engine) -> Iterator[str]:
    """Create the scratch table used by the ``session_scope`` tests."""
    with session_scope() as session:
        session.execute(
            text(f"CREATE TABLE IF NOT EXISTS {PROBE_TABLE} (value integer)")
        )
    yield PROBE_TABLE
    with session_scope() as session:
        session.execute(text(f"DROP TABLE IF EXISTS {PROBE_TABLE}"))


def test_get_engine_and_session_factory_are_cached(shared_engine: Engine) -> None:
    assert get_engine() is shared_engine
    assert get_session_factory() is get_session_factory()
    assert get_session_factory().kw["bind"] is shared_engine


def test_dispose_engine_releases_and_rebuilds_engine(shared_engine: Engine) -> None:
    dispose_engine()

    rebuilt = get_engine()

    assert rebuilt is not shared_engine


def test_session_scope_commits_changes(
    shared_engine: Engine, probe_table: str
) -> None:
    with session_scope() as session:
        session.execute(text(f"INSERT INTO {probe_table} (value) VALUES (7)"))

    with session_scope() as session:
        total = session.execute(
            text(f"SELECT count(*) FROM {probe_table}")
        ).scalar_one()

    assert total == 1


def test_session_scope_rolls_back_on_error(
    shared_engine: Engine, probe_table: str
) -> None:
    with pytest.raises(RuntimeError):
        with session_scope() as session:
            session.execute(text(f"INSERT INTO {probe_table} (value) VALUES (9)"))
            raise RuntimeError("kegagalan simulasi")

    with session_scope() as session:
        total = session.execute(
            text(f"SELECT count(*) FROM {probe_table}")
        ).scalar_one()

    assert total == 0

