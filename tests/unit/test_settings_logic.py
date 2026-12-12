"""Unit tests for the pure rules of ``modules.settings.settings_logic`` (T1.2.1).

These cases never touch a database: they cover the ``Decimal`` formulas
(``Margin Error = Jumlah x Kapasitas x %Error`` and ``Ambang Batas Valid``), the
Indonesian form parsing, and every validation rejection of ``save_settings``.
The persistence and backup cases live in ``test_settings_logic_db.py``.
"""

from __future__ import annotations

import asyncio
import re
from decimal import Decimal
from pathlib import Path

import pytest

from core.config import Settings
from core.exceptions import PluginError
from modules.settings import settings_logic
from modules.settings.settings_logic import (
    ALLOWED_BAUDRATES,
    ERROR_BAUDRATE_INVALID,
    ERROR_CAMERA_SOURCE_INVALID,
    ERROR_CAMERA_SOURCE_REQUIRED,
    ERROR_CAPACITY_POSITIVE,
    ERROR_CAPACITY_TOO_LARGE,
    ERROR_COM_PORT_EMPTY,
    ERROR_COM_PORT_INVALID,
    ERROR_DATA_BITS_INVALID,
    ERROR_ENDPOINT_TOO_LONG,
    ERROR_FLOW_CONTROL_INVALID,
    ERROR_MIN_NET_NEGATIVE,
    ERROR_PARITY_INVALID,
    ERROR_PERCENT_RANGE,
    ERROR_STOP_BITS_COMBINATION,
    ERROR_STOP_BITS_INVALID,
    ERROR_WEBCAM_INDEX_INVALID,
    MAX_CAMERA_DEVICE_INDEX,
    SettingsLogic,
    calculate_margin_error_kg,
    calculate_valid_threshold_kg,
    default_form_values,
    format_decimal_text,
    normalise_base_image_url,
    normalise_camera_source,
    normalise_com_port,
    parse_amount,
    parse_baudrate,
    parse_count,
    parse_data_bits,
    parse_flow_control,
    parse_parity,
    parse_stop_bits,
    slugify,
    validate_frame,
)
from modules.settings.settings_state import (
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_BOTH,
    FIELD_BAUDRATE,
    FIELD_BASE_IMAGE_URL,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_ENABLED,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_ROLE,
    FIELD_CAMERA_SOURCE,
    FIELD_CAMERA_TIMEOUT,
    FIELD_CAMERA_TRIGGER,
    FIELD_COM_PORT,
    FIELD_DATA_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    FIELD_PARITY,
    FIELD_STOP_BITS,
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


# ---------------------------------------------------------------------------
# UART frame: data bits / parity / stop bits / flow control
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [("5", 5), ("6", 6), ("7", 7), (" 8 ", 8)],
)
def test_parse_data_bits_accepts_the_uart_widths(raw: str, expected: int) -> None:
    assert parse_data_bits(raw) == expected


@pytest.mark.parametrize("raw", ["", "4", "9", "7.0", "tujuh", None])
def test_parse_data_bits_rejects_unknown_widths(raw: str | None) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_DATA_BITS_INVALID)):
        parse_data_bits(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("N", "N"), ("e", "E"), (" o ", "O"), ("M", "M"), ("s", "S")],
)
def test_parse_parity_accepts_the_pyserial_codes(raw: str, expected: str) -> None:
    assert parse_parity(raw) == expected


@pytest.mark.parametrize("raw", ["", "X", "none", "even", None])
def test_parse_parity_rejects_unknown_codes(raw: str | None) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_PARITY_INVALID)):
        parse_parity(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("1", "1"), ("1.5", "1.5"), (" 2 ", "2")],
)
def test_parse_stop_bits_accepts_the_pyserial_values(
    raw: str,
    expected: str,
) -> None:
    assert parse_stop_bits(raw) == expected


@pytest.mark.parametrize("raw", ["", "3", "1,5", None])
def test_parse_stop_bits_rejects_unknown_values(raw: str | None) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_STOP_BITS_INVALID)):
        parse_stop_bits(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("NONE", "NONE"),
        ("xonxoff", "XONXOFF"),
        (" RtsCts ", "RTSCTS"),
        ("dsrdtr", "DSRDTR"),
    ],
)
def test_parse_flow_control_accepts_the_handshake_modes(
    raw: str,
    expected: str,
) -> None:
    assert parse_flow_control(raw) == expected


@pytest.mark.parametrize("raw", ["", "RTS", "hardware", None])
def test_parse_flow_control_rejects_unknown_modes(raw: str | None) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_FLOW_CONTROL_INVALID)):
        parse_flow_control(raw)


@pytest.mark.parametrize(
    ("data_bits", "stop_bits"),
    [(5, "1"), (5, "1.5"), (7, "1"), (7, "2"), (8, "1"), (8, "2")],
)
def test_validate_frame_accepts_every_legal_combination(
    data_bits: int,
    stop_bits: str,
) -> None:
    validate_frame(data_bits, stop_bits)


