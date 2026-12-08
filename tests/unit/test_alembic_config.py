"""Unit tests for the Alembic configuration (no database connection needed).

Verifies the standard ``render_as_batch=False`` setup, that ``alembic.ini`` never
stores credentials, and that the offline SQL rendering path of ``alembic/env.py``
works without a running PostgreSQL server.
"""

from __future__ import annotations

import configparser
import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.util import CommandError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"
ALEMBIC_ENV = PROJECT_ROOT / "alembic" / "env.py"
OFFLINE_URL = "postgresql+psycopg://weigh:rahasia@127.0.0.1:5432/timbang"


def _read_ini() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(ALEMBIC_INI, encoding="utf-8")
    return parser


def _offline_config() -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", OFFLINE_URL)
    config.attributes["configure_logger"] = False
    config.output_buffer = io.StringIO()
    return config


def test_ini_does_not_store_credentials() -> None:
    assert _read_ini().get("alembic", "sqlalchemy.url", fallback="").strip() == ""


def test_ini_uses_standard_alembic_locations() -> None:
    parser = _read_ini()

    assert parser.get("alembic", "script_location").endswith("alembic")
    assert parser.get("alembic", "prepend_sys_path").strip() == "."
    assert parser.get("alembic", "path_separator").strip() == "os"


def test_env_py_disables_batch_rendering_for_postgresql() -> None:
    source = ALEMBIC_ENV.read_text(encoding="utf-8")

    assert "render_as_batch=False" in source
    assert "models.base" in source


def test_offline_upgrade_head_runs_without_database() -> None:
    config = _offline_config()

    command.upgrade(config, "head", sql=True)

    assert "Traceback" not in config.output_buffer.getvalue()


def test_offline_downgrade_requires_explicit_revision_range() -> None:
    config = _offline_config()

    # Alembic guards --sql mode: downgrade must specify "<fromrev>:<torev>".
    with pytest.raises(CommandError):
        command.downgrade(config, "base", sql=True)
