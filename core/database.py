"""SQLAlchemy 2.0 engine, session factory, and connection helpers.

Engine configuration follows ``.cline/rules/05-2-db-postgresql.md``:

* driver ``psycopg`` v3 (``postgresql+psycopg://...``),
* ``pool_pre_ping=True`` so dead connections are recycled automatically,
* ``pool_size=10`` / ``max_overflow=20`` for the many client PCs (weighbridge,
  warehouse, finance) connected to one central PostgreSQL server.

The engine is created lazily through :func:`get_engine` so importing this module
never opens a socket (tests and CLI helpers stay importable without a server).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final

from sqlalchemy import Connection, Engine, create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from core.config import get_settings, mask_database_url
from core.exceptions import (
    ConfigurationError,
    DatabaseConnectionError,
    MigrationError,
)

logger = logging.getLogger(__name__)

SUPPORTED_BACKEND_NAME = "postgresql"
SUPPORTED_DRIVER_NAME = "psycopg"
POOL_SIZE = 10
MAX_OVERFLOW = 20
POOL_RECYCLE_SECONDS = 1800
CONNECT_TIMEOUT_SECONDS = 5
APPLICATION_NAME = "jembatan_timbang"

SCHEMA_REVISION_TABLE: Final = "alembic_version"
#: Alembic head the running code was written against (Task 5.5.2).
EXPECTED_SCHEMA_REVISION: Final = "c1a2b3d4e5f6"
SCHEMA_MISSING_MESSAGE: Final = (
    "Skema database belum dimigrasikan. Jalankan 'uv run alembic upgrade head' "
    "sebelum memulai aplikasi."
)
SCHEMA_STALE_MESSAGE: Final = (
    "Skema database masih revisi '{found}', aplikasi membutuhkan '{expected}'. "
    "Jalankan 'uv run alembic upgrade head' sebelum memulai aplikasi."
)
SCHEMA_READ_FAILED_MESSAGE: Final = "Revisi skema database tidak dapat dibaca."

_engine_lock = threading.Lock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def normalise_database_url(database_url: str | None = None) -> str:
    """Validate ``database_url`` and normalise it to the ``psycopg`` driver.

    Bare ``postgres://`` and ``postgresql://`` URLs are upgraded to
    ``postgresql+psycopg://``. Any other backend or driver is rejected with
    :class:`ConfigurationError`.
    """
    settings = get_settings()
    configured_url = database_url if database_url is not None else settings.database_url
    raw_url = configured_url.strip()
    if not raw_url:
        raise ConfigurationError(
            "DATABASE_URL belum diatur. Salin berkas .env.example menjadi .env "
            "lalu isi kredensial PostgreSQL."
        )
    try:
        url: URL = make_url(raw_url)
    except Exception as exc:  # noqa: BLE001 - sqlalchemy raises ArgumentError
        raise ConfigurationError(
            "Format DATABASE_URL tidak valid.",
            details=str(exc),
        ) from exc

    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername=f"{SUPPORTED_BACKEND_NAME}+{SUPPORTED_DRIVER_NAME}")
    if (
        url.get_backend_name() != SUPPORTED_BACKEND_NAME
        or url.get_driver_name() != SUPPORTED_DRIVER_NAME
    ):
        raise ConfigurationError(
            "DATABASE_URL wajib memakai driver 'psycopg' "
            "(contoh: postgresql+psycopg://user:password@host:5432/dbname).",
            details=f"driver terdeteksi: {url.drivername}",
        )
    if not url.database:
        raise ConfigurationError("DATABASE_URL wajib menyertakan nama database.")
    return url.render_as_string(hide_password=False)


def create_database_engine(
    database_url: str | None = None,
    *,
    echo: bool | None = None,
) -> Engine:
    """Create a PostgreSQL engine with the project pooling defaults."""
    url = normalise_database_url(database_url)
    settings = get_settings()
    logger.info("Creating database engine for %s", mask_database_url(url))
    return create_engine(
        url,
        echo=settings.database_echo if echo is None else echo,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_recycle=POOL_RECYCLE_SECONDS,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            "application_name": APPLICATION_NAME,
        },
    )


def get_engine() -> Engine:
    """Return the process wide engine, creating it on first use."""
    global _engine, _session_factory
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                engine = create_database_engine()
                _session_factory = sessionmaker(
                    bind=engine,
                    autoflush=False,
                    expire_on_commit=False,
                )
                _engine = engine
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the session factory bound to the shared engine."""
    get_engine()
    if _session_factory is None:  # pragma: no cover - defensive guard
        raise DatabaseConnectionError("Session factory belum siap.")
    return _session_factory


def dispose_engine() -> None:
    """Dispose the cached engine and release every pooled connection."""
    global _engine, _session_factory
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
            logger.info("Database engine disposed")
        _engine = None
        _session_factory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """Yield a transactional session: commit on success, rollback on error."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def check_connection(engine: Engine | None = None) -> bool:
    """Return ``True`` when ``SELECT 1`` succeeds against the target engine."""
    target = engine or get_engine()
    try:
        with target.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        logger.warning("Database connection check failed: %s", exc.__class__.__name__)
        return False


def verify_connection(engine: Engine | None = None) -> None:
    """Raise :class:`DatabaseConnectionError` when the server is unreachable."""
    target = engine or get_engine()
    try:
        with target.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise DatabaseConnectionError(
            "Gagal terhubung ke database PostgreSQL. Periksa jaringan dan kredensial.",
            details=mask_database_url(str(target.url)),
        ) from exc


@contextmanager
def _connect(engine: Engine) -> Iterator[Connection]:
    """Open a connection, mapping pool/network failures to a friendly error."""
    try:
        connection = engine.connect()
    except OperationalError as exc:
        raise DatabaseConnectionError(
            "Gagal terhubung ke database PostgreSQL. Periksa jaringan dan kredensial.",
            details=mask_database_url(str(engine.url)),
        ) from exc
    try:
        yield connection
    finally:
        connection.close()


def read_schema_revision(engine: Engine | None = None) -> str | None:
    """Return the Alembic revision applied to the database.

    ``None`` means the ``alembic_version`` table does not exist yet, i.e. the
    database was never migrated. An unreachable server raises
    :class:`DatabaseConnectionError`; a readable but broken schema raises
    :class:`MigrationError`.
    """
    target = engine or get_engine()
    try:
        with _connect(target) as connection:
            if not inspect(connection).has_table(SCHEMA_REVISION_TABLE):
                return None
            revision = connection.execute(
                text(f"SELECT version_num FROM {SCHEMA_REVISION_TABLE}")
            ).scalar()
    except SQLAlchemyError as exc:
        logger.warning("Schema revision read failed: %s", exc.__class__.__name__)
        raise MigrationError(SCHEMA_READ_FAILED_MESSAGE) from exc
    return str(revision) if revision else None


def verify_schema_revision(engine: Engine | None = None) -> str:
    """Raise :class:`MigrationError` unless the schema is at the code head.

    The guard keeps a freshly deployed client from ever running the new code
    against an old database (see ``.cline/roadmap.md`` Task 5.5.2).
    """
    found = read_schema_revision(engine)
    if found == EXPECTED_SCHEMA_REVISION:
        return found
    if found is None:
        raise MigrationError(SCHEMA_MISSING_MESSAGE)
    raise MigrationError(
        SCHEMA_STALE_MESSAGE.format(
            found=found, expected=EXPECTED_SCHEMA_REVISION
        )
    )