@pytest.mark.parametrize("data_bits", [6, 7, 8])
def test_validate_frame_rejects_one_and_a_half_stop_bits(data_bits: int) -> None:
    with pytest.raises(ValueError, match=re.escape(ERROR_STOP_BITS_COMBINATION)):
        validate_frame(data_bits, "1.5")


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
# Camera source (HTTP auth, RTSP/RTMP DVR channel, local webcam)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://192.168.1.10/snapshot.jpg", "http://192.168.1.10/snapshot.jpg"),
        (
            "https://admin:sandi@192.168.1.10/ISAPI/x.jpg",
            "https://admin:sandi@192.168.1.10/ISAPI/x.jpg",
        ),
        (
            "rtsp://admin:sandi@192.168.1.64:554/Streaming/Channels/101",
            "rtsp://admin:sandi@192.168.1.64:554/Streaming/Channels/101",
        ),
        ("rtsps://192.168.1.64:322/live", "rtsps://192.168.1.64:322/live"),
        ("rtmp://192.168.1.64/live/ch1", "rtmp://192.168.1.64/live/ch1"),
        ("webcam:0", "webcam:0"),
        ("device:2", "webcam:2"),
        ("  webcam:007  ", "webcam:7"),
    ],
)
def test_normalise_camera_source_accepts_every_plugin_source(
    raw: str,
    expected: str,
) -> None:
    assert normalise_camera_source(raw, "Sumber kamera masuk") == expected


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_normalise_camera_source_returns_none_for_empty(
    raw: str | None,
) -> None:
    assert normalise_camera_source(raw, "Sumber kamera masuk") is None


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://cam/x.jpg",
        "cam/x.jpg",
        "192.168.1.10/snapshot.jpg",
        "http://",
    ],
)
def test_normalise_camera_source_rejects_an_unsupported_source(raw: str) -> None:
    message = ERROR_CAMERA_SOURCE_INVALID.format(label="Sumber kamera masuk")

    with pytest.raises(ValueError, match=re.escape(message)):
        normalise_camera_source(raw, "Sumber kamera masuk")


@pytest.mark.parametrize("raw", ["webcam:", "webcam:x", "webcam:-1", "webcam:17"])
def test_normalise_camera_source_rejects_an_invalid_webcam_index(raw: str) -> None:
    message = ERROR_WEBCAM_INDEX_INVALID.format(
        label="Sumber kamera masuk",
        maximum=MAX_CAMERA_DEVICE_INDEX,
    )

    with pytest.raises(ValueError, match=re.escape(message)):
        normalise_camera_source(raw, "Sumber kamera masuk")


def test_normalise_camera_source_rejects_a_too_long_source() -> None:
    message = ERROR_ENDPOINT_TOO_LONG.format(label="Sumber kamera masuk")

    with pytest.raises(ValueError, match=re.escape(message)):
        normalise_camera_source("http://cam/" + "a" * 260, "Sumber kamera masuk")


def test_save_settings_accepts_a_dvr_stream_and_a_webcam(
    logic: SettingsLogic,
    loaded_state: SettingsState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(SettingsLogic, "_mutate", lambda self, operation: 1)
    loaded_state.set_input(FIELD_BASE_IMAGE_URL, "//nas/images")

    assert logic.save_settings(user_id=1) is True
    assert loaded_state.error_message == ""
    assert loaded_state.success_message != ""
    assert loaded_state.scale_config_id == 1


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
    assert values[FIELD_DATA_BITS] == "8"
    assert values[FIELD_PARITY] == "N"
    assert values[FIELD_STOP_BITS] == "1"
    assert values[FIELD_FLOW_CONTROL] == "NONE"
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
        scale_data_bits=7,
        scale_parity="e",
        scale_stop_bits="2",
        scale_flow_control="rtscts",
        base_image_url="//nas/images",
    )

    values = default_form_values(settings)

    assert values[FIELD_COM_PORT] == "COM9"
    assert values[FIELD_BAUDRATE] == "19200"
    assert values[FIELD_DATA_BITS] == "7"
    assert values[FIELD_PARITY] == "E"
    assert values[FIELD_STOP_BITS] == "2"
    assert values[FIELD_FLOW_CONTROL] == "RTSCTS"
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
        (FIELD_DATA_BITS, "4", ERROR_DATA_BITS_INVALID),
        (FIELD_PARITY, "X", ERROR_PARITY_INVALID),
        (FIELD_STOP_BITS, "3", ERROR_STOP_BITS_INVALID),
        (FIELD_FLOW_CONTROL, "RTS", ERROR_FLOW_CONTROL_INVALID),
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


def test_save_settings_rejects_1_5_stop_bits_with_eight_data_bits(
    logic: SettingsLogic,
    loaded_state: SettingsState,
) -> None:
    loaded_state.set_input(FIELD_DATA_BITS, "8")
    loaded_state.set_input(FIELD_STOP_BITS, "1.5")

    assert logic.save_settings(user_id=1) is False
    assert ERROR_STOP_BITS_COMBINATION in loaded_state.error_message
    assert loaded_state.success_message == ""


