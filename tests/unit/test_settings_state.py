"""Unit tests for ``modules.settings.settings_state`` (Task T1.2.1).

Covers the happy path (form round-trip and formatted summary), the edge case (an
empty summary renders ``-``), and the negative case (unknown field names raise
``ValueError``). The module must stay free of ``flet`` and ``sqlalchemy``.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from modules.settings import settings_state
from modules.settings.settings_state import (
    BAUDRATE_OPTIONS,
    CAMERA_ROLE_DO,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_BOTH,
    CAMERA_TRIGGER_IN,
    EMPTY_VALUE_DISPLAY,
    FIELD_BAUDRATE,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_ENABLED,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_PREVIEW,
    FIELD_CAMERA_SOURCE,
    FIELD_COM_PORT,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_USER_CONFIRM,
    FIELD_USER_FULL_NAME,
    FIELD_USER_PASSWORD,
    FIELD_USER_PIN,
    FIELD_USER_ROLE,
    FIELD_USER_USERNAME,
    FORM_FIELDS,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    PASSWORD_FIELDS,
    ROLE_OPERATOR,
    ROLE_SUPERVISOR,
    UNCONFIGURED_CAMERA_SOURCE,
    USER_ACTIVE_LABEL,
    USER_FORM_FIELDS,
    USER_INACTIVE_LABEL,
    CameraRow,
    SettingsState,
    UserRow,
)


def test_new_state_starts_empty_and_ready(settings_state: SettingsState) -> None:
    assert settings_state.form_values() == {name: "" for name in FORM_FIELDS}
    assert settings_state.scale_config_id is None
    assert settings_state.has_thresholds is False
    assert settings_state.margin_error_display == EMPTY_VALUE_DISPLAY
    assert settings_state.valid_threshold_display == EMPTY_VALUE_DISPLAY
    assert settings_state.is_busy is False
    assert settings_state.can_save is True
    assert settings_state.error_message == ""
    assert settings_state.success_message == ""


def test_set_input_stores_the_raw_text(settings_state: SettingsState) -> None:
    settings_state.set_input(FIELD_COM_PORT, " com4 ")
    settings_state.set_input(FIELD_LOADCELL_COUNT, None)

    assert settings_state.input_value(FIELD_COM_PORT) == " com4 "
    assert settings_state.input_value(FIELD_LOADCELL_COUNT) == ""


def test_set_input_rejects_unknown_field(settings_state: SettingsState) -> None:
    with pytest.raises(ValueError):
        settings_state.set_input("port_tidak_ada", "COM1")

    with pytest.raises(ValueError):
        settings_state.input_value("port_tidak_ada")


def test_load_values_replaces_the_form_and_clears_messages(
    settings_state: SettingsState,
) -> None:
    settings_state.error_message = "pesan lama"
    settings_state.success_message = "pesan lama"

    settings_state.load_values(
        {
            FIELD_COM_PORT: "COM7",
            FIELD_BAUDRATE: "19200",
            FIELD_LOADCELL_CAPACITY_KG: "60000.00",
        },
        config_id=3,
    )

    assert settings_state.com_port == "COM7"
    assert settings_state.baudrate == "19200"
    assert settings_state.loadcell_capacity_kg == "60000.00"
    assert settings_state.loadcell_error_percent == ""
    assert settings_state.scale_config_id == 3
    assert settings_state.error_message == ""
    assert settings_state.success_message == ""


def test_thresholds_are_formatted_with_indonesian_separators(
    settings_state: SettingsState,
) -> None:
    settings_state.set_thresholds(Decimal("200.00"), Decimal("1250.50"))

    assert settings_state.has_thresholds is True
    assert settings_state.margin_error_display == "200,00"
    assert settings_state.valid_threshold_display == "1.250,50"
    assert settings_state.summary_message == ""


def test_clear_thresholds_keeps_the_reason(settings_state: SettingsState) -> None:
    settings_state.set_thresholds(Decimal("200.00"), Decimal("250.00"))

    settings_state.clear_thresholds("Kapasitas per load cell wajib diisi.")

    assert settings_state.has_thresholds is False
    assert settings_state.margin_error_kg is None
    assert settings_state.valid_threshold_kg is None
    assert settings_state.summary_message == "Kapasitas per load cell wajib diisi."


@pytest.mark.parametrize(
    ("loading", "saving", "backing_up", "can_save"),
    [
        (False, False, False, True),
        (True, False, False, False),
        (False, True, False, False),
        (False, False, True, False),
    ],
)
def test_can_save_tracks_the_busy_flags(
    settings_state: SettingsState,
    loading: bool,
    saving: bool,
    backing_up: bool,
    can_save: bool,
) -> None:
    settings_state.is_loading = loading
    settings_state.is_saving = saving
    settings_state.is_backing_up = backing_up

    assert settings_state.can_save is can_save


def test_baudrate_options_match_the_form_choices() -> None:
    assert BAUDRATE_OPTIONS[0] == "1200"
    assert "9600" in BAUDRATE_OPTIONS
    assert BAUDRATE_OPTIONS[-1] == "115200"
    assert all(option.isdigit() for option in BAUDRATE_OPTIONS)


def test_state_module_imports_neither_flet_nor_sqlalchemy() -> None:
    source = Path(settings_state.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "from flet" not in source
    assert "import sqlalchemy" not in source
    assert "from sqlalchemy" not in source


# ---------------------------------------------------------------------------
# Password dialog
# ---------------------------------------------------------------------------
def test_password_dialog_opens_empty(settings_state: SettingsState) -> None:
    settings_state.current_password_input = "sisa"
    settings_state.password_error_message = "pesan lama"

    settings_state.open_password_dialog()

    assert settings_state.is_password_dialog_open is True
    assert settings_state.is_changing_password is False
    assert settings_state.has_password_secret is False
    assert settings_state.password_error_message == ""
    assert settings_state.can_submit_password is False


def test_password_inputs_feed_the_submit_guard(
    settings_state: SettingsState,
) -> None:
    settings_state.open_password_dialog()

    settings_state.set_password_input(PASSWORD_FIELD_CURRENT, "lama#12345")
    settings_state.set_password_input(PASSWORD_FIELD_NEW, "baru#12345")
    assert settings_state.can_submit_password is False

    settings_state.set_password_input(PASSWORD_FIELD_CONFIRM, "baru#12345")

    assert settings_state.can_submit_password is True
    assert settings_state.password_value(PASSWORD_FIELD_CONFIRM) == "baru#12345"


def test_submit_guard_blocks_while_changing(settings_state: SettingsState) -> None:
    settings_state.open_password_dialog()
    for name in PASSWORD_FIELDS:
        settings_state.set_password_input(name, "rahasia#1")

    settings_state.is_changing_password = True

    assert settings_state.can_submit_password is False


def test_password_field_names_are_validated(settings_state: SettingsState) -> None:
    with pytest.raises(ValueError):
        settings_state.set_password_input("pin", "123456")

    with pytest.raises(ValueError):
        settings_state.password_value("pin")


def test_closing_the_dialog_wipes_every_secret(settings_state: SettingsState) -> None:
    settings_state.open_password_dialog()
    for name in PASSWORD_FIELDS:
        settings_state.set_password_input(name, "rahasia#1")
    settings_state.password_success_message = "Password berhasil diganti."

    settings_state.close_password_dialog()

    assert settings_state.is_password_dialog_open is False
    assert settings_state.has_password_secret is False
    assert settings_state.password_success_message == ""


# ---------------------------------------------------------------------------
# Role based camera editor (Task 5.5.2)
# ---------------------------------------------------------------------------
def _camera_row(
    camera_id: int = 1,
    *,
    code: str = "CAM-PLAT",
    role: str = CAMERA_ROLE_PLATE,
    trigger: str = CAMERA_TRIGGER_BOTH,
    source: str = "webcam:0",
    is_enabled: bool = True,
) -> CameraRow:
    """Build one detached camera projection for the state cases."""
    return CameraRow(
        id=camera_id,
        code=code,
        name=f"Kamera {code}",
        role=role,
        trigger=trigger,
        source=source,
        is_enabled=is_enabled,
    )


def test_camera_row_projects_the_indonesian_labels() -> None:
    row = _camera_row(source="")

    assert row.role_label == "Nomor Polisi"
    assert row.trigger_label == "Timbang 1 & 2"
    assert row.is_configured is False
    assert row.source_display == UNCONFIGURED_CAMERA_SOURCE
    assert row.summary == "Nomor Polisi \u00b7 Timbang 1 & 2"


def test_new_camera_form_starts_with_the_first_free_role(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras([_camera_row(1, role=CAMERA_ROLE_PLATE)])

    assert settings_state.next_free_camera_role() == CAMERA_ROLE_LOAD

    settings_state.load_cameras(
        [
            _camera_row(1, role=CAMERA_ROLE_PLATE),
            _camera_row(2, code="CAM-MUAT", role=CAMERA_ROLE_LOAD),
        ]
    )

    assert settings_state.next_free_camera_role() == CAMERA_ROLE_DO


def test_next_free_role_falls_back_to_plate_when_all_are_used(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras(
        [
            _camera_row(1, role=CAMERA_ROLE_PLATE),
            _camera_row(2, code="CAM-MUAT", role=CAMERA_ROLE_LOAD),
            _camera_row(3, code="CAM-SJ", role=CAMERA_ROLE_DO),
        ]
    )

    assert settings_state.next_free_camera_role() == CAMERA_ROLE_PLATE


def test_load_cameras_keeps_the_selected_camera(
    settings_state: SettingsState,
) -> None:
    rows = [_camera_row(), _camera_row(2, code="CAM-MUAT")]
    settings_state.load_cameras(rows)
    settings_state.select_camera(2)

    settings_state.load_cameras(rows)

    assert settings_state.camera_count == 2
    assert settings_state.selected_camera is not None
    assert settings_state.selected_camera.code == "CAM-MUAT"


def test_load_cameras_resets_a_vanished_selection(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras([_camera_row(), _camera_row(2, code="CAM-MUAT")])
    settings_state.select_camera(2)

    settings_state.load_cameras([_camera_row()])

    assert settings_state.selected_camera_id is None
    assert settings_state.camera_title == "Kamera Baru"


def test_select_camera_copies_the_row_into_the_form(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras(
        [
            _camera_row(
                trigger=CAMERA_TRIGGER_IN,
                source="rtsp://cam/stream",
                is_enabled=False,
            )
        ]
    )

    settings_state.select_camera(1)

    assert settings_state.camera_title == "Ubah CAM-PLAT"
    assert settings_state.camera_code == "CAM-PLAT"
    assert settings_state.camera_role == CAMERA_ROLE_PLATE
    assert settings_state.camera_trigger == CAMERA_TRIGGER_IN
    assert settings_state.camera_source == "rtsp://cam/stream"
    assert settings_state.camera_enabled is False
    assert settings_state.can_delete_camera is True


def test_start_new_camera_clears_the_form(settings_state: SettingsState) -> None:
    settings_state.load_cameras([_camera_row()])
    settings_state.select_camera(1)
    settings_state.set_camera_test(True, "Kamera siap dipakai.")

    settings_state.start_new_camera()

    assert settings_state.selected_camera_id is None
    assert settings_state.camera_code == ""
    assert settings_state.camera_source == ""
    assert settings_state.camera_role == CAMERA_ROLE_LOAD
    assert settings_state.camera_trigger == CAMERA_TRIGGER_BOTH
    assert settings_state.camera_test_message == ""
    assert settings_state.camera_test_ok is False


def test_camera_form_helpers_reject_unknown_fields(
    settings_state: SettingsState,
) -> None:
    with pytest.raises(ValueError):
        settings_state.set_camera_input("resolution", "1920x1080")

    with pytest.raises(ValueError):
        settings_state.camera_value("resolution")

    with pytest.raises(ValueError):
        settings_state.set_camera_flag("autofocus", True)

    with pytest.raises(ValueError):
        settings_state.camera_flag("autofocus")


def test_camera_form_round_trips_text_and_flags(
    settings_state: SettingsState,
) -> None:
    settings_state.set_camera_input(FIELD_CAMERA_CODE, "CAM-SJ")
    settings_state.set_camera_input(FIELD_CAMERA_SOURCE, None)
    settings_state.set_camera_flag(FIELD_CAMERA_ENABLED, True)
    settings_state.set_camera_flag(FIELD_CAMERA_PREVIEW, False)

    assert settings_state.camera_value(FIELD_CAMERA_CODE) == "CAM-SJ"
    assert settings_state.camera_value(FIELD_CAMERA_SOURCE) == ""
    assert settings_state.camera_flag(FIELD_CAMERA_ENABLED) is True
    assert settings_state.camera_flag(FIELD_CAMERA_PREVIEW) is False
    assert settings_state.camera_values()[FIELD_CAMERA_CODE] == "CAM-SJ"


def test_camera_submit_guards_follow_the_form(settings_state: SettingsState) -> None:
    assert settings_state.can_save_camera is False

    settings_state.set_camera_input(FIELD_CAMERA_CODE, "CAM-PLAT")
    settings_state.set_camera_input(FIELD_CAMERA_NAME, "Kamera Nomor Polisi")

    assert settings_state.can_save_camera is True
    assert settings_state.can_test_camera is False

    settings_state.set_camera_input(FIELD_CAMERA_SOURCE, "webcam:0")
    settings_state.camera_role = "PLAT"

    assert settings_state.can_save_camera is False

    settings_state.camera_role = CAMERA_ROLE_PLATE

    assert settings_state.can_save_camera is True
    assert settings_state.can_test_camera is True


def test_camera_busy_flag_disables_the_editor(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras([_camera_row()])
    settings_state.select_camera(1)
    settings_state.set_camera_input(FIELD_CAMERA_NAME, "Kamera Nomor Polisi")
    settings_state.set_camera_input(FIELD_CAMERA_SOURCE, "webcam:0")

    settings_state.is_camera_busy = True

    assert settings_state.can_save_camera is False
    assert settings_state.can_delete_camera is False
    assert settings_state.can_test_camera is False


def test_active_camera_count_counts_only_ready_cameras(
    settings_state: SettingsState,
) -> None:
    settings_state.load_cameras(
        [
            _camera_row(1, is_enabled=True),
            _camera_row(2, code="CAM-MUAT", source="", is_enabled=True),
            _camera_row(3, code="CAM-SJ", source="webcam:1", is_enabled=False),
        ]
    )

    assert settings_state.has_cameras is True
    assert settings_state.camera_count == 3
    assert settings_state.active_camera_count == 1


# ---------------------------------------------------------------------------
# User management editor (Task 5.6.1)
# ---------------------------------------------------------------------------
def _user_row(
    user_id: int = 1,
    *,
    username: str = "operator1",
    role: str = ROLE_OPERATOR,
    is_active: bool = True,
) -> UserRow:
    """Build one detached account projection for the state cases."""
    return UserRow(
        id=user_id,
        username=username,
        full_name=f"Pengguna {username}",
        role=role,
        is_active=is_active,
    )


def test_user_row_projects_the_indonesian_labels() -> None:
    active = _user_row(role=ROLE_SUPERVISOR)
    inactive = _user_row(2, username="operator2", is_active=False)

    assert active.role_label == "Supervisor"
    assert active.status_label == USER_ACTIVE_LABEL
    assert active.summary == "Supervisor \u00b7 Aktif"
    assert inactive.status_label == USER_INACTIVE_LABEL
    assert inactive.summary == "Operator \u00b7 Nonaktif"


def test_new_user_form_starts_as_a_blank_operator(
    settings_state: SettingsState,
) -> None:
    assert settings_state.has_users is False
    assert settings_state.selected_user is None
    assert settings_state.is_editing_user is False
    assert settings_state.user_title == "Pengguna Baru"
    assert settings_state.user_role == ROLE_OPERATOR
    assert settings_state.user_active is True
    expected = {name: "" for name in USER_FORM_FIELDS}
    expected[FIELD_USER_ROLE] = ROLE_OPERATOR
    assert settings_state.user_values() == expected
    assert settings_state.can_save_user is False
    assert settings_state.can_toggle_user is False


def test_user_form_round_trips_text_and_switch(
    settings_state: SettingsState,
) -> None:
    settings_state.set_user_input(FIELD_USER_USERNAME, "Operator.Satu")
    settings_state.set_user_input(FIELD_USER_FULL_NAME, None)
    settings_state.set_user_input(FIELD_USER_ROLE, ROLE_SUPERVISOR)
    settings_state.set_user_input(FIELD_USER_PIN, "123456")
    settings_state.set_user_active(False)

    assert settings_state.user_value(FIELD_USER_USERNAME) == "Operator.Satu"
    assert settings_state.user_value(FIELD_USER_FULL_NAME) == ""
    assert settings_state.user_role == ROLE_SUPERVISOR
    assert settings_state.user_pin == "123456"
    assert settings_state.user_active is False
    assert settings_state.user_values()[FIELD_USER_PIN] == "123456"


def test_user_form_helpers_reject_unknown_fields(
    settings_state: SettingsState,
) -> None:
    with pytest.raises(ValueError):
        settings_state.set_user_input("email", "operator@example.com")

    with pytest.raises(ValueError):
        settings_state.user_value("email")


def test_select_user_copies_the_row_and_clears_the_secrets(
    settings_state: SettingsState,
) -> None:
    settings_state.load_users([_user_row(role=ROLE_SUPERVISOR, is_active=False)])
    settings_state.set_user_input(FIELD_USER_PASSWORD, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_CONFIRM, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_PIN, "123456")

    settings_state.select_user(1)

    assert settings_state.user_title == "Ubah operator1"
    assert settings_state.user_username == "operator1"
    assert settings_state.user_role == ROLE_SUPERVISOR
    assert settings_state.user_active is False
    assert settings_state.user_password == ""
    assert settings_state.user_confirm_password == ""
    assert settings_state.user_pin == ""
    assert settings_state.is_editing_user is True
    assert settings_state.can_save_user is True
    assert settings_state.can_toggle_user is True


def test_load_users_resets_a_vanished_selection(
    settings_state: SettingsState,
) -> None:
    settings_state.load_users([_user_row(), _user_row(2, username="operator2")])
    settings_state.select_user(2)

    settings_state.load_users([_user_row()])

    assert settings_state.selected_user_id is None
    assert settings_state.user_title == "Pengguna Baru"

    settings_state.select_user(1)
    settings_state.select_user(None)

    assert settings_state.selected_user_id is None
    assert settings_state.user_username == ""

    settings_state.load_users(
        [_user_row(), _user_row(2, username="operator2", is_active=False)]
    )

    assert settings_state.user_count == 2
    assert settings_state.active_user_count == 1


def test_user_submit_guards_follow_the_form(
    settings_state: SettingsState,
) -> None:
    settings_state.set_user_input(FIELD_USER_USERNAME, "operator1")
    settings_state.set_user_input(FIELD_USER_FULL_NAME, "Operator Satu")

    assert settings_state.can_save_user is False

    settings_state.set_user_input(FIELD_USER_PASSWORD, "Rahasia#2026")
    settings_state.set_user_input(FIELD_USER_CONFIRM, "Rahasia#2026")

    assert settings_state.can_save_user is False

    settings_state.set_user_input(FIELD_USER_PIN, "123456")

    assert settings_state.can_save_user is True

    settings_state.set_user_input(FIELD_USER_ROLE, "MANAGER")

    assert settings_state.can_save_user is False

    settings_state.set_user_input(FIELD_USER_ROLE, ROLE_OPERATOR)
    settings_state.set_user_input(FIELD_USER_CONFIRM, "")

    assert settings_state.can_save_user is False


def test_user_busy_flag_disables_the_editor(
    settings_state: SettingsState,
) -> None:
    settings_state.load_users([_user_row()])
    settings_state.select_user(1)

    settings_state.is_user_busy = True

    assert settings_state.can_save_user is False
    assert settings_state.can_toggle_user is False


