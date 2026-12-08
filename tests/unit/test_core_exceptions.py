"""Unit tests for the shared exception hierarchy in ``core.exceptions``."""

from __future__ import annotations

import pytest

from core import exceptions


def test_default_message_is_used_when_message_is_omitted() -> None:
    error = exceptions.ConfigurationError()

    assert error.message == "Konfigurasi aplikasi tidak valid."
    assert str(error) == "Konfigurasi aplikasi tidak valid."


def test_custom_message_and_details_are_exposed() -> None:
    error = exceptions.DatabaseConnectionError(
        "Gagal terhubung.",
        details="host=10.0.0.5",
    )

    assert error.message == "Gagal terhubung."
    assert error.details == "host=10.0.0.5"
    assert str(error) == "Gagal terhubung. (host=10.0.0.5)"


def test_base_message_defaults_when_nothing_is_provided() -> None:
    assert str(exceptions.WeighbridgeError()) == "Terjadi kesalahan pada aplikasi."


@pytest.mark.parametrize(
    "exception_class",
    [
        exceptions.ConfigurationError,
        exceptions.DatabaseError,
        exceptions.DatabaseConnectionError,
        exceptions.MigrationError,
        exceptions.DataValidationError,
        exceptions.DataNotFoundError,
        exceptions.DuplicateDataError,
        exceptions.PermissionDeniedError,
        exceptions.HardwareError,
        exceptions.ScaleConnectionError,
        exceptions.PluginError,
        exceptions.ImageStorageError,
    ],
)
def test_every_error_inherits_from_weighbridge_error(
    exception_class: type[exceptions.WeighbridgeError],
) -> None:
    assert issubclass(exception_class, exceptions.WeighbridgeError)
    assert isinstance(exception_class(), Exception)


def test_database_and_hardware_sub_hierarchies() -> None:
    assert issubclass(exceptions.DatabaseConnectionError, exceptions.DatabaseError)
    assert issubclass(exceptions.MigrationError, exceptions.DatabaseError)
    assert issubclass(exceptions.ScaleConnectionError, exceptions.HardwareError)
    assert issubclass(exceptions.PluginError, exceptions.HardwareError)


def test_all_public_errors_are_exported() -> None:
    for name in exceptions.__all__:
        assert hasattr(exceptions, name)
