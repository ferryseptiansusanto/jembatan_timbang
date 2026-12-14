"""Unit tests for ``modules.settings.settings_view`` (Task T1.2.1).

The view must only read the state and delegate every event to the coordinator
(``02-architecture-mvvc.md``); these cases drive the real Flet controls against
the stub Logic so no database or window is required.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import flet as ft
import pytest

from core import permissions
from modules.settings import settings_view
from modules.settings.settings_coordinator import SettingsCoordinator
from modules.settings.settings_state import (
    BAUDRATE_OPTIONS,
    DATA_BITS_OPTIONS,
    EMPTY_VALUE_DISPLAY,
    FIELD_BAUDRATE,
    FIELD_COM_PORT,
    FIELD_DATA_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_PARITY,
    FIELD_STOP_BITS,
    FIELD_USER_CONFIRM,
    FIELD_USER_FULL_NAME,
    FIELD_USER_PASSWORD,
    FIELD_USER_PIN,
    FIELD_USER_ROLE,
    FIELD_USER_USERNAME,
    FLOW_CONTROL_OPTIONS,
    PARITY_OPTIONS,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    ROLE_OPERATOR,
    ROLE_OPTIONS,
    ROLE_SUPERVISOR,
    STOP_BITS_OPTIONS,
    USER_INACTIVE_LABEL,
    SettingsState,
    UserRow,
)
from tests.fakes import SETTINGS_FORM, StubSettingsLogic

REMOVED_FLET_0X_APIS = (
    "ft.app(",
    "ft.colors.",
    "ft.icons.",
    "ft.ElevatedButton",
    "ft.alignment.",
    "ft.padding.",
    "page.show_snack_bar(",
)

# The serial frame parameters are rendered as dropdowns, not text fields.
DROPDOWN_FIELDS = frozenset(
    {
        FIELD_BAUDRATE,
        FIELD_DATA_BITS,
        FIELD_PARITY,
        FIELD_STOP_BITS,
        FIELD_FLOW_CONTROL,
    }
)


@pytest.fixture
def view(settings_coordinator: SettingsCoordinator) -> Any:
    """The view of the Settings coordinator fixture."""
    return settings_coordinator.view


def test_build_panel_renders_every_input(view: Any) -> None:
    root = view.build_panel()

    assert isinstance(root, ft.Container)
    assert view.root is root
    for name in SETTINGS_FORM:
        if name in DROPDOWN_FIELDS:
            assert isinstance(view.dropdown(name), ft.Dropdown)
            continue
        assert isinstance(view.field(name), ft.TextField)
    assert view.baudrate_dropdown.options
    assert len(view.baudrate_dropdown.options) == len(BAUDRATE_OPTIONS)
    assert view.save_button.disabled is False


def test_build_panel_offers_the_uart_frame_selectors(view: Any) -> None:
    view.build_panel()

    assert len(view.data_bits_dropdown.options) == len(DATA_BITS_OPTIONS)
    assert len(view.parity_dropdown.options) == len(PARITY_OPTIONS)
    assert len(view.stop_bits_dropdown.options) == len(STOP_BITS_OPTIONS)
    assert len(view.flow_control_dropdown.options) == len(FLOW_CONTROL_OPTIONS)
    parity_keys = {option.key for option in view.parity_dropdown.options}
    assert parity_keys == {value for value, _ in PARITY_OPTIONS}
    assert "E" in parity_keys
    assert len(view.frame_dropdowns) == 4


def test_panel_shows_the_state_values(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.load_values(dict(SETTINGS_FORM), config_id=1)
    settings_state.set_thresholds(Decimal("200.00"), Decimal("1250.50"))

    view.build_panel()

    assert view.field(FIELD_COM_PORT).value == "COM3"
    assert view.baudrate_dropdown.value == "9600"
    assert view.field("loadcell_capacity_kg").value == "50000.00"
    assert view.margin_text.value == "200,00"
    assert view.threshold_text.value == "1.250,50"


def test_empty_summary_shows_the_placeholder(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.clear_thresholds("Kapasitas per load cell wajib diisi.")

    view.build_panel()

    assert view.margin_text.value == EMPTY_VALUE_DISPLAY
    assert view.threshold_text.value == EMPTY_VALUE_DISPLAY


def test_busy_state_disables_the_buttons(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.is_saving = True

    view.build_panel()

    assert view.save_button.disabled is True
    assert view.save_button.content == settings_view.SAVING_LABEL
    assert view.field(FIELD_COM_PORT).disabled is True
    assert view.baudrate_dropdown.disabled is True
    assert view.reload_button.disabled is True


def test_feedback_texts_follow_the_state(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.error_message = "Port COM wajib diisi."
    settings_state.success_message = "Pengaturan timbangan berhasil disimpan."
    settings_state.last_backup_name = "backup-2026.json"

    view.build_panel()

    assert view.error_text.visible is True
    assert view.error_text.value == "Port COM wajib diisi."
    assert settings_state.success_message in view._success_text.value
    assert view._success_text.visible is True
    assert "backup-2026.json" in view._backup_text.value


def test_field_edit_is_delegated_to_the_coordinator(
    view: Any,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    view.build_panel()
    view.field(FIELD_COM_PORT).value = "COM9"
    preview_calls_before = stub_settings_logic.preview_calls

    view.field(FIELD_COM_PORT).on_change(None)

    assert settings_state.com_port == "COM9"
    assert stub_settings_logic.preview_calls > preview_calls_before


def test_baudrate_selection_is_delegated_to_the_coordinator(
    view: Any,
    settings_state: SettingsState,
) -> None:
    view.build_panel()
    view.baudrate_dropdown.value = "19200"

    view.baudrate_dropdown.on_select(None)

    assert settings_state.baudrate == "19200"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (FIELD_DATA_BITS, "7"),
        (FIELD_PARITY, "E"),
        (FIELD_STOP_BITS, "2"),
        (FIELD_FLOW_CONTROL, "RTSCTS"),
    ],
)
def test_frame_selection_is_delegated_to_the_coordinator(
    view: Any,
    settings_state: SettingsState,
    field: str,
    value: str,
) -> None:
    view.build_panel()
    dropdown = view.frame_dropdown(field)
    dropdown.value = value

    dropdown.on_select(None)

    assert getattr(settings_state, field) == value


def test_frame_dropdowns_show_the_state_values(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.load_values(
        {**SETTINGS_FORM, FIELD_DATA_BITS: "7", FIELD_PARITY: "E"},
        config_id=1,
    )

    view.build_panel()

    assert view.data_bits_dropdown.value == "7"
    assert view.parity_dropdown.value == "E"
    assert view.stop_bits_dropdown.value == "1"
    assert view.flow_control_dropdown.value == "NONE"


def test_busy_state_disables_the_frame_dropdowns(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.is_saving = True

    view.build_panel()

    for dropdown in view.frame_dropdowns:
        assert dropdown.disabled is True


def test_save_and_reload_buttons_delegate(
    view: Any,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    view.build_panel()

    view.reload_button.on_click(None)
    view.save_button.on_click(None)

    assert stub_settings_logic.load_calls == 1
    assert len(stub_settings_logic.save_calls) == 1


# ---------------------------------------------------------------------------
# Ganti Password dialog
# ---------------------------------------------------------------------------
def test_password_dialog_renders_three_masked_fields(view: Any) -> None:
    dialog = view.build_password_dialog()

    assert dialog.title == settings_view.PASSWORD_DIALOG_TITLE
    assert dialog.modal is True
    for name in (PASSWORD_FIELD_CURRENT, PASSWORD_FIELD_NEW, PASSWORD_FIELD_CONFIRM):
        field = view.password_field(name)
        assert isinstance(field, ft.TextField)
        assert field.password is True
    assert view.password_save_button.disabled is True


def test_password_dialog_enables_submit_when_all_fields_are_filled(
    view: Any,
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    settings_coordinator.app.show_shell(
        full_name="Admin", role=permissions.ROLE_ADMIN, user_id=5
    )
    settings_coordinator.open_change_password()
    dialog = view.password_dialog
    assert dialog is not None

    view.password_field(PASSWORD_FIELD_CURRENT).value = "Rahasia#2026"
    view.password_field(PASSWORD_FIELD_CURRENT).on_change(None)
    view.password_field(PASSWORD_FIELD_NEW).value = "Rahasia#2027"
    view.password_field(PASSWORD_FIELD_NEW).on_change(None)
    view.password_field(PASSWORD_FIELD_CONFIRM).value = "Rahasia#2027"
    view.password_field(PASSWORD_FIELD_CONFIRM).on_change(None)

    assert view.password_save_button.disabled is False

    view.password_save_button.on_click(None)

    assert stub_settings_logic.password_calls == [
        (5, "Rahasia#2026", "Rahasia#2027", "Rahasia#2027")
    ]


def test_password_dialog_cancel_pops_the_dialog(
    view: Any,
    settings_coordinator: SettingsCoordinator,
    settings_state: SettingsState,
    fake_page: Any,
) -> None:
    settings_coordinator.app.show_shell(
        full_name="Admin", role=permissions.ROLE_ADMIN, user_id=5
    )
    settings_coordinator.open_change_password()
    dialog = view.password_dialog
    assert dialog is not None

    dialog.actions[0].on_click(None)

    assert settings_state.is_password_dialog_open is False
    assert fake_page.dialogs == []


def test_password_dialog_shows_the_error_message(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.open_password_dialog()
    settings_state.password_error_message = "Password lama salah."

    view.build_password_dialog()

    assert view._password_error.visible is True
    assert view._password_error.value == "Password lama salah."


# ---------------------------------------------------------------------------
# Layer boundaries
# ---------------------------------------------------------------------------
def test_view_module_imports_no_sqlalchemy() -> None:
    source = Path(settings_view.__file__).read_text(encoding="utf-8")

    assert "import sqlalchemy" not in source
    assert "from sqlalchemy" not in source


def test_view_avoids_removed_flet_0x_apis() -> None:
    source = Path(settings_view.__file__).read_text(encoding="utf-8")

    for removed_api in REMOVED_FLET_0X_APIS:
        assert removed_api not in source, f"API Flet 0.x terdeteksi: {removed_api}"


# ---------------------------------------------------------------------------
# Manajemen User (Task 5.6.1)
# ---------------------------------------------------------------------------
def _user_row(
    user_id: int = 1,
    *,
    username: str = "operator1",
    role: str = ROLE_OPERATOR,
    is_active: bool = True,
) -> UserRow:
    """Build one detached account projection for the view cases."""
    return UserRow(
        id=user_id,
        username=username,
        full_name=f"Pengguna {username}",
        role=role,
        is_active=is_active,
    )


def test_build_panel_renders_the_user_management_section(view: Any) -> None:
    view.build_panel()

    for name in (
        FIELD_USER_USERNAME,
        FIELD_USER_FULL_NAME,
        FIELD_USER_PASSWORD,
        FIELD_USER_CONFIRM,
        FIELD_USER_PIN,
    ):
        assert isinstance(view.user_field(name), ft.TextField)
    assert view.user_field(FIELD_USER_PASSWORD).password is True
    assert view.user_field(FIELD_USER_CONFIRM).password is True
    assert view.user_field(FIELD_USER_PIN).password is True
    assert [option.key for option in view.user_role_dropdown.options] == [
        value for value, _ in ROLE_OPTIONS
    ]
    assert view.user_active_switch.value is True
    assert len(view.user_table.columns) == len(settings_view.USER_COLUMN_TITLES)
    assert view.user_empty_text.visible is True
    assert view.user_title.value == "Pengguna Baru"
    assert view.user_save_button.disabled is True
    assert view.user_toggle_button.disabled is True


def test_user_table_lists_the_stored_accounts(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.load_users(
        [
            _user_row(role=ROLE_SUPERVISOR),
            _user_row(2, username="operator2", is_active=False),
        ]
    )

    view.build_panel()

    assert view.user_empty_text.visible is False
    assert len(view.user_table.rows) == 2
    cells = [
        [cell.content.value for cell in row.cells]
        for row in view.user_table.rows
    ]
    assert cells[0] == [
        "operator1",
        "Pengguna operator1",
        "Supervisor",
        "Aktif",
    ]
    assert cells[1][3] == USER_INACTIVE_LABEL


def test_user_form_shows_the_selected_account(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.load_users([_user_row(role=ROLE_SUPERVISOR, is_active=False)])
    settings_state.select_user(1)
    settings_state.set_user_input(FIELD_USER_PASSWORD, "Rahasia#2026")

    view.build_panel()

    assert view.user_title.value == "Ubah operator1"
    assert view.user_field(FIELD_USER_USERNAME).value == "operator1"
    assert view.user_field(FIELD_USER_PASSWORD).value == "Rahasia#2026"
    assert view.user_role_dropdown.value == ROLE_SUPERVISOR
    assert view.user_active_switch.value is False
    assert view.user_table.rows[0].selected is True
    assert view.user_toggle_button.content == (
        settings_view.USER_ACTIVATE_LABEL
    )


def test_user_buttons_follow_the_state_guards(
    view: Any,
    settings_state: SettingsState,
) -> None:
    settings_state.set_user_input(FIELD_USER_USERNAME, "operator1")
    settings_state.set_user_input(FIELD_USER_FULL_NAME, "Operator Satu")
    settings_state.set_user_input(FIELD_USER_PASSWORD, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_CONFIRM, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_PIN, "123456")

    view.build_panel()

    assert view.user_save_button.disabled is False
    assert view.user_toggle_button.disabled is True
    assert view.user_toggle_button.content == settings_view.USER_DEACTIVATE_LABEL

    settings_state.is_user_busy = True
    view.refresh()

    assert view.user_save_button.disabled is True
    assert view.user_save_button.content == settings_view.USER_SAVING_LABEL
    assert view.user_field(FIELD_USER_USERNAME).disabled is True
    assert view.user_role_dropdown.disabled is True
    assert view.user_active_switch.disabled is True


def test_user_events_delegate_to_the_coordinator(
    view: Any,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    view.coordinator.app.show_shell(
        full_name="Admin",
        role=permissions.ROLE_ADMIN,
        user_id=7,
    )
    settings_state.set_user_input(FIELD_USER_USERNAME, "operator1")
    settings_state.set_user_input(FIELD_USER_FULL_NAME, "Operator Satu")
    settings_state.set_user_input(FIELD_USER_PASSWORD, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_CONFIRM, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_PIN, "123456")
    view.build_panel()

    view.user_field(FIELD_USER_FULL_NAME).value = "Operator Satu Baru"
    view.user_field(FIELD_USER_FULL_NAME).on_change(None)
    view.user_role_dropdown.value = ROLE_SUPERVISOR
    view.user_role_dropdown.on_select(None)
    view.user_active_switch.value = False
    view.user_active_switch.on_change(None)
    view.user_save_button.on_click(None)

    assert settings_state.user_full_name == "Operator Satu Baru"
    assert settings_state.user_role == ROLE_SUPERVISOR
    assert settings_state.user_active is False
    assert stub_settings_logic.save_user_calls == [(7, permissions.ROLE_ADMIN)]
    assert settings_state.success_message.startswith("Pengguna")


def test_user_selection_new_and_toggle_delegate(
    view: Any,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> None:
    view.coordinator.app.show_shell(
        full_name="Admin",
        role=permissions.ROLE_ADMIN,
        user_id=7,
    )
    stub_settings_logic.users = [_user_row()]
    settings_state.load_users(list(stub_settings_logic.users))
    view.build_panel()

    view.user_table.rows[0].on_select_change(None)

    assert settings_state.selected_user_id == 1

    view.user_toggle_button.on_click(None)

    assert stub_settings_logic.toggle_user_calls == [
        (1, 7, permissions.ROLE_ADMIN)
    ]

    view.user_new_button.on_click(None)

    assert settings_state.selected_user_id is None
    assert settings_state.user_username == ""


