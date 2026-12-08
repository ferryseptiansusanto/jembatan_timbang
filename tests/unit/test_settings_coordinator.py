"""Unit tests for ``modules.settings.settings_coordinator`` (Task T1.2.1).

Covers the happy path (open/reload/save through the stub Logic), the edge cases
(unauthorised menu access, background failures) and the negative cases (Database
error, ``BackupError``, rejected password change) without any GUI window.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import flet as ft
import pytest

from core import permissions
from core.app_coordinator import (
    FILE_ACTION_CHANGE_PASSWORD,
    FILE_ACTION_EXPORT_BACKUP,
    FILE_ACTION_LOCK,
    LOCKED_MENU_TITLE,
)
from core.exceptions import BackupError, DatabaseError
from modules.settings import settings_coordinator as coordinator_module
from modules.settings.settings_coordinator import (
    BACKUP_FAILED_MESSAGE,
    BACKUP_SUCCESS_TITLE,
    LOAD_FAILED_MESSAGE,
    NOT_LOGGED_IN_TITLE,
    PASSWORD_FAILED_MESSAGE,
    PASSWORD_SUCCESS_TITLE,
    SAVE_FAILED_MESSAGE,
    SettingsCoordinator,
)
from modules.settings.settings_state import (
    FIELD_COM_PORT,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    SettingsState,
)
from tests.fakes import StubSettingsLogic


def _sign_in(coordinator: SettingsCoordinator, *, user_id: int = 7) -> None:
    """Mount the shell as an authenticated administrator."""
    coordinator.app.show_shell(
        full_name="Administrator",
        role=permissions.ROLE_ADMIN,
        user_id=user_id,
    )


def test_start_registers_the_menu_view_and_file_actions(
    settings_coordinator: SettingsCoordinator,
) -> None:
    settings_coordinator.start()

    assert permissions.MENU_SETTINGS in settings_coordinator.app._menu_renderers
    assert (
        settings_coordinator.handle_file_action
        in settings_coordinator.app._file_action_handlers
    )
    assert settings_coordinator.handle_close in settings_coordinator.app._close_handlers


def test_current_user_id_follows_the_shell_session(
    settings_coordinator: SettingsCoordinator,
) -> None:
    assert settings_coordinator.current_user_id is None

    _sign_in(settings_coordinator, user_id=12)

    assert settings_coordinator.current_user_id == 12


def test_open_settings_renders_the_panel_and_loads_the_config(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    settings_coordinator.start()
    _sign_in(settings_coordinator)

    settings_coordinator.app.open_menu(permissions.MENU_SETTINGS)

    assert settings_coordinator.app._content.content is settings_coordinator.view.root
    assert stub_settings_logic.load_calls == 1
    assert settings_state.com_port == "COM3"
    assert settings_state.valid_threshold_display == "250,00"
    assert fake_page.updates > 0


def test_open_settings_is_blocked_for_operators(
    settings_coordinator: SettingsCoordinator,
    fake_page: Any,
) -> None:
    settings_coordinator.app.show_shell(
        full_name="Operator Satu",
        role=permissions.ROLE_OPERATOR,
        user_id=2,
    )

    control = settings_coordinator.open_settings()

    assert isinstance(control, ft.Container)
    assert settings_coordinator.app.state.active_menu == permissions.MENU_TRANSAKSI
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == LOCKED_MENU_TITLE


def test_load_settings_reports_a_database_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.load_error = DatabaseError("Gagal terhubung ke database.")
    _sign_in(settings_coordinator)

    settings_coordinator.open_settings()

    assert "Gagal terhubung ke database." in settings_state.error_message
    assert settings_state.is_loading is False


def test_load_settings_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.load_error = RuntimeError("boom")
    _sign_in(settings_coordinator)

    settings_coordinator.open_settings()

    assert settings_state.error_message == LOAD_FAILED_MESSAGE


def test_update_input_previews_the_thresholds(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator)
    settings_coordinator.open_settings()
    preview_calls_before = stub_settings_logic.preview_calls

    settings_coordinator.update_input(FIELD_COM_PORT, "COM4")

    assert settings_state.com_port == "COM4"
    assert settings_state.valid_threshold_display == "250,00"
    assert stub_settings_logic.preview_calls > preview_calls_before


def test_update_input_ignores_unknown_fields(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
) -> None:
    settings_coordinator.update_input("kolom_aneh", "x")

    assert settings_state.com_port == ""


def test_save_settings_passes_the_current_user(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator, user_id=21)

    settings_coordinator.save_settings()

    assert stub_settings_logic.save_calls == [21]
    assert settings_state.is_saving is False
    assert settings_state.success_message


def test_save_settings_reports_unexpected_errors(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_error = RuntimeError("boom")

    settings_coordinator.save_settings()

    assert settings_state.error_message == SAVE_FAILED_MESSAGE
    assert settings_state.is_saving is False


# ---------------------------------------------------------------------------
# File > Export Backup Data
# ---------------------------------------------------------------------------
def test_export_backup_shows_the_result_dialog(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    _sign_in(settings_coordinator, user_id=9)

    settings_coordinator.export_backup()

    assert stub_settings_logic.backup_calls == [9]
    assert settings_state.is_backing_up is False
    assert settings_state.last_backup_name.startswith("backup-")
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == BACKUP_SUCCESS_TITLE


def test_export_backup_reports_a_backup_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    stub_settings_logic.backup_error = BackupError(
        "Gagal membuat berkas cadangan data."
    )

    settings_coordinator.export_backup()

    assert settings_state.error_message.startswith("Gagal membuat berkas cadangan")
    assert fake_page.dialogs == []
    assert settings_state.is_backing_up is False


def test_export_backup_translates_unexpected_errors(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.backup_error = RuntimeError("boom")

    settings_coordinator.export_backup()

    assert settings_state.error_message == BACKUP_FAILED_MESSAGE


# ---------------------------------------------------------------------------
# File > Ganti Password
# ---------------------------------------------------------------------------
def test_open_change_password_requires_a_session(
    settings_coordinator: SettingsCoordinator,
    fake_page: Any,
) -> None:
    settings_coordinator.open_change_password()

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == NOT_LOGGED_IN_TITLE


def test_open_change_password_shows_the_dialog(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    fake_page: Any,
) -> None:
    _sign_in(settings_coordinator)

    settings_coordinator.open_change_password()

    assert settings_state.is_password_dialog_open is True
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert settings_coordinator.view.password_dialog is dialog


def test_cancel_change_password_wipes_the_secrets(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    fake_page: Any,
) -> None:
    _sign_in(settings_coordinator)
    settings_coordinator.open_change_password()
    settings_coordinator.update_password_input(PASSWORD_FIELD_CURRENT, "Rahasia#1")

    settings_coordinator.cancel_change_password()

    assert settings_state.is_password_dialog_open is False
    assert settings_state.has_password_secret is False
    assert fake_page.dialogs == []


def test_submit_change_password_reports_success(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    _sign_in(settings_coordinator, user_id=4)
    settings_coordinator.open_change_password()
    settings_coordinator.update_password_input(PASSWORD_FIELD_CURRENT, "Rahasia#1")
    settings_coordinator.update_password_input(PASSWORD_FIELD_NEW, "Rahasia#2")
    settings_coordinator.update_password_input(PASSWORD_FIELD_CONFIRM, "Rahasia#2")

    settings_coordinator.submit_change_password()

    assert stub_settings_logic.password_calls == [
        (4, "Rahasia#1", "Rahasia#2", "Rahasia#2")
    ]
    assert settings_state.is_changing_password is False
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == PASSWORD_SUCCESS_TITLE


def test_submit_change_password_shows_the_rejection(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    stub_settings_logic.password_result = False
    _sign_in(settings_coordinator)
    settings_coordinator.open_change_password()
    for name in (
        PASSWORD_FIELD_CURRENT,
        PASSWORD_FIELD_NEW,
        PASSWORD_FIELD_CONFIRM,
    ):
        settings_coordinator.update_password_input(name, "Rahasia#1")

    settings_coordinator.submit_change_password()

    assert settings_state.password_error_message == "Password lama salah."
    assert settings_coordinator.view._password_error.visible is True
    assert fake_page.dialogs


def test_submit_change_password_translates_unexpected_errors(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.password_error = RuntimeError("boom")
    _sign_in(settings_coordinator)
    settings_coordinator.open_change_password()

    settings_coordinator.submit_change_password()

    assert settings_state.password_error_message == PASSWORD_FAILED_MESSAGE
    assert settings_state.is_changing_password is False


def test_update_password_input_ignores_unknown_fields(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
) -> None:
    _sign_in(settings_coordinator)
    settings_coordinator.open_change_password()

    settings_coordinator.update_password_input("pin", "123456")

    assert settings_state.has_password_secret is False


# ---------------------------------------------------------------------------
# File action dispatch and shutdown
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (FILE_ACTION_CHANGE_PASSWORD, True),
        (FILE_ACTION_EXPORT_BACKUP, True),
        (FILE_ACTION_LOCK, False),
        ("aksi_tidak_dikenal", False),
    ],
)
def test_handle_file_action_claims_only_its_own_actions(
    settings_coordinator: SettingsCoordinator,
    action: str,
    expected: bool,
) -> None:
    assert settings_coordinator.handle_file_action(action) is expected


def test_file_menu_action_is_routed_by_the_shell(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    settings_coordinator.start()
    _sign_in(settings_coordinator)

    settings_coordinator.app._on_file_action(FILE_ACTION_EXPORT_BACKUP)

    assert len(stub_settings_logic.backup_calls) == 1
    assert settings_state.is_backing_up is False
    assert isinstance(fake_page.last_dialog, ft.AlertDialog)


def test_handle_close_wipes_the_password_secrets(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
) -> None:
    settings_coordinator.open_change_password()
    settings_coordinator.state.current_password_input = "Rahasia#1"

    settings_coordinator.handle_close()

    assert settings_state.has_password_secret is False


def test_module_runs_the_blocking_logic_off_the_ui_thread() -> None:
    source = Path(coordinator_module.__file__).read_text(encoding="utf-8")

    assert "asyncio.to_thread" in source



