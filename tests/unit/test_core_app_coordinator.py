"""Unit tests for ``core.app_coordinator`` (Task 0.2.1).

Covers the happy path (five menus, header indicator), the edge cases (unknown menu
key, duplicate close events) and the negative case (Operator may not open
``Settings``).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import flet as ft
import pytest

from core import app_coordinator, database, permissions, shell_state, theme
from core.app_coordinator import (
    FILE_ACTION_CHANGE_PASSWORD,
    FILE_ACTION_EXIT,
    FILE_ACTION_EXPORT_BACKUP,
    FILE_ACTION_LOCK,
    FILE_ACTION_LOGOUT,
    LOCKED_MENU_TITLE,
    LOCKED_MENU_TOOLTIP,
    NO_OPERATOR_TEXT,
    SCHEMA_GUARD_TITLE,
    AppCoordinator,
)
from core.exceptions import DatabaseConnectionError, MigrationError

FILE_ACTION_ORDER = (
    FILE_ACTION_CHANGE_PASSWORD,
    FILE_ACTION_EXPORT_BACKUP,
    FILE_ACTION_LOCK,
    FILE_ACTION_LOGOUT,
    FILE_ACTION_EXIT,
)

REMOVED_FLET_0X_APIS = (
    "ft.app(",
    "ft.colors.",
    "ft.icons.",
    "ft.ElevatedButton",
    "ft.alignment.",
    "ft.padding.",
    "page.go(",
    "page.show_snack_bar(",
)


def test_shell_renders_the_five_main_menus_in_order(
    app_coordinator: AppCoordinator,
) -> None:
    assert list(app_coordinator._menu_controls) == [
        permissions.MENU_FILE,
        permissions.MENU_MASTER_DATA,
        permissions.MENU_TRANSAKSI,
        permissions.MENU_LAPORAN,
        permissions.MENU_SETTINGS,
    ]
    assert isinstance(
        app_coordinator._menu_controls[permissions.MENU_FILE], ft.PopupMenuButton
    )
    transaction_button = app_coordinator._menu_controls[permissions.MENU_TRANSAKSI]
    assert isinstance(transaction_button, ft.Button)
    assert transaction_button.content == "Transaksi"


def test_page_theme_and_title_are_configured(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    assert fake_page.title == theme.APP_TITLE
    assert fake_page.theme_mode == ft.ThemeMode.LIGHT
    assert isinstance(fake_page.theme, ft.Theme)
    assert app_coordinator.state.app_version


def test_settings_is_disabled_before_login(app_coordinator: AppCoordinator) -> None:
    settings_button = app_coordinator._menu_controls[permissions.MENU_SETTINGS]

    assert isinstance(settings_button, ft.Button)
    assert settings_button.disabled is True
    assert settings_button.tooltip == LOCKED_MENU_TOOLTIP


@pytest.mark.parametrize(
    ("role", "enabled"),
    [
        (permissions.ROLE_ADMIN, True),
        (permissions.ROLE_SUPERVISOR, True),
        (permissions.ROLE_OPERATOR, False),
    ],
)
def test_show_shell_applies_the_role_to_the_settings_menu(
    app_coordinator: AppCoordinator,
    role: str,
    enabled: bool,
) -> None:
    app_coordinator.show_shell(full_name="Operator Satu", role=role)

    settings_button = app_coordinator._menu_controls[permissions.MENU_SETTINGS]

    assert isinstance(settings_button, ft.Button)
    assert settings_button.disabled is not enabled
    assert app_coordinator.state.can_open(permissions.MENU_SETTINGS) is enabled


def test_show_shell_mounts_the_shell_and_defaults_to_transaksi(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)

    assert fake_page.controls == [app_coordinator.shell_control]
    assert app_coordinator.state.active_menu == permissions.MENU_TRANSAKSI
    assert app_coordinator._content.content is not None


def test_open_menu_switches_the_content(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)
    updates_before = fake_page.updates

    app_coordinator.open_menu(permissions.MENU_MASTER_DATA)

    assert app_coordinator.state.active_menu == permissions.MENU_MASTER_DATA
    assert isinstance(app_coordinator._content.content, ft.Container)
    assert fake_page.updates > updates_before


def test_operator_cannot_open_settings(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_shell(
        full_name="Operator Satu", role=permissions.ROLE_OPERATOR
    )

    app_coordinator.open_menu(permissions.MENU_SETTINGS)

    assert app_coordinator.state.active_menu == permissions.MENU_TRANSAKSI
    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == LOCKED_MENU_TITLE


def test_unknown_menu_key_is_ignored(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)

    app_coordinator.open_menu("menu_tidak_ada")

    assert app_coordinator.state.active_menu == permissions.MENU_TRANSAKSI
    assert fake_page.dialogs == []


def test_weight_indicator_updates_texts(app_coordinator: AppCoordinator) -> None:
    app_coordinator.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    app_coordinator.set_weight(Decimal("12340.5"), stable=True)

    assert app_coordinator._weight_value.value == "12.340,50"
    assert app_coordinator._weight_status.value == "Indikator terhubung"

    app_coordinator.set_scale_status(shell_state.SCALE_STATUS_DISCONNECTED)

    assert app_coordinator._weight_value.value == shell_state.PLACEHOLDER_WEIGHT
    assert app_coordinator._weight_status.value == "Indikator terputus"


def test_show_login_clears_the_session_and_mounts_the_control(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)
    login_control = ft.Container(content=ft.Text("login"))

    app_coordinator.show_login(login_control)

    assert fake_page.controls == [login_control]
    assert app_coordinator.state.is_authenticated is False
    assert app_coordinator._user_text.value == NO_OPERATOR_TEXT


def test_file_actions_are_forwarded_to_the_registered_handler(
    app_coordinator: AppCoordinator,
) -> None:
    received: list[str] = []
    app_coordinator.set_file_action_handler(received.append)

    app_coordinator._on_file_action(FILE_ACTION_LOCK)
    app_coordinator._on_file_action(FILE_ACTION_LOGOUT)
    app_coordinator._on_file_action(FILE_ACTION_EXIT)

    assert received == [FILE_ACTION_LOCK, FILE_ACTION_LOGOUT, FILE_ACTION_EXIT]


def test_file_popup_items_forward_their_action(app_coordinator: AppCoordinator) -> None:
    received: list[str] = []
    app_coordinator.set_file_action_handler(received.append)
    file_menu = app_coordinator._menu_controls[permissions.MENU_FILE]
    assert isinstance(file_menu, ft.PopupMenuButton)

    for item in file_menu.items:
        assert item.on_click is not None
        item.on_click(None)

    assert received == list(FILE_ACTION_ORDER)


def test_extra_file_action_handler_runs_before_the_primary_one(
    app_coordinator: AppCoordinator,
) -> None:
    received: list[str] = []
    app_coordinator.set_file_action_handler(received.append)
    app_coordinator.add_file_action_handler(
        lambda action: action == FILE_ACTION_EXPORT_BACKUP
    )

    app_coordinator._on_file_action(FILE_ACTION_EXPORT_BACKUP)
    app_coordinator._on_file_action(FILE_ACTION_LOCK)

    assert received == [FILE_ACTION_LOCK]


def test_failing_extra_file_action_handler_keeps_the_chain_alive(
    app_coordinator: AppCoordinator,
) -> None:
    received: list[str] = []

    def explode(action: str) -> bool:
        raise RuntimeError("handler rusak")

    app_coordinator.add_file_action_handler(explode)
    app_coordinator.set_file_action_handler(received.append)

    app_coordinator._on_file_action(FILE_ACTION_LOCK)

    assert received == [FILE_ACTION_LOCK]


def test_registered_menu_view_replaces_the_placeholder(
    app_coordinator: AppCoordinator,
) -> None:
    panel = ft.Container(content=ft.Text("panel settings"))
    app_coordinator.register_menu_view(permissions.MENU_SETTINGS, lambda: panel)
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)

    app_coordinator.open_menu(permissions.MENU_SETTINGS)

    assert app_coordinator._content.content is panel
    assert app_coordinator.state.active_menu == permissions.MENU_SETTINGS


def test_unregistered_menu_still_renders_the_placeholder(
    app_coordinator: AppCoordinator,
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)

    app_coordinator.open_menu(permissions.MENU_LAPORAN)

    assert isinstance(app_coordinator._content.content, ft.Container)


def test_show_shell_stores_the_user_id(app_coordinator: AppCoordinator) -> None:
    app_coordinator.show_shell(
        full_name="Admin",
        role=permissions.ROLE_ADMIN,
        user_id=7,
    )

    assert app_coordinator.state.user_id == 7

    app_coordinator.show_login(ft.Container())

    assert app_coordinator.state.user_id is None


def test_menu_click_prefers_the_registered_handler(
    app_coordinator: AppCoordinator,
) -> None:
    received: list[str] = []
    app_coordinator.set_menu_handler(received.append)

    app_coordinator._on_menu_click(permissions.MENU_LAPORAN)

    assert received == [permissions.MENU_LAPORAN]


def test_menu_click_without_handler_opens_the_menu(
    app_coordinator: AppCoordinator,
) -> None:
    app_coordinator.show_shell(full_name="Admin", role=permissions.ROLE_ADMIN)

    app_coordinator._on_menu_click(permissions.MENU_LAPORAN)

    assert app_coordinator.state.active_menu == permissions.MENU_LAPORAN


def test_file_action_without_a_handler_is_logged(
    app_coordinator: AppCoordinator,
) -> None:
    assert app_coordinator._file_action_handler is None

    app_coordinator._on_file_action(FILE_ACTION_LOCK)


def test_show_message_can_be_dismissed(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.show_message("Info", "Pesan uji")

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    dialog.actions[0].on_click(None)
    assert fake_page.dialogs == []


def test_confirm_and_close_closes_the_window(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    app_coordinator.confirm_and_close()

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert len(dialog.actions) == 2

    dialog.actions[1].on_click(None)

    assert fake_page.window.closed is True
    assert fake_page.dialogs == []


def test_window_close_event_runs_every_handler_once(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    calls: list[str] = []
    app_coordinator.add_close_handler(lambda: calls.append("first"))
    app_coordinator.add_close_handler(lambda: calls.append("second"))
    assert fake_page.window.on_event is not None

    fake_page.window.on_event(type("Event", (), {"data": "close"})())
    fake_page.window.on_event(type("Event", (), {"data": "close"})())

    assert calls == ["first", "second"]
    assert app_coordinator.is_closing is True


def test_handler_failure_does_not_break_shutdown(
    app_coordinator: AppCoordinator,
) -> None:
    calls: list[str] = []

    def explode() -> None:
        raise RuntimeError("resource sudah tertutup")

    app_coordinator.add_close_handler(explode)
    app_coordinator.add_close_handler(lambda: calls.append("still runs"))

    app_coordinator.handle_close()

    assert calls == ["still runs"]


def test_window_event_ignores_other_events(app_coordinator: AppCoordinator) -> None:
    app_coordinator._on_window_event(type("Event", (), {"data": "resize"})())

    assert app_coordinator.is_closing is False


def test_page_close_callback_is_registered(
    app_coordinator: AppCoordinator, fake_page: Any
) -> None:
    assert fake_page.on_close == app_coordinator._on_page_close

    fake_page.on_close(None)

    assert app_coordinator.is_closing is True


def test_close_window_falls_back_when_window_cannot_close(
    app_coordinator: AppCoordinator,
) -> None:
    app_coordinator.page.window = object()  # type: ignore[assignment]

    app_coordinator.close_window()

    assert app_coordinator.is_closing is True


def test_module_avoids_removed_flet_0x_apis() -> None:
    source = Path(app_coordinator.__file__).read_text(encoding="utf-8")

    for removed_api in REMOVED_FLET_0X_APIS:
        assert removed_api not in source, f"API Flet 0.x terdeteksi: {removed_api}"


def test_core_never_imports_feature_modules() -> None:
    source = Path(app_coordinator.__file__).read_text(encoding="utf-8")

    assert "from modules" not in source
    assert "import modules" not in source


def test_guard_schema_revision_accepts_a_current_schema(
    app_coordinator: AppCoordinator,
    fake_page: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        database,
        "verify_schema_revision",
        lambda: calls.append("verify_schema_revision"),
    )

    assert app_coordinator.guard_schema_revision() is True
    assert calls == ["verify_schema_revision"]
    assert fake_page.dialogs == []


def test_guard_schema_revision_blocks_a_stale_schema(
    app_coordinator: AppCoordinator,
    fake_page: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = "Skema database masih revisi 'b7f1c2d3e4a5'."

    def fake_verify() -> None:
        raise MigrationError(message)

    monkeypatch.setattr(database, "verify_schema_revision", fake_verify)

    assert app_coordinator.guard_schema_revision() is False

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == SCHEMA_GUARD_TITLE
    assert dialog.content.value == message


def test_guard_schema_revision_blocks_an_unreachable_database(
    app_coordinator: AppCoordinator,
    fake_page: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = "Gagal terhubung ke database PostgreSQL."

    def fake_verify() -> None:
        raise DatabaseConnectionError(message)

    monkeypatch.setattr(database, "verify_schema_revision", fake_verify)

    assert app_coordinator.guard_schema_revision() is False

    dialog = fake_page.last_dialog
    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.title == SCHEMA_GUARD_TITLE
    assert dialog.content.value == message


