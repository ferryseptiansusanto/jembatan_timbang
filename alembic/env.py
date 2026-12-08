"""Alembic migration environment for the PostgreSQL weighbridge database.

The target URL is resolved from ``.env`` (``DATABASE_URL``) through
:mod:`core.config`, so no credential is hardcoded in ``alembic.ini``. Override
per run with ``alembic -x database_url=postgresql+psycopg://...``.

``render_as_batch`` stays ``False`` because PostgreSQL supports native ``ALTER
TABLE`` (``.cline/rules/05-2-db-postgresql.md``).
"""

from __future__ import annotations

import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import MetaData, engine_from_config, pool
from sqlalchemy.exc import SQLAlchemyError

from core.config import get_settings, mask_database_url
from core.database import CONNECT_TIMEOUT_SECONDS, normalise_database_url
from core.exceptions import ConfigurationError

config = context.config
logger = logging.getLogger("alembic.env")

if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name)


def _resolve_database_url() -> str:
    """Return the migration target URL: CLI ``-x`` -> ini value -> ``.env``."""
    candidates = [
        context.get_x_argument(as_dictionary=True).get("database_url", ""),
        config.get_main_option("sqlalchemy.url", ""),
        get_settings().database_url,
    ]
    for candidate in candidates:
        value = (candidate or "").strip()
        if value and "driver://" not in value:
            normalised_url = normalise_database_url(value)
            logger.info(
                "Running migrations against %s",
                mask_database_url(normalised_url),
            )
            return normalised_url
    raise ConfigurationError(
        "DATABASE_URL belum diatur. Isi berkas .env sebelum menjalankan "
        "migrasi Alembic."
    )


def _resolve_target_metadata() -> MetaData | None:
    """Return ``Base.metadata`` once the model layer exists (Task 0.1.2)."""
    try:
        import models  # noqa: F401  (barrel registers every model on the metadata)

        from models.base import Base
    except ImportError:
        logger.warning("models.base is not available yet; autogenerate is disabled")
        return None
    return Base.metadata


target_metadata = _resolve_target_metadata()


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL without a DBAPI connection)."""
    context.configure(
        url=_resolve_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_as_batch=False,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations with a live connection to the central PostgreSQL server."""
    database_url = _resolve_database_url()
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                render_as_batch=False,
            )

            with context.begin_transaction():
                context.run_migrations()
    except SQLAlchemyError as exc:
        raise SystemExit(
            "Migrasi dibatalkan: gagal terhubung ke database PostgreSQL "
            f"({mask_database_url(database_url)}). Periksa jaringan dan "
            "kredensial pada berkas .env."
        ) from exc
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
