"""End to end flow of the authentication shell (Task 0.2.1).

Exercises the complete chain View -> Coordinator -> State -> core shell with a fake
Flet page and a stub Logic layer: login as operator (Settings locked), lock the
screen, switch to the administrator (Settings unlocked), and finally sign out.
"""

from __future__ import annotations

from decimal import Decimal

import flet as ft
import pytest

from core import permissions, shell_state
from core.app_coordinator import LOCKED_MENU_TITLE, AppCoordinator
from modules.auth.auth_coordinator import AuthCoordinator
from modules.auth.auth_state import AuthState
from tests.fakes import PASSWORD, FakePage, StubAuthLogic

pytestmark = pytest.mark.e2e


def _build() -> tuple[
    FakePage, AppCoordinator, AuthCoordinator, AuthState, StubAuthLogic
]:
    page = FakePage()
    app = AppCoordinator(page)
    state = AuthState()
    logic = StubAuthLogic(state)
    coordinator = AuthCoordinator(app, state=state, logic=logic)
    coordinator.start()
    return page, app, coordinator, state, logic


def _login(coordinator: AuthCoordinator, operator_id: int) -> None:
    coordinator.select_operator(operator_id)
    coordinator.update_password(PASSWORD)
    coordinator.submit_login(PASSWORD)


def test_full_shift_handover_flow() -> None:
    page, app, coordinator, state, logic = _build()

    assert page.controls == [coordinator.view.root]
    assert state.operator_options

    _login(coordinator, 2)

    assert page.controls == [app.shell_control]
    assert app.state.user_role == permissions.ROLE_OPERATOR
    assert app.state.active_menu == permissions.MENU_TRANSAKSI
    assert app.state.can_open(permissions.MENU_SETTINGS) is False

    app.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    app.set_weight(Decimal("24580.75"), stable=True)
    assert app.state.weight_display == "24.580,75"

    coordinator.lock()

    assert page.controls == [coordinator.view.root]
    assert state.is_locked is True
    assert app.state.is_authenticated is False

    _login(coordinator, 1)

    assert page.controls == [app.shell_control]
    assert app.state.user_role == permissions.ROLE_ADMIN
    assert app.state.can_open(permissions.MENU_SETTINGS) is True
    assert app.state.weight_display == "24.580,75"

    coordinator.handle_menu_selected(permissions.MENU_SETTINGS)

    assert app.state.active_menu == permissions.MENU_SETTINGS
    assert page.dialogs == []

    coordinator.logout()

    assert page.controls == [coordinator.view.root]
    assert state.is_authenticated is False
    assert app.state.is_authenticated is False
    assert logic.events == [("LOCK_SCREEN", 2), ("LOGOUT", 1)]


def test_operator_is_denied_the_settings_menu() -> None:
    page, app, coordinator, _state, _logic = _build()
    _login(coordinator, 2)

    app.open_menu(permissions.MENU_SETTINGS)

    dialog = page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == LOCKED_MENU_TITLE
    assert app.state.active_menu == permissions.MENU_TRANSAKSI


def test_wrong_password_never_reaches_the_shell() -> None:
    page, app, coordinator, state, _logic = _build()

    coordinator.select_operator(1)
    coordinator.update_password("PasswordSalah#1")
    coordinator.submit_login("PasswordSalah#1")

    assert page.controls == [coordinator.view.root]
    assert app.state.is_authenticated is False
    assert state.error_message == "Password salah. Silakan coba lagi."
    assert state.failed_attempts == 1


def test_exit_action_asks_for_confirmation_and_closes_the_window() -> None:
    page, _app, coordinator, _state, _logic = _build()
    _login(coordinator, 1)

    coordinator.handle_file_action("exit")

    dialog = page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    dialog.actions[1].on_click(None)

    assert page.window.closed is True
