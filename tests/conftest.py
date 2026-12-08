"""Shared pytest fixtures for the Jembatan Timbang test suite.

Database fixtures follow ``.cline/rules/05-2-db-postgresql.md``: an isolated
test PostgreSQL database (``TEST_DATABASE_URL``) is used and every test case runs
inside a transaction that is rolled back afterwards, so tests stay fast and never
leak data between cases. When no reachable test database is configured, the
database dependent tests are skipped with an actionable Indonesian message
instead of failing.

Hardware fixtures (serial reader, CCTV, gate, RFID/ANPR mocks) are added together
with Task 1.1.1.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core import security
from core.config import get_settings
from core.database import create_database_engine
from hardware.serial_reader import (
    MODE_SERIAL,
    MODE_SIMULATOR,
    ScaleReader,
    ScaleReaderConfig,
)
from tests.fakes import FakeSerialFactory

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"
ALEMBIC_SCRIPT_LOCATION = PROJECT_ROOT / "alembic"
PLACEHOLDER_PASSWORD = "CHANGE_ME"


def resolve_test_database_url() -> str | None:
    """Return the configured test database URL, or ``None`` when unusable."""
    settings = get_settings()
    database_url = (settings.test_database_url or settings.database_url).strip()
    if not database_url or PLACEHOLDER_PASSWORD in database_url:
        return None
    return database_url


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Session wide test PostgreSQL URL; skips the test when unreachable."""
    database_url = resolve_test_database_url()
    if database_url is None:
        pytest.skip(
            "TEST_DATABASE_URL belum diisi pada berkas .env. Salin .env.example "
            "menjadi .env lalu isi kredensial PostgreSQL pengujian."
        )

    engine = create_database_engine(database_url)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        pytest.skip(
            "Database pengujian tidak dapat dihubungi "
            f"({exc.__class__.__name__}). Periksa DATABASE_URL/TEST_DATABASE_URL."
        )
    finally:
        engine.dispose()
    return database_url


@pytest.fixture(scope="session")
def db_engine(test_database_url: str) -> Iterator[Engine]:
    """Engine bound to the test database, disposed at the end of the session."""
    engine = create_database_engine(test_database_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    """Session wrapped in a transaction that is always rolled back afterwards."""
    connection = db_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def alembic_config(test_database_url: str) -> Config:
    """Alembic configuration pointed at the isolated test database."""
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_SCRIPT_LOCATION))
    config.set_main_option("sqlalchemy.url", test_database_url)
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture
def fast_hashing(monkeypatch: pytest.MonkeyPatch) -> int:
    """Lower the PBKDF2 work factor so credential tests stay fast.

    Production keeps ``core.security.ITERATIONS`` (600 000 rounds); the stored
    digest records the round count, so verification is unaffected.
    """
    rounds = 1_000
    monkeypatch.setattr(security, "ITERATIONS", rounds)
    return rounds


# ---------------------------------------------------------------------------
# Hardware fixtures (Task 1.1.1 — RS232 scale reader)
# ---------------------------------------------------------------------------
@pytest.fixture
def fake_serial_factory() -> FakeSerialFactory:
    """Callable replacement for ``serial.Serial`` returning an in-memory port."""
    return FakeSerialFactory()


@pytest.fixture
def scale_reader(fake_serial_factory: FakeSerialFactory) -> Iterator[ScaleReader]:
    """Serial mode reader bound to a fake COM port; always closed afterwards."""
    reader = ScaleReader(
        ScaleReaderConfig(
            mode=MODE_SERIAL,
            com_port="COM3",
            baudrate=9600,
            reconnect_interval_s=0.0,
            stability_samples=1,
        ),
        serial_factory=fake_serial_factory,
    )
    try:
        yield reader
    finally:
        reader.close()


@pytest.fixture
def simulator_reader() -> ScaleReader:
    """Deterministic Simulator mode reader (no hardware required)."""
    return ScaleReader(
        ScaleReaderConfig(
            mode=MODE_SIMULATOR,
            simulator_weight_kg=Decimal("14520.00"),
            simulator_seed=2026,
            stability_samples=1,
            poll_interval_s=0.01,
        )
    )

