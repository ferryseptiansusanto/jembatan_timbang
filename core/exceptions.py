"""Application-wide exception hierarchy.

Every custom exception raised inside the ``core``, ``hardware``, ``models``, and
``modules`` layers derives from :class:`WeighbridgeError`, so the Coordinator
layer can translate one family of errors into a user friendly
``state.error_message`` without leaking driver or SQLAlchemy details.

Business rule violations that are plain data problems keep using
``ValueError`` with an Indonesian message (see ``.cline/rules/01-python-style.md``).
"""

from __future__ import annotations

__all__ = [
    "WeighbridgeError",
    "ConfigurationError",
    "DatabaseError",
    "DatabaseConnectionError",
    "MigrationError",
    "DataValidationError",
    "DataNotFoundError",
    "DuplicateDataError",
    "PermissionDeniedError",
    "HardwareError",
    "ScaleConnectionError",
    "PluginError",
    "ImageStorageError",
    "BackupError",
    "ReportError",
]


class WeighbridgeError(Exception):
    """Base class for every recoverable application error."""

    default_message = "Terjadi kesalahan pada aplikasi."

    def __init__(
        self,
        message: str | None = None,
        *,
        details: str | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        super().__init__(self.message)

    def __str__(self) -> str:
        if self.details:
            return f"{self.message} ({self.details})"
        return self.message


class ConfigurationError(WeighbridgeError):
    """Raised when environment configuration is missing or invalid."""

    default_message = "Konfigurasi aplikasi tidak valid."


class DatabaseError(WeighbridgeError):
    """Raised for unrecoverable database problems."""

    default_message = "Terjadi kesalahan pada database."


class DatabaseConnectionError(DatabaseError):
    """Raised when the PostgreSQL server cannot be reached."""

    default_message = "Gagal terhubung ke database PostgreSQL."


class MigrationError(DatabaseError):
    """Raised when an Alembic migration cannot be applied or reverted."""

    default_message = "Migrasi database gagal dijalankan."


class DataValidationError(WeighbridgeError):
    """Raised when submitted data violates a business rule."""

    default_message = "Data yang dimasukkan tidak valid."


class DataNotFoundError(WeighbridgeError):
    """Raised when a requested record does not exist."""

    default_message = "Data yang diminta tidak ditemukan."


class DuplicateDataError(WeighbridgeError):
    """Raised when a record violates a unique constraint."""

    default_message = "Data sudah ada, silakan gunakan nilai lain."


class PermissionDeniedError(WeighbridgeError):
    """Raised when the current role is not allowed to perform an action."""

    default_message = "Anda tidak memiliki hak akses untuk tindakan ini."


class HardwareError(WeighbridgeError):
    """Base class for hardware related failures."""

    default_message = "Terjadi kesalahan pada perangkat keras."


class ScaleConnectionError(HardwareError):
    """Raised when the scale indicator (RS232) cannot be reached."""

    default_message = "Koneksi ke indikator timbangan terputus."


class PluginError(HardwareError):
    """Raised when an optional hardware plugin fails to run."""

    default_message = "Plugin perangkat keras gagal dijalankan."


class ImageStorageError(WeighbridgeError):
    """Raised when a photo cannot be stored on the shared image storage."""

    default_message = "Gagal menyimpan berkas gambar."


class BackupError(WeighbridgeError):
    """Raised when the ``File > Export Backup Data`` file cannot be written."""

    default_message = "Gagal membuat berkas cadangan data."


class ReportError(WeighbridgeError):
    """Raised when a receipt or recap file (PDF/Excel) cannot be written."""

    default_message = "Gagal membuat berkas laporan."
