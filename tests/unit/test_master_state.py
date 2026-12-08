"""Unit tests for the Master Data state layer (Task T2.1.1).

The state is pure Python (``dataclasses`` only) so these cases run headless;
they pin the Indonesian metadata, the Indonesian number formatting, and the
mutable helpers the Coordinator calls (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.master_data.master_state import (
    DEFAULT_FORM_VALUES,
    ENTITY_LABELS,
    ENTITY_MATERIALS,
    ENTITY_ORDER,
    ENTITY_PARTNERS,
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    FIELD_MATERIAL_UNIT,
    FIELD_PARTNER_ADDRESS,
    FIELD_PARTNER_CODE,
    FIELD_PARTNER_NAME,
    FIELD_PARTNER_TYPE,
    FIELD_VEHICLE_PARTNER_ID,
    FIELD_VEHICLE_PLATE,
    FIELD_VEHICLE_TYPE_ID,
    FORM_FIELDS,
    PARTNER_TYPE_LABELS,
    PARTNER_TYPE_OPTIONS,
    SOURCE_HISTORY,
    SOURCE_MASTER,
    MasterDataState,
    MaterialRow,
    OptionChoice,
    PartnerRow,
    PlateSuggestion,
    VehicleRow,
    VehicleSnapshot,
    VehicleTypeRow,
    format_amount_text,
    format_kg,
)


def test_entity_metadata_is_complete() -> None:
    """Every entity has a label, a form and a set of default values."""
    assert ENTITY_ORDER == (
        ENTITY_VEHICLES,
        ENTITY_VEHICLE_TYPES,
        ENTITY_PARTNERS,
        ENTITY_MATERIALS,
    )
    assert set(ENTITY_LABELS) == set(ENTITY_ORDER)
    assert set(FORM_FIELDS) == set(ENTITY_ORDER)
    assert set(DEFAULT_FORM_VALUES) == set(ENTITY_ORDER)
    for entity, fields in FORM_FIELDS.items():
        assert set(DEFAULT_FORM_VALUES[entity]) == set(fields)
    assert set(PARTNER_TYPE_LABELS) == set(PARTNER_TYPE_OPTIONS)


def test_format_kg_uses_indonesian_separators() -> None:
    """Weights are rendered with dot thousands and comma decimals."""
    assert format_kg(Decimal("30000.5")) == "30.000,50"
    assert format_kg(1500) == "1.500,00"
    assert format_kg(None) == "-"


def test_format_amount_text_keeps_plain_decimal() -> None:
    """The editor prefill stays a parseable ``50000.00`` string."""
    assert format_amount_text(Decimal("50000.00")) == "50000.00"
    assert format_amount_text(None) == ""


def test_vehicle_type_row_renders_range_and_prefill() -> None:
    """The fleet type row exposes its tare range and editor prefill."""
    row = VehicleTypeRow(
        id=2,
        name="Tronton",
        min_tare_kg=Decimal("7000.00"),
        max_tare_kg=Decimal("12000.00"),
    )
    assert row.display_label == "Tronton"
    assert row.tare_range_display == "7.000,00 - 12.000,00 kg"
    assert row.as_form_values() == {
        "vehicle_type_name": "Tronton",
        "vehicle_type_min_tare_kg": "7000.00",
        "vehicle_type_max_tare_kg": "12000.00",
    }


def test_vehicle_row_falls_back_to_dash_for_optional_columns() -> None:
    """A vehicle without type/tare is still renderable."""
    row = VehicleRow(id=1, plate_number="L1234AB")
    assert row.display_label == "L1234AB"
    assert row.vehicle_type_display == "-"
    assert row.tare_display == "-"
    assert row.as_form_values() == {
        FIELD_VEHICLE_PLATE: "L1234AB",
        FIELD_VEHICLE_TYPE_ID: "",
        "vehicle_standard_tare_kg": "",
        FIELD_VEHICLE_PARTNER_ID: "",
    }

    filled = VehicleRow(
        id=1,
        plate_number="L1234AB",
        vehicle_type_id=2,
        vehicle_type_name="Tronton",
        standard_tare_kg=Decimal("8500.00"),
        default_partner_id=3,
        partner_name="PT Sumber Makmur",
    )
    assert filled.vehicle_type_display == "Tronton"
    assert filled.tare_display == "8.500,00 kg"
    assert filled.as_form_values()[FIELD_VEHICLE_TYPE_ID] == "2"
    assert filled.as_form_values()[FIELD_VEHICLE_PARTNER_ID] == "3"


def test_partner_row_labels_and_prefill() -> None:
    """The partner row names its relationship in Indonesian."""
    row = PartnerRow(
        id=3,
        code="CUST-001",
        name="PT Sumber Makmur",
        partner_type="CUSTOMER",
        address="Jl. Raya 1",
    )
    assert row.display_label == "CUST-001 - PT Sumber Makmur"
    assert row.partner_type_label == "Customer (Pembeli)"
    assert row.as_form_values() == {
        FIELD_PARTNER_CODE: "CUST-001",
        FIELD_PARTNER_NAME: "PT Sumber Makmur",
        FIELD_PARTNER_TYPE: "CUSTOMER",
        FIELD_PARTNER_ADDRESS: "Jl. Raya 1",
    }


def test_material_row_label_and_prefill() -> None:
    """The material row keeps its unit in the prefill."""
    row = MaterialRow(id=4, code="MTL-001", name="Pasir", unit="ton")
    assert row.display_label == "MTL-001 - Pasir"
    assert row.as_form_values()[FIELD_MATERIAL_UNIT] == "ton"


def test_plate_suggestion_and_snapshot_formatting() -> None:
    """Suggestions expose their label, source, and the snapshot its tare."""
    suggestion = PlateSuggestion(
        plate_number="L1234AB",
        source=SOURCE_HISTORY,
        detail="3 tiket terakhir",
    )
    assert suggestion.label == "L1234AB - 3 tiket terakhir"
    assert suggestion.is_from_history is True
    assert PlateSuggestion(plate_number="L9999ZZ").source == SOURCE_MASTER
    assert VehicleSnapshot(plate_number="L1234AB").tare_display == "-"
    snapshot = VehicleSnapshot(
        plate_number="L1234AB",
        vehicle_type_name="Tronton",
        standard_tare_kg=Decimal("8500.00"),
        partner_name="PT Sumber Makmur",
    )
    assert snapshot.tare_display == "8.500,00 kg"


def test_option_choice_key_is_text() -> None:
    """Dropdown keys are strings so the Flet dropdown can bind them."""
    assert OptionChoice(value=None, label="Tanpa jenis armada").key == ""
    assert OptionChoice(value=7, label="Tronton").key == "7"



def test_state_defaults_are_empty_and_vehicle_focused() -> None:
    """A fresh state shows the vehicle list and no selection."""
    state = MasterDataState()
    assert state.active_entity == ENTITY_VEHICLES
    assert state.entity_label == "Kendaraan"
    assert state.active_rows == []
    assert state.active_row_count == 0
    assert state.has_selection is False
    assert state.can_create is True
    assert state.can_edit is False
    assert state.can_request_delete is False
    assert state.is_plate_suggest_visible is True
    assert state.has_suggestions is False


def test_can_request_delete_needs_role_and_selection() -> None:
    """Only a selected row plus ``can_delete`` enables the Hapus button."""
    state = MasterDataState(can_delete=True)
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=1, plate_number="L1234AB")])
    state.select_row(1, "L1234AB")
    assert state.can_edit is True
    assert state.can_request_delete is True

    state.is_saving = True
    assert state.is_busy is True
    assert state.can_create is False
    assert state.can_request_delete is False


def test_set_rows_prunes_stale_selection() -> None:
    """A reload that drops the selected row clears the selection."""
    state = MasterDataState()
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=1, plate_number="L1234AB")])
    state.select_row(1, "L1234AB")
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=2, plate_number="B9XY")])
    assert state.has_selection is False

    state.select_row(2, "B9XY")
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=2, plate_number="B9XY")])
    assert state.selected_label == "B9XY"


def test_rows_for_unknown_entity_raises_indonesian_error() -> None:
    """An unknown entity key is a programming error with a friendly text."""
    state = MasterDataState()
    with pytest.raises(ValueError, match="tidak dikenal"):
        state.rows_for("unknown")
    with pytest.raises(ValueError, match="tidak dikenal"):
        state.set_rows("unknown", [])
    with pytest.raises(ValueError, match="tidak dikenal"):
        state.select_entity("unknown")


def test_find_row_returns_matching_row_or_none() -> None:
    """``find_row`` never raises for a ``None`` id."""
    state = MasterDataState()
    state.set_rows(ENTITY_PARTNERS, [PartnerRow(id=5, code="C1", name="PT A")])
    assert state.find_row(ENTITY_PARTNERS, 5) == PartnerRow(
        id=5, code="C1", name="PT A"
    )
    assert state.find_row(ENTITY_PARTNERS, 6) is None
    assert state.find_row(ENTITY_PARTNERS, None) is None


def test_select_entity_resets_transient_state() -> None:
    """Switching the tab closes the form and hides the plate search."""
    state = MasterDataState()
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=1, plate_number="L1234AB")])
    state.select_row(1, "L1234AB")
    state.open_form(ENTITY_VEHICLES, entity_id=1, label="L1234AB")
    state.set_plate_suggestions([PlateSuggestion(plate_number="L1234AB")])

    state.select_entity(ENTITY_PARTNERS)
    assert state.active_entity == ENTITY_PARTNERS
    assert state.entity_label == "Relasi"
    assert state.has_selection is False
    assert state.is_form_open is False
    assert state.plate_suggestions == []
    assert state.is_plate_suggest_visible is False


def test_set_choices_builds_dropdown_entries() -> None:
    """The vehicle editor always offers an empty option first."""
    state = MasterDataState()
    state.set_choices(
        [VehicleTypeRow(2, "Tronton", Decimal("0"), Decimal("30000"))],
        [PartnerRow(3, "CUST-001", "PT Sumber Makmur")],
    )
    assert [choice.key for choice in state.vehicle_type_choices] == ["", "2"]
    assert [choice.key for choice in state.partner_choices] == ["", "3"]
    assert state.partner_choices[1].label == "CUST-001 - PT Sumber Makmur"


def test_open_form_uses_defaults_then_row_prefill() -> None:
    """``Tambah`` starts from the defaults, ``Ubah`` from the row values."""
    state = MasterDataState()
    state.open_form(ENTITY_MATERIALS)
    assert state.is_form_open is True
    assert state.is_editing is False
    assert state.form_title == "Tambah Material"
    assert state.form_value(FIELD_MATERIAL_UNIT) == "kg"

    row = MaterialRow(id=4, code="MTL-001", name="Pasir", unit="ton")
    state.open_form(
        ENTITY_MATERIALS,
        row.as_form_values(),
        entity_id=row.id,
        label=row.display_label,
    )
    assert state.is_editing is True
    assert state.form_title == "Ubah Material"
    assert state.form_inputs() == row.as_form_values()
    assert state.selected_label == "MTL-001 - Pasir"

    state.close_form()
    assert state.is_form_open is False
    assert state.form_inputs() == {}
    assert state.form_entity_id is None


def test_set_form_input_validates_field_and_clears_error() -> None:
    """Only fields of the open form may be edited."""
    state = MasterDataState()
    with pytest.raises(ValueError, match="tidak dikenal"):
        state.set_form_input(FIELD_VEHICLE_PLATE, "L1234AB")

    state.open_form(ENTITY_VEHICLES)
    state.set_form_error("Nomor polisi wajib diisi.")
    state.set_form_input(FIELD_VEHICLE_PLATE, "L 1234 AB")
    assert state.form_value(FIELD_VEHICLE_PLATE) == "L 1234 AB"
    assert state.form_error_message == ""

    state.set_form_input(FIELD_VEHICLE_PLATE, None)
    assert state.form_value(FIELD_VEHICLE_PLATE) == ""


def test_delete_dialog_tracks_pending_row() -> None:
    """The confirmation dialog remembers which row is about to be deleted."""
    state = MasterDataState()
    state.open_delete_dialog(7, "MTL-001 - Pasir")
    assert state.is_delete_dialog_open is True
    assert state.pending_delete_id == 7
    assert state.pending_delete_label == "MTL-001 - Pasir"

    state.close_delete_dialog()
    assert state.is_delete_dialog_open is False
    assert state.pending_delete_id is None
    assert state.pending_delete_label == ""


def test_plate_query_and_suggestion_helpers() -> None:
    """Typing a plate publishes suggestions; emptying the box drops them."""
    state = MasterDataState()
    state.set_plate_suggestions(
        [
            PlateSuggestion(plate_number="L1234AB", detail="Tronton"),
            PlateSuggestion(plate_number="L1234AC"),
        ]
    )
    assert state.has_suggestions is True
    assert state.suggestion_labels == ["L1234AB - Tronton", "L1234AC"]

    state.set_plate_query("L12")
    assert state.plate_query == "L12"
    assert state.has_suggestions is True

    state.set_plate_query("   ")
    assert state.plate_query == "   "
    assert state.has_suggestions is False

    state.set_plate_suggestions([PlateSuggestion(plate_number="L1234AB")])
    state.clear_plate_suggestions()
    assert state.plate_suggestions == []


def test_clear_messages_drops_both_banners() -> None:
    """A new action starts from a clean message area."""
    state = MasterDataState(
        error_message="Gagal menyimpan.",
        success_message="Data berhasil disimpan.",
    )
    state.clear_messages()
    assert state.error_message == ""
    assert state.success_message == ""

