"""Unit tests for the pure rules of ``modules.settings.settings_logic`` (T1.2.1).

These cases never touch a database: they cover the ``Decimal`` formulas
(``Margin Error = Jumlah x Kapasitas x %Error`` and ``Ambang Batas Valid``), the
Indonesian form parsing, and every validation rejection of ``save_settings``.
The persistence and backup cases live in ``test_settings_logic_db.py``.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest

from core.config import Settings
from modules.settings import settings_logic
from modules.settings.settings_logic import (
    ALLOWED_BAUDRATES,
    ERROR_BAUDRATE_INVALID,
    ERROR_CAPACITY_POSITIVE,
    ERROR_CAPACITY_TOO_LARGE,
    ERROR_COM_PORT_EMPTY,
    ERROR_COM_PORT_INVALID,
    ERROR_MIN_NET_NEGATIVE,
    ERROR_PERCENT_RANGE,
    SettingsLogic,
    calculate_margin_error_kg,
    calculate_valid_threshold_kg,
    default_form_values,
    format_decimal_text,
    normalise_base_image_url,
    normalise_com_port,
    parse_amount,
    parse_baudrate,
    parse_count,
    slugify,
)
from modules.settings.settings_state import (
    FIELD_BAUDRATE,
    FIELD_BASE_IMAGE_URL,
    FIELD_COM_PORT,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    SettingsState,
)
from tests.fakes import SETTINGS_FORM


@pytest.fixture
def loaded_state() -> SettingsState:
    """State pre-filled with the default weighbridge parameters."""
    state = SettingsState()
    state.load_values(dict(SETTINGS_FORM))
    return state


@pytest.fixture
def logic(loaded_state: SettingsState) -> SettingsLogic:
    """Logic layer without a session (used for the pure rules)."""
    return SettingsLogic(loaded_state)


# ---------------------------------------------------------------------------
# parse_amount
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("50000", Decimal("50000")),
        ("50000.50", Decimal("50000.50")),
        ("50.000,50", Decimal("50000.50")),
        (" 50.000 ", Decimal("50.000")),
        ("0", Decimal("0")),
        ("-10.25", Decimal("-10.25")),
    ],
)
def test_parse_amount_accepts_indonesian_and_english_formats(
    raw: str,
    expected: Decimal,
) -> None:
    assert parse_amount(raw, "Kapasitas") == expected


@pytest.mark.parametrize("raw", ["", "   ", None, "abc", "12,3,4", "NaN", "Infinity"])
def test_parse_amount_rejects_invalid_text(raw: str | None) -> None:
    with pytest.raises(ValueError):
        parse_amount(raw, "Kapasitas")


def test_parse_amount_reports_the_field_label() -> None:
    with pytest.raises(ValueError, match="Kapasitas per load cell"):
        parse_amount("", "Kapasitas per load cell")


# ---------------------------------------------------------------------------
# parse_count / ports / baudrate
# ---------------------------------------------------------------------------
def test_parse_count_accepts_values_inside_the_range() -> None:
    assert parse_count("4", "Jumlah load cell", minimum=1, maximum=32) == 4


@pytest.mark.parametrize("raw", ["0", "33", "-1", "4.5", "empat", ""])
def test_parse_count_rejects_values_outside_the_range(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_count(raw, "Jumlah load cell", minimum=1, maximum=32)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("com3", "COM3"), (" COM12 ", "COM12"), ("/dev/ttyUSB0", "/dev/ttyUSB0")],
)
def test_normalise_com_port_uppercases_and_accepts_tty(raw: str, expected: str) -> None:
    assert normalise_com_port(raw) == expected


def test_normalise_com_port_rejects_empty_value() -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_COM_PORT_EMPTY)):
        normalise_com_port("   ")


@pytest.mark.parametrize("raw", ["COM0", "COM257", "LPT1", "COM", "usb0"])
def test_normalise_com_port_rejects_unknown_names(raw: str) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_COM_PORT_INVALID)):
        normalise_com_port(raw)


def test_parse_baudrate_accepts_supported_speeds() -> None:
    assert parse_baudrate("9600") == 9600
    assert parse_baudrate("115200") == 115200
    assert 9600 in ALLOWED_BAUDRATES


@pytest.mark.parametrize("raw", ["", "abc", "14400", "0", "9600.0"])
def test_parse_baudrate_rejects_unsupported_speeds(raw: str) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_BAUDRATE_INVALID)):
        parse_baudrate(raw)


@pytest.mark.parametrize(
    "raw",
    ["D:/timbang/images", "D:\\timbang\\images", "//nas/images", "/mnt/images",
     "http://server/images"],
)
def test_normalise_base_image_url_accepts_absolute_paths(raw: str) -> None:
    assert normalise_base_image_url(raw) == raw


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_normalise_base_image_url_returns_none_for_empty(raw: str | None) -> None:
    assert normalise_base_image_url(raw) is None


@pytest.mark.parametrize("raw", ["images", "timbang/images", "./images"])
def test_normalise_base_image_url_rejects_relative_paths(raw: str) -> None:
    with pytest.raises(ValueError):
        normalise_base_image_url(raw)


# ---------------------------------------------------------------------------
# Two layer tolerance formulas (Decimal only)
# ---------------------------------------------------------------------------
def test_margin_error_matches_the_blueprint_formula() -> None:
    margin = calculate_margin_error_kg(4, Decimal("50000"), Decimal("0.1"))

    assert margin == Decimal("200.00")
    assert isinstance(margin, Decimal)


def test_margin_error_rounds_half_up_to_two_decimals() -> None:
    margin = calculate_margin_error_kg(3, Decimal("3333.33"), Decimal("0.01"))

    assert margin == Decimal("1.00")


def test_margin_error_with_zero_percent_is_zero() -> None:
    assert calculate_margin_error_kg(4, Decimal("50000"), Decimal("0")) == Decimal(
        "0.00"
    )


def test_margin_error_rejects_negative_count() -> None:
    with pytest.raises(ValueError):
        calculate_margin_error_kg(-1, Decimal("50000"), Decimal("0.1"))


def test_valid_threshold_adds_the_margin_to_the_minimum_load() -> None:
    margin = calculate_margin_error_kg(4, Decimal("50000"), Decimal("0.1"))
    threshold = calculate_valid_threshold_kg(Decimal("50"), margin)

    assert threshold == Decimal("250.00")


def test_valid_threshold_rounds_to_two_decimals() -> None:
    assert calculate_valid_threshold_kg(
        Decimal("10.005"), Decimal("0.005")
    ) == Decimal("10.01")


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("50000.00"), "50000.00"),
        (Decimal("0.1000"), "0.1000"),
        (4, "4"),
        (None, ""),
    ],
)
def test_format_decimal_text(value: Decimal | int | None, expected: str) -> None:
    assert format_decimal_text(value) == expected


def test_slugify_builds_a_file_safe_name() -> None:
    assert slugify("Jembatan Timbang") == "jembatan-timbang"
    assert slugify("PT. Maju (2026)") == "pt-maju-2026"
    assert slugify("") == "data"


def test_default_form_values_falls_back_to_the_model_defaults() -> None:
    settings = Settings(_env_file=None, scale_com_port="", base_image_url="")

    values = default_form_values(settings)

    assert values[FIELD_COM_PORT] == "COM1"
    assert values[FIELD_BAUDRATE] == "9600"
    assert values[FIELD_LOADCELL_COUNT] == "4"
    assert values[FIELD_LOADCELL_CAPACITY_KG] == "50000.00"
    assert values[FIELD_LOADCELL_ERROR_PERCENT] == "0.1000"
    assert values[FIELD_MIN_NET_WEIGHT_KG] == "50.00"
    assert values[FIELD_BASE_IMAGE_URL] == ""


def test_default_form_values_uses_the_env_bootstrap() -> None:
    settings = Settings(
        _env_file=None,
        scale_com_port="COM9",
        scale_baudrate=19200,
        base_image_url="//nas/images",
    )

    values = default_form_values(settings)

    assert values[FIELD_COM_PORT] == "COM9"
    assert values[FIELD_BAUDRATE] == "19200"
    assert values[FIELD_BASE_IMAGE_URL] == "//nas/images"


# ---------------------------------------------------------------------------
# Read-only summary preview
# ---------------------------------------------------------------------------
def test_preview_thresholds_computes_both_values(
    logic: SettingsLogic,
    loaded_state: SettingsState,
) -> None:
    margin, threshold = logic.preview_thresholds()

    assert margin == Decimal("200.00")
    assert threshold == Decimal("250.00")
    assert loaded_state.margin_error_kg == Decimal("200.00")
    assert loaded_state.valid_threshold_kg == Decimal("250.00")
    assert loaded_state.margin_error_display == "200,00"
    assert loaded_state.valid_threshold_display == "250,00"
    assert loaded_state.summary_message == ""


def test_preview_thresholds_uses_the_edited_capacity(
    logic: SettingsLogic,
    loaded_state: SettingsState,
) -> None:
    loaded_state.set_input(FIELD_LOADCELL_CAPACITY_KG, "60.000,00")
    loaded_state.set_input(FIELD_LOADCELL_COUNT, "6")
    loaded_state.set_input(FIELD_LOADCELL_ERROR_PERCENT, "0,2")
    loaded_state.set_input(FIELD_MIN_NET_WEIGHT_KG, "100")

    margin, threshold = logic.preview_thresholds()

    assert margin == Decimal("720.00")
    assert threshold == Decimal("820.00")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (FIELD_LOADCELL_COUNT, ""),
        (FIELD_LOADCELL_COUNT, "0"),
        (FIELD_LOADCELL_CAPACITY_KG, "abc"),
        (FIELD_LOADCELL_ERROR_PERCENT, "101"),
        (FIELD_MIN_NET_WEIGHT_KG, "-1"),
    ],
)
def test_preview_thresholds_empties_the_summary_on_invalid_input(
    logic: SettingsLogic,
    loaded_state: SettingsState,
    field: str,
    value: str,
) -> None:
    loaded_state.set_input(field, value)

    result = logic.preview_thresholds()

    assert result is None
    assert loaded_state.has_thresholds is False
    assert loaded_state.summary_message


# ---------------------------------------------------------------------------
# save_settings validation (no database access)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "value", "expected_message"),
    [
        (FIELD_COM_PORT, "", ERROR_COM_PORT_EMPTY),
        (FIELD_COM_PORT, "LPT1", ERROR_COM_PORT_INVALID),
        (FIELD_BAUDRATE, "14400", ERROR_BAUDRATE_INVALID),
        (FIELD_LOADCELL_COUNT, "0", "Jumlah load cell"),
        (FIELD_LOADCELL_CAPACITY_KG, "0", ERROR_CAPACITY_POSITIVE),
        (FIELD_LOADCELL_CAPACITY_KG, "2000000", ERROR_CAPACITY_TOO_LARGE),
        (FIELD_LOADCELL_ERROR_PERCENT, "150", ERROR_PERCENT_RANGE),
        (FIELD_MIN_NET_WEIGHT_KG, "-5", ERROR_MIN_NET_NEGATIVE),
        (FIELD_BASE_IMAGE_URL, "images", "path absolut"),
    ],
)
def test_save_settings_rejects_invalid_input(
    logic: SettingsLogic,
    loaded_state: SettingsState,
    field: str,
    value: str,
    expected_message: str,
) -> None:
    loaded_state.set_input(field, value)

    assert logic.save_settings(user_id=1) is False
    assert expected_message in loaded_state.error_message
    assert loaded_state.success_message == ""
    assert loaded_state.has_thresholds is False


def test_save_settings_without_state_is_rejected() -> None:
    with pytest.raises(ValueError):
        SettingsLogic().save_settings(user_id=1)


def test_logic_module_never_imports_flet() -> None:
    source = Path(settings_logic.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "from flet" not in source


