"""Headless unit tests for the pure Master Data validators (Task T2.1.1).

``master_logic.py`` keeps every rule testable without a database session: the
plate number normalization shared with the weighing screen, the Indonesian
number parsing, and the per entity payload builders
(``06-testing-pytest.md``: happy path, edge case, negative case).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from models.master import normalize_plate_number
from modules.master_data.master_logic import (
    MAX_TARE_KG,
    VALIDATORS,
    build_material_values,
    build_partner_values,
    build_vehicle_type_values,
    build_vehicle_values,
    normalize_code,
    normalize_optional_text,
    normalize_text,
    normalize_unit,
    parse_amount,
    parse_amount_field,
    parse_choice_id,
    parse_optional_amount,
    parse_partner_type,
)
from modules.master_data.master_state import (
    ENTITY_MATERIALS,
    ENTITY_ORDER,
    ENTITY_PARTNERS,
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    FIELD_MATERIAL_CODE,
    FIELD_MATERIAL_NAME,
    FIELD_MATERIAL_UNIT,
    FIELD_PARTNER_ADDRESS,
    FIELD_PARTNER_CODE,
    FIELD_PARTNER_NAME,
    FIELD_PARTNER_TYPE,
    FIELD_VEHICLE_PARTNER_ID,
    FIELD_VEHICLE_PLATE,
    FIELD_VEHICLE_TARE,
    FIELD_VEHICLE_TYPE_ID,
    FIELD_VEHICLE_TYPE_MAX_TARE,
    FIELD_VEHICLE_TYPE_MIN_TARE,
    FIELD_VEHICLE_TYPE_NAME,
)


@pytest.mark.parametrize(
    ("raw_plate", "expected"),
    [
        ("L 1234 AB", "L1234AB"),
        ("l-1234-ab", "L1234AB"),
        ("b 9 xy", "B9XY"),
        ("L1234AB", "L1234AB"),
    ],
)
def test_normalize_plate_number_happy_path(raw_plate: str, expected: str) -> None:
    """Spaces, dashes, and lower case collapse into one canonical plate."""
    assert normalize_plate_number(raw_plate) == expected


@pytest.mark.parametrize("raw_plate", [None, "", "   ", "--"])
def test_normalize_plate_number_rejects_empty(raw_plate: str | None) -> None:
    """An empty plate is refused with an Indonesian message."""
    with pytest.raises(ValueError, match="wajib diisi"):
        normalize_plate_number(raw_plate)


def test_normalize_plate_number_edge_lengths() -> None:
    """The ``vehicles`` CHECK constraint ranges are enforced up front."""
    assert normalize_plate_number("A1B") == "A1B"
    with pytest.raises(ValueError, match="minimal"):
        normalize_plate_number("A1")
    with pytest.raises(ValueError, match="maksimal"):
        normalize_plate_number("L1234ABCDEFGH")


def test_normalize_text_and_optional_text() -> None:
    """Whitespace is collapsed and blank optional text becomes ``None``."""
    assert normalize_text("  Tronton   Diesel ", "Nama") == "Tronton Diesel"
    assert normalize_optional_text("  Jl.  Raya 1 ", "Alamat") == "Jl. Raya 1"
    assert normalize_optional_text("   ", "Alamat") is None
    with pytest.raises(ValueError, match="wajib diisi"):
        normalize_text("  ", "Nama jenis armada")
    with pytest.raises(ValueError, match="maksimal"):
        normalize_text("x" * 130, "Nama", max_length=120)


def test_normalize_code_upper_case_without_space() -> None:
    """Partner/material codes are stored in capitals."""
    assert normalize_code("cust-001", "Kode relasi") == "CUST-001"
    with pytest.raises(ValueError, match="spasi"):
        normalize_code("CUST 001", "Kode relasi")
    with pytest.raises(ValueError, match="wajib diisi"):
        normalize_code("", "Kode material")


def test_normalize_unit_defaults_and_lower_case() -> None:
    """The unit falls back to ``kg`` and is always lower case."""
    assert normalize_unit("KG") == "kg"
    assert normalize_unit("  ") == "kg"
    assert normalize_unit("Ton") == "ton"


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("8500.5", Decimal("8500.5")),
        ("8.500,50", Decimal("8500.50")),
        ("8500,50", Decimal("8500.50")),
        (" 0 ", Decimal("0")),
    ],
)
def test_parse_amount_accepts_indonesian_formats(
    raw_value: str,
    expected: Decimal,
) -> None:
    """Both ``8.500,50`` and ``8500.50`` are understood."""
    assert parse_amount(raw_value, "Berat") == expected


def test_parse_amount_rejects_invalid_values() -> None:
    """Empty, non numeric, and NaN amounts raise Indonesian errors."""
    with pytest.raises(ValueError, match="wajib diisi"):
        parse_amount("", "Berat")
    with pytest.raises(ValueError, match="angka"):
        parse_amount("delapan", "Berat")
    with pytest.raises(ValueError, match="angka"):
        parse_amount("NaN", "Berat")


def test_parse_amount_field_rounds_and_rejects_negative() -> None:
    """Amounts are quantized to two decimals and must be non negative."""
    assert parse_amount_field("8500.567", "Berat") == Decimal("8500.57")
    with pytest.raises(ValueError, match="negatif"):
        parse_amount_field("-1", "Berat")
    with pytest.raises(ValueError, match="tidak wajar"):
        parse_amount_field(str(MAX_TARE_KG + 1), "Berat")


def test_parse_optional_amount_keeps_blank_as_none() -> None:
    """An empty standard tare stays ``None`` instead of zero."""
    assert parse_optional_amount("", "Berat tara") is None
    assert parse_optional_amount("   ", "Berat tara") is None
    assert parse_optional_amount("8.500", "Berat tara") == Decimal("8500.00")


def test_parse_choice_id_and_partner_type() -> None:
    """Dropdown values are integers (or ``None``) and types are validated."""
    assert parse_choice_id("", "Jenis armada") is None
    assert parse_choice_id(" 7 ", "Jenis armada") == 7
    with pytest.raises(ValueError, match="tidak valid"):
        parse_choice_id("tronton", "Jenis armada")

    assert parse_partner_type("customer").value == "CUSTOMER"
    assert parse_partner_type("BOTH").value == "BOTH"


def test_build_vehicle_values_normalizes_every_field() -> None:
    """The vehicle payload stores the canonical plate and the chosen ids."""
    values = build_vehicle_values(
        {
            FIELD_VEHICLE_PLATE: "l 1234 ab",
            FIELD_VEHICLE_TYPE_ID: "2",
            FIELD_VEHICLE_TARE: "8.500,50",
            FIELD_VEHICLE_PARTNER_ID: "",
        }
    )
    assert values == {
        "plate_number": "L1234AB",
        "vehicle_type_id": 2,
        "standard_tare_kg": Decimal("8500.50"),
        "default_partner_id": None,
    }


def test_build_vehicle_values_requires_a_plate() -> None:
    """A blank plate is refused before touching the database."""
    with pytest.raises(ValueError, match="wajib diisi"):
        build_vehicle_values(
            {
                FIELD_VEHICLE_PLATE: "   ",
                FIELD_VEHICLE_TYPE_ID: "",
                FIELD_VEHICLE_TARE: "",
                FIELD_VEHICLE_PARTNER_ID: "",
            }
        )


def test_build_vehicle_type_values_validates_range() -> None:
    """The tare range must be ordered and non negative."""
    values = build_vehicle_type_values(
        {
            FIELD_VEHICLE_TYPE_NAME: "Tronton",
            FIELD_VEHICLE_TYPE_MIN_TARE: "7000",
            FIELD_VEHICLE_TYPE_MAX_TARE: "12000",
        }
    )
    assert values["name"] == "Tronton"
    assert values["min_tare_kg"] == Decimal("7000.00")
    assert values["max_tare_kg"] == Decimal("12000.00")

    with pytest.raises(ValueError, match="Batas atas"):
        build_vehicle_type_values(
            {
                FIELD_VEHICLE_TYPE_NAME: "Tronton",
                FIELD_VEHICLE_TYPE_MIN_TARE: "12000",
                FIELD_VEHICLE_TYPE_MAX_TARE: "7000",
            }
        )


def test_build_partner_values_normalizes_code_and_type() -> None:
    """Partner codes are upper case and the type becomes an enum."""
    values = build_partner_values(
        {
            FIELD_PARTNER_CODE: " cust-001 ",
            FIELD_PARTNER_NAME: " PT  Sumber Makmur ",
            FIELD_PARTNER_TYPE: "customer",
            FIELD_PARTNER_ADDRESS: "  ",
        }
    )
    assert values["code"] == "CUST-001"
    assert values["name"] == "PT Sumber Makmur"
    assert values["partner_type"].value == "CUSTOMER"
    assert values["address"] is None


def test_build_partner_values_negative_cases() -> None:
    """Unknown relationship values and empty names are rejected."""
    with pytest.raises(ValueError, match="CUSTOMER"):
        build_partner_values(
            {
                FIELD_PARTNER_CODE: "C1",
                FIELD_PARTNER_NAME: "PT A",
                FIELD_PARTNER_TYPE: "VENDOR",
                FIELD_PARTNER_ADDRESS: "",
            }
        )
    with pytest.raises(ValueError, match="wajib diisi"):
        build_partner_values(
            {
                FIELD_PARTNER_CODE: "C1",
                FIELD_PARTNER_NAME: " ",
                FIELD_PARTNER_TYPE: "BOTH",
                FIELD_PARTNER_ADDRESS: "",
            }
        )


def test_build_material_values_defaults_the_unit() -> None:
    """A blank unit falls back to ``kg`` and the code is upper case."""
    values = build_material_values(
        {
            FIELD_MATERIAL_CODE: "mtl-001",
            FIELD_MATERIAL_NAME: "Pasir",
            FIELD_MATERIAL_UNIT: "",
        }
    )
    assert values == {"code": "MTL-001", "name": "Pasir", "unit": "kg"}


def test_validators_cover_every_entity() -> None:
    """Each state entity has exactly one payload builder."""
    assert set(VALIDATORS) == set(ENTITY_ORDER)
    assert set(VALIDATORS) == {
        ENTITY_VEHICLES,
        ENTITY_VEHICLE_TYPES,
        ENTITY_PARTNERS,
        ENTITY_MATERIALS,
    }

    with pytest.raises(ValueError, match="CUSTOMER"):
        parse_partner_type("VENDOR")
