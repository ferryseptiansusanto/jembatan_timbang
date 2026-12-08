"""Unit tests for the headless weighing logic helpers (Task T3.2.1).

Two groups are covered without a database and without a GUI page:

* the pure helpers (``quantize_weight`` ... ``build_photo_file_name``) that
  implement ``20-2-weighbridge-domain.md``,
* :meth:`WeighingLogic.store_photo` which copies the Surat Jalan photo into the
  ``BASE_IMAGE_URL`` folder and keeps only the relative path
  (``20-1-app-blueprint.md``).

The database round trip lives in ``tests/unit/test_weighing_logic_db.py``.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from modules.weighing import weighing_logic
from modules.weighing.weighing_logic import (
    ALLOWED_PHOTO_EXTENSIONS,
    ERROR_MATERIAL_MISSING,
    ERROR_PARTNER_MISSING,
    ERROR_STORAGE_NOT_CONFIGURED,
    MAX_PHOTO_BYTES,
    TARE_WARNING_PERCENT,
    WeighingLogic,
    build_photo_file_name,
    build_stage_1_values,
    build_tare_warning,
    compute_preview,
    detect_flow_type,
    format_ticket_time,
    normalize_optional_text,
    parse_choice_id,
    quantize_weight,
)
from modules.weighing.weighing_state import (
    FIELD_DO_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    FLOW_IN,
    FLOW_OUT,
    FLOW_ZERO_NET,
    WeighingState,
)

FIXED_MOMENT = datetime(2026, 12, 8, 9, 15, 30, tzinfo=UTC)


# -----------------------------------------------------------------------------
# Module hygiene
# -----------------------------------------------------------------------------
def test_logic_module_never_imports_flet() -> None:
    imported = [
        line
        for line in inspect.getsource(weighing_logic).splitlines()
        if line.startswith(("import ", "from "))
    ]

    assert "flet" not in vars(weighing_logic)
    assert not [line for line in imported if "flet" in line]


# -----------------------------------------------------------------------------
# Numeric helpers
# -----------------------------------------------------------------------------
def test_quantize_weight_rounds_half_up() -> None:
    assert quantize_weight(Decimal("12345.675")) == Decimal("12345.68")
    assert quantize_weight(Decimal("0")) == Decimal("0.00")


def test_normalize_optional_text_collapses_whitespace() -> None:
    assert normalize_optional_text("  Budi   Santoso ", "Nama", max_length=20) == (
        "Budi Santoso"
    )
    assert normalize_optional_text("   ", "Nama", max_length=20) is None
    assert normalize_optional_text(None, "Nama", max_length=20) is None



def test_normalize_optional_text_rejects_overflow() -> None:
    with pytest.raises(ValueError, match="maksimal 4 karakter"):
        normalize_optional_text("Budi Santoso", "Nama pengemudi", max_length=4)


def test_parse_choice_id_accepts_digits_only() -> None:
    assert parse_choice_id("12", "Relasi") == 12
    assert parse_choice_id("", "Relasi") is None
    assert parse_choice_id(None, "Relasi") is None

    with pytest.raises(ValueError, match="Relasi yang dipilih tidak valid"):
        parse_choice_id("CUST-001", "Relasi")


# -----------------------------------------------------------------------------
# Timbang 1 form validation
# -----------------------------------------------------------------------------
def _payload(**overrides: str) -> dict[str, str]:
    payload = {
        FIELD_PLATE_NUMBER: " b 1234 xy ",
        FIELD_DRIVER_NAME: "  Budi   Santoso ",
        FIELD_PARTNER_ID: "1",
        FIELD_MATERIAL_ID: "2",
        FIELD_DO_NUMBER: " DO-77 ",
        FIELD_SUPPLIER_WEIGHT: "12340,50",
    }
    payload.update(overrides)
    return payload


def test_build_stage_1_values_normalises_the_form() -> None:
    values = build_stage_1_values(_payload())

    assert values["plate_number"] == "B1234XY"
    assert values["driver_name"] == "Budi Santoso"
    assert values["partner_id"] == 1
    assert values["material_id"] == 2
    assert values["do_number"] == "DO-77"
    assert values["supplier_weight"] == Decimal("12340.50")


def test_build_stage_1_values_allows_optional_entries_to_be_empty() -> None:
    values = build_stage_1_values(
        _payload(
            **{
                FIELD_DRIVER_NAME: "  ",
                FIELD_PARTNER_ID: "",
                FIELD_MATERIAL_ID: "",
                FIELD_DO_NUMBER: "",
                FIELD_SUPPLIER_WEIGHT: " ",
            }
        )
    )

    assert values["driver_name"] is None
    assert values["partner_id"] is None
    assert values["material_id"] is None
    assert values["do_number"] is None
    assert values["supplier_weight"] is None


def test_build_stage_1_values_requires_a_plate_number() -> None:
    with pytest.raises(ValueError, match="Nomor polisi wajib diisi"):
        build_stage_1_values(_payload(**{FIELD_PLATE_NUMBER: "   "}))


def test_build_stage_1_values_rejects_zero_supplier_weight() -> None:
    with pytest.raises(ValueError, match="lebih besar dari nol"):
        build_stage_1_values(_payload(**{FIELD_SUPPLIER_WEIGHT: "0"}))


def test_build_stage_1_values_rejects_an_extreme_supplier_weight() -> None:
    with pytest.raises(ValueError, match="melebihi batas wajar"):
        build_stage_1_values(_payload(**{FIELD_SUPPLIER_WEIGHT: "1000001"}))


# -----------------------------------------------------------------------------
# Stage 2 derivation
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("weight_1", "weight_2", "expected"),
    [
        ("18500.00", "8000.00", FLOW_IN),
        ("8000.00", "18500.00", FLOW_OUT),
        ("8000.00", "8000.004", FLOW_ZERO_NET),
    ],
)
def test_detect_flow_type(
    weight_1: str,
    weight_2: str,
    expected: str,
) -> None:
    assert detect_flow_type(Decimal(weight_1), Decimal(weight_2)) == expected


def test_compute_preview_derives_gross_tare_net_and_variance() -> None:
    preview = compute_preview(
        Decimal("18500.00"),
        Decimal("8000.00"),
        Decimal("10525.00"),
    )

    assert preview.gross_kg == Decimal("18500.00")
    assert preview.tare_kg == Decimal("8000.00")
    assert preview.net_kg == Decimal("10500.00")
    assert preview.flow_type == FLOW_IN
    assert preview.supplier_weight_kg == Decimal("10525.00")
    assert preview.weight_variance_kg == Decimal("-25.00")


def test_compute_preview_without_supplier_weight() -> None:
    preview = compute_preview(Decimal("8000.00"), Decimal("18500.00"))

    assert preview.flow_type == FLOW_OUT
    assert preview.supplier_weight_kg is None
    assert preview.weight_variance_kg is None


def test_compute_preview_quantises_the_inputs() -> None:
    preview = compute_preview(Decimal("8000.004"), Decimal("18500.005"))

    assert preview.gross_kg == Decimal("18500.01")
    assert preview.tare_kg == Decimal("8000.00")
    assert preview.net_kg == Decimal("10500.01")


# -----------------------------------------------------------------------------
# Soft warnings and ticket clock
# -----------------------------------------------------------------------------
def test_build_tare_warning_is_silent_without_a_standard_tare() -> None:
    assert build_tare_warning(Decimal("8000.00"), None, "B1234XY") == ""
    assert build_tare_warning(Decimal("8000.00"), Decimal("0"), "B1234XY") == ""


def test_build_tare_warning_is_silent_within_the_tolerance() -> None:
    assert TARE_WARNING_PERCENT == Decimal("10.00")
    assert build_tare_warning(
        Decimal("8000.00"),
        Decimal("8000.00"),
        "B1234XY",
    ) == ""


def test_build_tare_warning_reports_the_deviation() -> None:
    warning = build_tare_warning(Decimal("9500.00"), Decimal("8000.00"), "B1234XY")

    assert "B1234XY" in warning
    assert "menyimpang" in warning
    assert "18,75%" in warning


def test_format_ticket_time_handles_none_and_aware_values() -> None:
    assert format_ticket_time(None) == "-"
    assert format_ticket_time(datetime(2026, 12, 8, 9, 15)) == "08/12/2026 09:15"


def test_format_ticket_time_converts_an_aware_moment_to_local_time() -> None:
    expected = datetime(2026, 12, 8, 9, 15, tzinfo=UTC).astimezone()

    rendered = format_ticket_time(datetime(2026, 12, 8, 9, 15, tzinfo=UTC))

    assert rendered == expected.strftime("%d/%m/%Y %H:%M")


# -----------------------------------------------------------------------------
# Photo file name
# -----------------------------------------------------------------------------
def test_build_photo_file_name_includes_plate_and_lowercase_suffix() -> None:
    name = build_photo_file_name(FIXED_MOMENT, " b 1234 xy ", ".JPG")

    assert name == "SJ-20261208-091530-B1234XY.jpg"


def test_build_photo_file_name_accepts_a_suffix_without_dot() -> None:
    name = build_photo_file_name(FIXED_MOMENT, None, "png")

    assert name == "SJ-20261208-091530.png"


def test_build_photo_file_name_strips_unsafe_plate_characters() -> None:
    name = build_photo_file_name(FIXED_MOMENT, "B-1234/XY!", ".jpeg")

    assert name == "SJ-20261208-091530-B1234XY.jpeg"


# -----------------------------------------------------------------------------
# Surat Jalan photo storage
# -----------------------------------------------------------------------------
def _photo_logic(state: WeighingState | None = None) -> WeighingLogic:
    return WeighingLogic(
        state if state is not None else WeighingState(plate_number="B1234XY"),
        None,
        user_id=1,
        role="OPERATOR",
        clock=lambda: FIXED_MOMENT,
    )


def _source_file(directory: Path, name: str = "surat-jalan.jpg") -> Path:
    path = directory / name
    path.write_bytes(b"fake-jpeg-payload")
    return path


def test_store_photo_copies_into_the_year_month_folder(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")
    logic = _photo_logic(state)
    source = _source_file(tmp_path)

    relative_path = logic.store_photo(source, storage_root=tmp_path / "images")

    assert relative_path == "2026/12/SJ-20261208-091530-B1234XY.jpg"
    assert state.photo_path == relative_path
    assert state.photo_name == "SJ-20261208-091530-B1234XY.jpg"
    assert (tmp_path / "images" / "2026" / "12" / state.photo_name).is_file()
    assert state.error_message == ""
    assert "tersimpan" in state.success_message


def test_store_photo_never_overwrites_an_existing_name(tmp_path: Path) -> None:
    source = _source_file(tmp_path)
    root = tmp_path / "images"
    first_state = WeighingState(plate_number="B1234XY")
    second_state = WeighingState(plate_number="B1234XY")

    _photo_logic(first_state).store_photo(source, storage_root=root)
    relative_path = _photo_logic(second_state).store_photo(
        source,
        storage_root=root,
    )

    assert second_state.photo_name == "SJ-20261208-091530-B1234XY-2.jpg"
    assert relative_path == "2026/12/SJ-20261208-091530-B1234XY-2.jpg"


def test_store_photo_rejects_a_missing_source(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")
    logic = _photo_logic(state)

    result = logic.store_photo(tmp_path / "hilang.jpg", storage_root=tmp_path)

    assert result is None
    assert state.photo_path == ""
    assert "tidak ditemukan" in state.error_message


def test_store_photo_rejects_an_empty_source_path(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")

    result = _photo_logic(state).store_photo("", storage_root=tmp_path)

    assert result is None
    assert "tidak ditemukan" in state.error_message


def test_store_photo_rejects_an_unsupported_extension(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")
    source = _source_file(tmp_path, "surat-jalan.txt")

    result = _photo_logic(state).store_photo(source, storage_root=tmp_path)

    assert result is None
    assert "tidak didukung" in state.error_message
    assert "jpg" in ALLOWED_PHOTO_EXTENSIONS[0]


def test_store_photo_rejects_an_empty_file(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")
    source = tmp_path / "kosong.jpg"
    source.write_bytes(b"")

    result = _photo_logic(state).store_photo(source, storage_root=tmp_path)

    assert result is None
    assert "kosong" in state.error_message


def test_store_photo_rejects_an_oversized_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = WeighingState(plate_number="B1234XY")
    source = _source_file(tmp_path)
    monkeypatch.setattr(weighing_logic, "MAX_PHOTO_BYTES", 4)
    assert MAX_PHOTO_BYTES > 4

    result = _photo_logic(state).store_photo(source, storage_root=tmp_path)

    assert result is None
    assert "melebihi batas" in state.error_message


def test_store_photo_requires_a_configured_storage_root(tmp_path: Path) -> None:
    state = WeighingState(plate_number="B1234XY")
    source = _source_file(tmp_path)

    result = _photo_logic(state).store_photo(source, storage_root="")

    assert result is None
    assert state.error_message == ERROR_STORAGE_NOT_CONFIGURED


def test_store_photo_replaces_the_previous_success_message(tmp_path: Path) -> None:
    state = WeighingState(
        plate_number="B1234XY",
        success_message="Pesan lama.",
    )
    source = _source_file(tmp_path)

    _photo_logic(state).store_photo(source, storage_root=tmp_path)

    assert "Pesan lama." not in state.success_message
    assert "tersimpan" in state.success_message


def test_reference_error_messages_are_defined() -> None:
    assert ERROR_PARTNER_MISSING == "Relasi yang dipilih tidak ditemukan."
    assert ERROR_MATERIAL_MISSING == "Material yang dipilih tidak ditemukan."




