"""Unit tests for ``modules.auth.auth_coordinator`` (Task 0.2.1).

Covers login valid/invalid, the ``Settings`` restriction for operators, the lock
screen action, the File menu actions, and the shutdown path. All tests run headless
with the fakes from ``tests/unit/conftest.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import flet as ft
import pytest

from core import permissions
from core.exceptions import DatabaseError
from core.app_coordinator import (
    FILE_ACTION_EXIT,
    FILE_ACTION_LOCK,
    FILE_ACTION_LOGOUT,
    LOCKED_MENU_TITLE,
    AppCoordinator,
)
from modules.auth import auth_coordinator
from modules.auth.auth_coordinator import (
    LOAD_FAILED_MESSAGE,
    NOT_AUTHENTICATED_TITLE,
    UNEXPECTED_ERROR,
    AuthCoordinator,
)
from modules.auth.auth_state import AuthState
from tests.fakes import PASSWORD


def _login(coordinator: AuthCoordinator, operator_id: int, password: str) -> None:
    coordinator.select_operator(operator_id)
    coordinator.update_password(password)
    coordinator.submit_login(password)


def test_start_mounts_the_login_screen_and_loads_operators(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    stub_logic: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    assert fake_page.controls == [auth_coordinator.view.root]
    assert auth_state.operator_options
    assert stub_logic.load_calls == 1
    assert app_coordinator._menu_handler == auth_coordinator.handle_menu_selected
    assert (
        app_coordinator._file_action_handler
        == auth_coordinator.handle_file_action
    )
    assert auth_state.app_version


def test_start_keeps_the_offline_error_visible(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
    fake_page: Any,
) -> None:
    stub_logic.load_error = DatabaseError("Gagal terhubung ke database PostgreSQL.")

    auth_coordinator.start()

    assert auth_state.error_message == "Gagal terhubung ke database PostgreSQL."
    assert fake_page.controls == [auth_coordinator.view.root]


def test_unexpected_load_error_is_translated(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
) -> None:
    stub_logic.load_error = RuntimeError("bug")

    auth_coordinator.start()

    assert auth_state.error_message == LOAD_FAILED_MESSAGE


def test_selecting_operator_and_typing_enables_submit(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
) -> None:
    auth_coordinator.start()

    auth_coordinator.select_operator(2)
    auth_coordinator.update_password(PASSWORD)

    assert auth_state.selected_operator_id == 2
    assert auth_state.can_submit is True
    assert auth_coordinator.view.submit_button.disabled is False


def test_valid_login_opens_the_shell(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    _login(auth_coordinator, 1, PASSWORD)

    assert auth_state.is_authenticated is True
    assert auth_state.current_role == permissions.ROLE_ADMIN
    assert auth_state.password_input == ""
    assert fake_page.controls == [app_coordinator.shell_control]
    assert app_coordinator.state.user_role == permissions.ROLE_ADMIN
    assert app_coordinator.state.can_open(permissions.MENU_SETTINGS) is True
    assert auth_coordinator.view._success_text.visible is True


def test_login_as_operator_keeps_settings_locked(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
) -> None:
    auth_coordinator.start()

    _login(auth_coordinator, 2, PASSWORD)

    assert auth_state.current_role == permissions.ROLE_OPERATOR
    assert app_coordinator.state.can_open(permissions.MENU_SETTINGS) is False
    settings_button = app_coordinator._menu_controls[permissions.MENU_SETTINGS]
    assert isinstance(settings_button, ft.Button)
    assert settings_button.disabled is True


def test_invalid_password_shows_an_indonesian_error(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    _login(auth_coordinator, 2, "PasswordSalah#1")

    assert auth_state.is_authenticated is False
    assert auth_state.error_message == "Password salah. Silakan coba lagi."
    assert auth_state.failed_attempts == 1
    assert auth_state.password_input == ""
    assert fake_page.controls == [auth_coordinator.view.root]
    assert auth_coordinator.view.error_text.visible is True
    assert app_coordinator.state.is_authenticated is False


def test_submit_without_operator_is_rejected(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
) -> None:
    auth_coordinator.start()

    auth_coordinator.submit_login(PASSWORD)

    assert auth_state.error_message == "Pilih operator terlebih dahulu."
    assert auth_state.is_authenticated is False


def test_double_submit_is_ignored_while_authenticating(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
) -> None:
    auth_coordinator.start()
    auth_state.select_operator(1)
    auth_state.update_password(PASSWORD)
    auth_state.is_authenticating = True

    auth_coordinator.submit_login(PASSWORD)

    assert stub_logic.authenticate_calls == []


def test_unexpected_authentication_error_is_translated(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
) -> None:
    auth_coordinator.start()
    stub_logic.authenticate_error = RuntimeError("bug tak terduga")

    _login(auth_coordinator, 1, PASSWORD)

    assert auth_state.error_message == UNEXPECTED_ERROR
    assert auth_state.is_authenticated is False
    assert auth_state.is_authenticating is False


def test_lock_requires_an_active_session(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    auth_coordinator.lock()

    assert auth_state.is_locked is False
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == NOT_AUTHENTICATED_TITLE


def test_lock_screen_replaces_the_shell_and_records_the_event(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    stub_logic: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 2, PASSWORD)

    auth_coordinator.lock()

    assert auth_state.is_locked is True
    assert auth_state.current_full_name == "Operator Satu"
    assert fake_page.controls == [auth_coordinator.view.root]
    assert app_coordinator.state.is_authenticated is False
    assert app_coordinator.state.can_open(permissions.MENU_TRANSAKSI) is False
    assert ("LOCK_SCREEN", 2) in stub_logic.events


def test_switching_operator_from_the_lock_screen(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 2, PASSWORD)
    auth_coordinator.lock()

    _login(auth_coordinator, 1, PASSWORD)

    assert auth_state.is_locked is False
    assert auth_state.current_role == permissions.ROLE_ADMIN
    assert fake_page.controls == [app_coordinator.shell_control]


def test_logout_returns_to_the_login_screen(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
    stub_logic: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 1, PASSWORD)

    auth_coordinator.logout()

    assert auth_state.is_authenticated is False
    assert auth_state.current_role == ""
    assert fake_page.controls == [auth_coordinator.view.root]
    assert app_coordinator.state.is_authenticated is False
    assert ("LOGOUT", 1) in stub_logic.events


def test_logout_without_session_is_harmless(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    auth_coordinator.logout()

    assert auth_state.is_authenticated is False
    assert stub_logic.events == []
    assert fake_page.controls == [auth_coordinator.view.root]



def test_file_action_lock_and_logout_are_routed(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 1, PASSWORD)

    auth_coordinator.handle_file_action(FILE_ACTION_LOCK)
    assert auth_state.is_locked is True

    auth_coordinator.handle_file_action(FILE_ACTION_LOGOUT)
    assert auth_state.is_authenticated is False
    assert [action for action, _ in stub_logic.events] == ["LOCK_SCREEN", "LOGOUT"]


def test_file_action_exit_asks_for_confirmation(
    auth_coordinator: AuthCoordinator,
    fake_page: Any,
) -> None:
    auth_coordinator.start()

    auth_coordinator.handle_file_action(FILE_ACTION_EXIT)

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == "Keluar Aplikasi"


def test_unknown_file_action_is_ignored(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    fake_page: Any,
) -> None:
    auth_coordinator.start()
    dialogs_before = len(fake_page.dialogs)

    auth_coordinator.handle_file_action("cetak")

    assert len(fake_page.dialogs) == dialogs_before
    assert auth_state.is_locked is False


def test_menu_selection_is_forwarded_to_the_shell(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 1, PASSWORD)

    auth_coordinator.handle_menu_selected(permissions.MENU_LAPORAN)

    assert app_coordinator.state.active_menu == permissions.MENU_LAPORAN


def test_operator_settings_click_is_denied(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 2, PASSWORD)

    auth_coordinator.handle_menu_selected(permissions.MENU_SETTINGS)

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == LOCKED_MENU_TITLE
    assert app_coordinator.state.active_menu == permissions.MENU_TRANSAKSI


def test_close_handler_wipes_the_password(
    auth_coordinator: AuthCoordinator,
    app_coordinator: AppCoordinator,
    auth_state: Any,
) -> None:
    auth_coordinator.start()
    auth_state.update_password(PASSWORD)

    app_coordinator.handle_close()

    assert auth_state.password_input == ""
    assert app_coordinator.is_closing is True


def test_audit_failure_does_not_break_the_ui(
    auth_coordinator: AuthCoordinator,
    auth_state: Any,
    stub_logic: Any,
) -> None:
    auth_coordinator.start()
    _login(auth_coordinator, 1, PASSWORD)

    def explode(user_id: int | None) -> None:
        raise RuntimeError("audit tidak tersedia")

    stub_logic.record_lock = explode  # type: ignore[method-assign]

    auth_coordinator.lock()

    assert auth_state.is_locked is True


def test_module_avoids_removed_flet_0x_apis() -> None:
    source = Path(auth_coordinator.__file__).read_text(encoding="utf-8")

    for removed_api in ("ft.app(", "ft.colors.", "ft.icons.", "page.go("):
        assert removed_api not in source, f"API Flet 0.x terdeteksi: {removed_api}"


def test_coordinator_never_uses_sqlalchemy_directly() -> None:
    source = Path(auth_coordinator.__file__).read_text(encoding="utf-8")

    assert "import sqlalchemy" not in source
    assert "select(" not in source

