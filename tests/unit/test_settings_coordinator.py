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
    CAMERA_DELETE_FAILED_MESSAGE,
    CAMERA_LOAD_FAILED_MESSAGE,
    CAMERA_SAVE_FAILED_MESSAGE,
    CAMERA_TEST_FAILED_MESSAGE,
    LOAD_FAILED_MESSAGE,
    NOT_LOGGED_IN_TITLE,
    PASSWORD_FAILED_MESSAGE,
    PASSWORD_SUCCESS_TITLE,
    RESTART_FAILED_MESSAGE,
    SAVE_FAILED_MESSAGE,
    USER_LOAD_FAILED_MESSAGE,
    USER_SAVE_FAILED_MESSAGE,
    USER_SELECT_REQUIRED_MESSAGE,
    USER_TOGGLE_FAILED_MESSAGE,
    SettingsCoordinator,
)
from modules.settings.settings_logic import ScaleConnection
from modules.settings.settings_state import (
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_BOTH,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_ENABLED,
    FIELD_COM_PORT,
    FIELD_USER_FULL_NAME,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    ROLE_OPERATOR,
    CameraRow,
    SettingsState,
    UserRow,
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



# ---------------------------------------------------------------------------
# Port COM / Baudrate: bootstrap and live reload (no app restart)
# ---------------------------------------------------------------------------
def record_scale_restarts(
    monkeypatch: pytest.MonkeyPatch,
    coordinator: SettingsCoordinator,
    *,
    error: Exception | None = None,
) -> list[Any]:
    """Replace ``AppCoordinator.apply_scale_config`` with a recorder."""
    restarted: list[Any] = []

    async def fake_apply(stored: Any = None) -> Any:
        if error is not None:
            raise error
        restarted.append(stored)
        return stored

    monkeypatch.setattr(coordinator.app, "apply_scale_config", fake_apply)
    return restarted


def test_save_settings_reloads_the_indicator_reader(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = ScaleConnection(com_port="COM4", baudrate=19200)
    stub_settings_logic.connection_result = connection
    restarted = record_scale_restarts(monkeypatch, settings_coordinator)
    _sign_in(settings_coordinator, user_id=5)

    settings_coordinator.save_settings()

    assert restarted == [connection]
    assert stub_settings_logic.connection_calls == 1
    assert settings_state.is_saving is False
    assert settings_state.success_message


def test_save_settings_does_not_reload_when_the_save_fails(
    settings_coordinator: SettingsCoordinator,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.save_result = False
    restarted = record_scale_restarts(monkeypatch, settings_coordinator)
    _sign_in(settings_coordinator)

    settings_coordinator.save_settings()

    assert restarted == []
    assert stub_settings_logic.connection_calls == 0


def test_save_settings_reports_a_reader_reload_failure(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_result = ScaleConnection("COM4", 19200)
    record_scale_restarts(
        monkeypatch,
        settings_coordinator,
        error=ValueError("Port COM tidak tersedia."),
    )
    _sign_in(settings_coordinator)

    settings_coordinator.save_settings()

    assert settings_state.error_message == RESTART_FAILED_MESSAGE
    assert settings_state.is_saving is False


def test_save_settings_reports_an_unreadable_stored_port(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_error = DatabaseError("Koneksi terputus.")
    restarted = record_scale_restarts(monkeypatch, settings_coordinator)
    _sign_in(settings_coordinator)

    settings_coordinator.save_settings()

    assert restarted == []
    assert settings_state.error_message == "Koneksi terputus."


def test_bootstrap_scale_reader_starts_the_reader_from_the_database(
    settings_coordinator: SettingsCoordinator,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = ScaleConnection(com_port="COM6", baudrate=9600)
    stub_settings_logic.connection_result = connection
    started: list[Any] = []
    monkeypatch.setattr(
        settings_coordinator.app,
        "restart_scale_reader",
        lambda stored=None: started.append(stored),
    )

    settings_coordinator.bootstrap_scale_reader()

    assert started == [connection]
    assert stub_settings_logic.connection_calls == 1


def test_bootstrap_scale_reader_falls_back_to_env_on_a_database_error(
    settings_coordinator: SettingsCoordinator,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_error = DatabaseError("Server mati.")
    started: list[Any] = []
    monkeypatch.setattr(
        settings_coordinator.app,
        "restart_scale_reader",
        lambda stored=None: started.append(stored),
    )

    settings_coordinator.bootstrap_scale_reader()

    assert started == [None]


def test_bootstrap_scale_reader_falls_back_when_the_stored_port_is_invalid(
    settings_coordinator: SettingsCoordinator,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_result = ScaleConnection("COM6", -1)
    started: list[Any] = []

    def fake_restart(stored: Any = None) -> None:
        if stored is not None:
            raise ValueError("Baudrate harus lebih besar dari nol.")
        started.append(stored)

    monkeypatch.setattr(
        settings_coordinator.app, "restart_scale_reader", fake_restart
    )

    settings_coordinator.bootstrap_scale_reader()

    assert started == [None]




def test_save_settings_translates_an_unexpected_reader_reload_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_result = ScaleConnection("COM4", 19200)
    record_scale_restarts(
        monkeypatch, settings_coordinator, error=RuntimeError("boom")
    )
    _sign_in(settings_coordinator)

    settings_coordinator.save_settings()

    assert settings_state.error_message == RESTART_FAILED_MESSAGE


def test_save_settings_translates_an_unexpected_connection_read_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_error = RuntimeError("boom")
    restarted = record_scale_restarts(monkeypatch, settings_coordinator)
    _sign_in(settings_coordinator)

    settings_coordinator.save_settings()

    assert restarted == []
    assert settings_state.error_message == RESTART_FAILED_MESSAGE


def test_bootstrap_scale_reader_translates_an_unexpected_database_error(
    settings_coordinator: SettingsCoordinator,
    stub_settings_logic: StubSettingsLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_settings_logic.connection_error = RuntimeError("boom")
    started: list[Any] = []
    monkeypatch.setattr(
        settings_coordinator.app,
        "restart_scale_reader",
        lambda stored=None: started.append(stored),
    )

    settings_coordinator.bootstrap_scale_reader()

    assert started == [None]


# ---------------------------------------------------------------------------
# Role based camera editor (Task 5.5.2)
# ---------------------------------------------------------------------------
def _camera_row(
    camera_id: int = 1,
    *,
    code: str = "CAM-PLAT",
    role: str = CAMERA_ROLE_PLATE,
    source: str = "webcam:0",
    is_enabled: bool = True,
) -> CameraRow:
    """Detached ``cameras`` row shared by the coordinator cases."""
    return CameraRow(
        id=camera_id,
        code=code,
        name=f"Kamera {code}",
        role=role,
        trigger=CAMERA_TRIGGER_BOTH,
        source=source,
        is_enabled=is_enabled,
    )


def test_open_settings_loads_the_camera_list_as_well(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
    fake_page: Any,
) -> None:
    stub_settings_logic.cameras = [_camera_row(), _camera_row(2, code="CAM-SJ")]
    settings_coordinator.start()
    _sign_in(settings_coordinator)

    settings_coordinator.app.open_menu(permissions.MENU_SETTINGS)

    assert settings_state.camera_count == 2
    assert stub_settings_logic.camera_load_calls == 1
    assert settings_state.camera_title == "Kamera Baru"
    assert fake_page.updates > 0


def test_load_cameras_reports_a_database_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.camera_load_error = DatabaseError("Server putus.")

    settings_coordinator.load_cameras()

    assert settings_state.error_message == "Server putus."
    assert settings_state.is_camera_busy is False


def test_load_cameras_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.camera_load_error = RuntimeError("boom")

    settings_coordinator.load_cameras()

    assert settings_state.error_message == CAMERA_LOAD_FAILED_MESSAGE


def test_select_camera_opens_the_row_in_the_editor(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.cameras = [_camera_row()]
    settings_coordinator.load_cameras()

    settings_coordinator.select_camera(1)

    assert settings_state.selected_camera_id == 1
    assert settings_state.camera_code == "CAM-PLAT"
    assert settings_state.camera_title == "Ubah CAM-PLAT"


def test_select_camera_ignores_an_unknown_row(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.cameras = [_camera_row()]
    settings_coordinator.load_cameras()

    settings_coordinator.select_camera(99)

    assert settings_state.selected_camera_id is None
    assert settings_state.camera_code == ""


def test_select_camera_is_ignored_while_busy(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.cameras = [_camera_row()]
    settings_coordinator.load_cameras()
    settings_state.is_camera_busy = True

    settings_coordinator.select_camera(1)

    assert settings_state.selected_camera_id is None


def test_new_camera_resets_the_editor(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.cameras = [_camera_row()]
    settings_coordinator.load_cameras()
    settings_coordinator.select_camera(1)

    settings_coordinator.new_camera()

    assert settings_state.selected_camera_id is None
    assert settings_state.camera_code == ""
    assert settings_state.camera_role == CAMERA_ROLE_LOAD


def test_update_camera_input_and_flag_store_the_form(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
) -> None:
    settings_coordinator.update_camera_input(FIELD_CAMERA_CODE, "CAM-DO")
    settings_coordinator.update_camera_flag(FIELD_CAMERA_ENABLED, True)

    assert settings_state.camera_code == "CAM-DO"
    assert settings_state.camera_enabled is True

    settings_coordinator.update_camera_input("resolution", "1920x1080")
    settings_coordinator.update_camera_flag("autofocus", True)

    assert settings_state.camera_code == "CAM-DO"
    assert settings_state.camera_enabled is True


def test_save_camera_passes_the_signed_in_user_and_reloads(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator, user_id=21)
    stub_settings_logic.cameras = [_camera_row()]

    settings_coordinator.save_camera()

    assert stub_settings_logic.save_camera_calls == [21]
    assert stub_settings_logic.camera_load_calls == 1
    assert settings_state.is_camera_busy is False
    assert settings_state.success_message
    assert settings_state.error_message == ""


def test_save_camera_keeps_the_logic_rejection_message(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_camera_result = False

    settings_coordinator.save_camera()

    assert settings_state.error_message == "Kode kamera CAM-PLAT sudah dipakai."
    assert stub_settings_logic.camera_load_calls == 0
    assert settings_state.is_camera_busy is False


def test_save_camera_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_camera_error = RuntimeError("boom")

    settings_coordinator.save_camera()

    assert settings_state.error_message == CAMERA_SAVE_FAILED_MESSAGE
    assert settings_state.is_camera_busy is False


def test_save_camera_is_ignored_while_busy(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_state.is_camera_busy = True

    settings_coordinator.save_camera()

    assert stub_settings_logic.save_camera_calls == []


def test_delete_camera_passes_the_signed_in_user_and_reloads(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator, user_id=4)
    stub_settings_logic.cameras = [_camera_row()]
    settings_coordinator.load_cameras()
    settings_coordinator.select_camera(1)

    settings_coordinator.delete_camera()

    assert stub_settings_logic.delete_camera_calls == [4]
    assert settings_state.is_camera_busy is False
    assert settings_state.success_message


def test_delete_camera_reports_a_database_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.delete_camera_error = DatabaseError("Kamera dipakai.")

    settings_coordinator.delete_camera()

    assert settings_state.error_message == "Kamera dipakai."
    assert settings_state.is_camera_busy is False


def test_delete_camera_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.delete_camera_error = RuntimeError("boom")

    settings_coordinator.delete_camera()

    assert settings_state.error_message == CAMERA_DELETE_FAILED_MESSAGE


def test_delete_camera_is_ignored_while_busy(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_state.is_camera_busy = True

    settings_coordinator.delete_camera()

    assert stub_settings_logic.delete_camera_calls == []


def test_test_camera_connection_publishes_the_result(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_coordinator.update_camera_input(FIELD_CAMERA_CODE, "CAM-PLAT")
    settings_coordinator.update_camera_input("source", "webcam:0")

    settings_coordinator.test_camera_connection()

    assert stub_settings_logic.test_camera_calls == 1
    assert settings_state.camera_test_ok is True
    assert settings_state.camera_test_message
    assert settings_state.is_camera_busy is False


def test_test_camera_connection_reports_a_failed_grab(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.test_camera_result = False

    settings_coordinator.test_camera_connection()

    assert settings_state.camera_test_ok is False
    assert settings_state.camera_test_message


def test_test_camera_connection_reports_a_plugin_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.test_camera_error = DatabaseError("Kamera mati.")

    settings_coordinator.test_camera_connection()

    assert settings_state.error_message == "Kamera mati."
    assert settings_state.is_camera_busy is False


def test_test_camera_connection_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.test_camera_error = RuntimeError("boom")

    settings_coordinator.test_camera_connection()

    assert settings_state.error_message == CAMERA_TEST_FAILED_MESSAGE


def test_test_camera_connection_is_ignored_while_busy(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_state.is_camera_busy = True

    settings_coordinator.test_camera_connection()

    assert stub_settings_logic.test_camera_calls == 0


# ---------------------------------------------------------------------------
# User management (Task 5.6.1)
# ---------------------------------------------------------------------------
def _user_row(
    user_id: int = 1,
    *,
    username: str = "operator1",
    is_active: bool = True,
) -> UserRow:
    """Detached ``users`` row shared by the account cases."""
    return UserRow(
        id=user_id,
        username=username,
        full_name=f"Pengguna {username}",
        role=ROLE_OPERATOR,
        is_active=is_active,
    )


def test_open_settings_loads_the_user_list_as_well(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row(), _user_row(2, username="operator2")]
    settings_coordinator.start()
    _sign_in(settings_coordinator)

    settings_coordinator.app.open_menu(permissions.MENU_SETTINGS)

    assert settings_state.user_count == 2
    assert settings_state.active_user_count == 2
    assert stub_settings_logic.user_load_calls == 1
    assert settings_state.user_title == "Pengguna Baru"


def test_load_users_reports_a_database_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.user_load_error = DatabaseError("Server putus.")

    settings_coordinator.load_users()

    assert settings_state.error_message == "Server putus."
    assert settings_state.is_user_busy is False


def test_load_users_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.user_load_error = RuntimeError("boom")

    settings_coordinator.load_users()

    assert settings_state.error_message == USER_LOAD_FAILED_MESSAGE


def test_select_user_opens_the_row_and_ignores_unknown_ids(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()

    settings_coordinator.select_user(99)

    assert settings_state.selected_user_id is None

    settings_coordinator.select_user(1)

    assert settings_state.selected_user_id == 1
    assert settings_state.user_title == "Ubah operator1"

    settings_state.is_user_busy = True
    settings_coordinator.select_user(1)

    assert settings_state.selected_user_id == 1


def test_new_user_resets_the_editor(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()
    settings_coordinator.select_user(1)

    settings_coordinator.new_user()

    assert settings_state.selected_user_id is None
    assert settings_state.user_username == ""
    assert settings_state.user_title == "Pengguna Baru"


def test_update_user_input_and_active_store_the_form(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
) -> None:
    settings_coordinator.update_user_input(
        FIELD_USER_FULL_NAME, "Operator Satu"
    )
    settings_coordinator.update_user_active(False)

    assert settings_state.user_full_name == "Operator Satu"
    assert settings_state.user_active is False

    settings_coordinator.update_user_input("email", "operator@example.com")

    assert settings_state.user_full_name == "Operator Satu"


def test_save_user_passes_the_signed_in_actor_and_reloads(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator, user_id=21)
    stub_settings_logic.users = [_user_row()]

    settings_coordinator.save_user()

    assert stub_settings_logic.save_user_calls == [
        (21, permissions.ROLE_ADMIN)
    ]
    assert stub_settings_logic.user_load_calls == 1
    assert settings_state.is_user_busy is False
    assert settings_state.success_message
    assert settings_state.error_message == ""


def test_save_user_keeps_the_logic_rejection_message(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_user_result = False

    settings_coordinator.save_user()

    assert settings_state.error_message == (
        "Username admin sudah dipakai akun lain."
    )
    assert stub_settings_logic.user_load_calls == 0
    assert settings_state.is_user_busy is False


def test_save_user_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_user_error = RuntimeError("boom")

    settings_coordinator.save_user()

    assert settings_state.error_message == USER_SAVE_FAILED_MESSAGE
    assert settings_state.is_user_busy is False


def test_toggle_user_requires_a_selection(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_coordinator.toggle_user_active()

    assert settings_state.error_message == USER_SELECT_REQUIRED_MESSAGE
    assert stub_settings_logic.toggle_user_calls == []


def test_toggle_user_passes_the_selected_row_and_actor(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    _sign_in(settings_coordinator, user_id=21)
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()
    settings_coordinator.select_user(1)

    settings_coordinator.toggle_user_active()

    assert stub_settings_logic.toggle_user_calls == [
        (1, 21, permissions.ROLE_ADMIN)
    ]
    assert settings_state.success_message
    assert settings_state.is_user_busy is False


def test_toggle_user_reports_a_database_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()
    settings_coordinator.select_user(1)
    stub_settings_logic.toggle_user_error = DatabaseError("Server putus.")

    settings_coordinator.toggle_user_active()

    assert settings_state.error_message == "Server putus."
    assert settings_state.is_user_busy is False


def test_save_user_keeps_a_domain_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.save_user_error = ValueError(
        "Username admin sudah dipakai akun lain."
    )

    settings_coordinator.save_user()

    assert settings_state.error_message == (
        "Username admin sudah dipakai akun lain."
    )
    assert settings_state.is_user_busy is False


def test_toggle_user_translates_an_unexpected_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()
    settings_coordinator.select_user(1)
    stub_settings_logic.toggle_user_error = RuntimeError("boom")

    settings_coordinator.toggle_user_active()

    assert settings_state.error_message == USER_TOGGLE_FAILED_MESSAGE


def test_toggle_user_keeps_a_domain_error(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    stub_settings_logic.users = [_user_row()]
    settings_coordinator.load_users()
    settings_coordinator.select_user(1)
    message = "Anda tidak dapat menonaktifkan akun yang sedang dipakai."
    stub_settings_logic.toggle_user_error = ValueError(message)

    settings_coordinator.toggle_user_active()

    assert settings_state.error_message == message
    assert settings_state.is_user_busy is False


def test_save_and_toggle_user_are_ignored_while_busy(
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_state.is_user_busy = True

    settings_coordinator.save_user()
    settings_coordinator.toggle_user_active()

    assert stub_settings_logic.save_user_calls == []
    assert stub_settings_logic.toggle_user_calls == []

