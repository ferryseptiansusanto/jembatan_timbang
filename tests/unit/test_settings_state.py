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
    EMPTY_VALUE_DISPLAY,
    FIELD_BAUDRATE,
    FIELD_COM_PORT,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FORM_FIELDS,
    PASSWORD_FIELD_CONFIRM,
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    PASSWORD_FIELDS,
    SettingsState,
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

