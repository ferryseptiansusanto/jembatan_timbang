"""Environment driven application configuration.

All credentials (``DATABASE_URL``, ``TEST_DATABASE_URL``) and environment
settings live in the ``.env`` file at the project root and are read through
``pydantic-settings``. Values are never printed to logs; use
:func:`mask_database_url` whenever a database URL must be logged.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Typed application settings sourced from environment variables."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Jembatan Timbang"
    app_version: str = "0.1.0"
    log_level: str = "INFO"
    database_url: str = ""
    test_database_url: str = ""
    database_echo: bool = False
    base_image_url: str = ""
    # Direktori tujuan fitur ``File > Export Backup Data``. Kosong berarti
    # ``<project_root>/backups`` (dibuat otomatis saat ekspor pertama).
    backup_dir: str = ""

    # --- Indikator timbangan RS232 (bootstrap sebelum ScaleConfig DB) --------
    # Nilai ini hanya menjadi konfigurasi awal; modul Settings (Task 1.2.1)
    # menimpanya dari tabel ``scale_configs``. Bila ``scale_com_port`` kosong
    # atau ``scale_simulator`` aktif, pembaca timbangan memakai mode Simulator.
    # ``scale_data_bits``/``scale_parity``/``scale_stop_bits``/``scale_flow_control``
    # memungkinkan indikator lama yang memakai 7-E-1 tetap terbaca.
    scale_com_port: str = ""
    scale_baudrate: int = 9600
    scale_data_bits: int = 8
    scale_parity: str = "N"
    scale_stop_bits: str = "1"
    scale_flow_control: str = "NONE"
    scale_simulator: bool = False


    # --- Akun administrator bawaan (dipakai oleh core.seeder) ---------------
    default_admin_username: str = "admin"
    default_admin_full_name: str = "Administrator"
    default_admin_password: str = "Admin#12345"
    default_admin_pin: str = "123456"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached :class:`Settings` instance (read once per process)."""
    settings = Settings()
    logger.debug(
        "Settings loaded from %s (database_url=%s)",
        ENV_FILE,
        mask_database_url(settings.database_url),
    )
    return settings


def get_test_database_url() -> str:
    """Return the isolated PostgreSQL URL used by the automated test suite."""
    settings = get_settings()
    return (settings.test_database_url or settings.database_url).strip()


def mask_database_url(database_url: str | None) -> str:
    """Return a log safe representation of ``database_url``.

    The password portion is replaced by ``***`` so credentials never reach log
    files, error messages, or tracebacks.
    """
    if not database_url:
        return "<empty>"
    scheme, separator, remainder = database_url.partition("://")
    if not separator:
        return "***"
    credentials, at_sign, host_part = remainder.rpartition("@")
    if not at_sign:
        return database_url
    user, _, _password = credentials.partition(":")
    return f"{scheme}://{user}:***@{host_part}"