def test_save_settings_without_state_is_rejected() -> None:
    with pytest.raises(ValueError):
        SettingsLogic().save_settings(user_id=1)


def test_logic_module_never_imports_flet() -> None:
    source = Path(settings_logic.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "from flet" not in source


# ---------------------------------------------------------------------------
# Uji Koneksi kamera (Task 5.5.2)
# ---------------------------------------------------------------------------
JPEG_PAYLOAD = b"\xff\xd8\xff\xe0jpeg-payload"


class _StubGrabber:
    """Camera grabber double that never touches a real device."""

    def __init__(self, payload: bytes = JPEG_PAYLOAD, error: Exception | None = None):
        self.payload = payload
        self.error = error
        self.calls: list[tuple[str, float, int]] = []
        self.closed = 0

    def grab(self, source: object, *, timeout_s: float, max_bytes: int) -> bytes:
        self.calls.append((str(getattr(source, "raw", source)), timeout_s, max_bytes))
        if self.error is not None:
            raise self.error
        return self.payload

    def close(self) -> None:
        self.closed += 1


def _prepare_camera(state: SettingsState, *, source: str = "webcam:0") -> None:
    """Fill the camera form the way the Settings screen does."""
    state.start_new_camera()
    state.set_camera_input(FIELD_CAMERA_CODE, "CAM-PLAT")
    state.set_camera_input(FIELD_CAMERA_NAME, "Kamera Nomor Polisi")
    state.set_camera_input(FIELD_CAMERA_ROLE, CAMERA_ROLE_PLATE)
    state.set_camera_input(FIELD_CAMERA_TRIGGER, CAMERA_TRIGGER_BOTH)
    state.set_camera_input(FIELD_CAMERA_SOURCE, source)
    state.set_camera_input(FIELD_CAMERA_TIMEOUT, "2.50")
    state.set_camera_flag(FIELD_CAMERA_ENABLED, True)


def test_test_camera_connection_reports_the_captured_frame(
    loaded_state: SettingsState,
) -> None:
    grabber = _StubGrabber()
    logic = SettingsLogic(loaded_state, grabber_factory=lambda: grabber)
    _prepare_camera(loaded_state)

    ok = asyncio.run(logic.test_camera_connection())

    assert ok is True
    assert loaded_state.camera_test_ok is True
    assert loaded_state.camera_test_message.startswith(
        "Koneksi kamera CAM-PLAT berhasil."
    )
    assert loaded_state.success_message == loaded_state.camera_test_message
    assert loaded_state.error_message == ""
    assert loaded_state.is_camera_busy is False
    assert grabber.calls[0][0] == "webcam:0"
    assert grabber.calls[0][1] == 2.5
    assert grabber.closed == 1


def test_test_camera_connection_reports_a_dead_camera(
    loaded_state: SettingsState,
) -> None:
    grabber = _StubGrabber(error=PluginError("Kamera mati"))
    logic = SettingsLogic(loaded_state, grabber_factory=lambda: grabber)
    _prepare_camera(loaded_state, source="http://kamera.local/snapshot.jpg")

    ok = asyncio.run(logic.test_camera_connection())

    assert ok is False
    assert loaded_state.camera_test_ok is False
    assert loaded_state.camera_test_message == (
        "Koneksi kamera CAM-PLAT gagal: Kamera mati"
    )
    assert loaded_state.error_message == loaded_state.camera_test_message
    assert loaded_state.success_message == ""
    assert loaded_state.is_camera_busy is False
    assert grabber.closed == 1


def test_test_camera_connection_translates_an_operating_system_error(
    loaded_state: SettingsState,
) -> None:
    grabber = _StubGrabber(error=OSError("port sibuk"))
    logic = SettingsLogic(loaded_state, grabber_factory=lambda: grabber)
    _prepare_camera(loaded_state)

    ok = asyncio.run(logic.test_camera_connection())

    assert ok is False
    assert "port sibuk" in loaded_state.camera_test_message
    assert loaded_state.is_camera_busy is False


def test_test_camera_connection_requires_a_source(
    loaded_state: SettingsState,
) -> None:
    grabber = _StubGrabber()
    logic = SettingsLogic(loaded_state, grabber_factory=lambda: grabber)
    _prepare_camera(loaded_state, source="")
    loaded_state.set_camera_flag(FIELD_CAMERA_ENABLED, False)

    ok = asyncio.run(logic.test_camera_connection())

    assert ok is False
    assert loaded_state.error_message == ERROR_CAMERA_SOURCE_REQUIRED.format(
        code="CAM-PLAT"
    )
    assert loaded_state.camera_test_message == ""
    assert loaded_state.is_camera_busy is False
    assert grabber.calls == []


