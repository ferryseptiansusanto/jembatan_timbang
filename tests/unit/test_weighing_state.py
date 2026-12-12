"""Unit tests for the two stage weighing state layer (Task T3.2.1).

``WeighingState`` stays pure Python (``dataclasses`` and ``decimal`` only), so
these cases pin the Indonesian metadata, the kilogram parser and every mutation
the Coordinator triggers without a GUI page
(``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import inspect
from datetime import datetime
from decimal import Decimal

import pytest

from core.shell_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    SCALE_STATUS_SIMULATOR,
)
from modules.weighing import weighing_state
from modules.weighing.weighing_state import (
    EMPTY_VALUE_DISPLAY,
    FIELD_DO_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    FLOW_IN,
    FLOW_LABELS,
    FLOW_OUT,
    FLOW_ZERO_NET,
    FORM_FIELDS,
    PHOTO_EXTENSIONS,
    STABILITY_STABLE_TEXT,
    STABILITY_UNKNOWN_TEXT,
    STABILITY_UNSTABLE_TEXT,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    ChoiceOption,
    CloseRequest,
    OpenTicketRow,
    VoidRequest,
    WeighingState,
    WeightPreview,
    WeightThreshold,
    format_weight,
    parse_weight_text,
)


# -----------------------------------------------------------------------------
# Module hygiene and metadata
# -----------------------------------------------------------------------------
def test_state_module_imports_neither_flet_nor_sqlalchemy() -> None:
    assert "flet" not in vars(weighing_state)
    assert "sqlalchemy" not in vars(weighing_state)
    imported = [
        line
        for line in inspect.getsource(weighing_state).splitlines()
        if line.startswith(("import ", "from "))
    ]
    assert not [
        line
        for line in imported
        if "flet" in line or "sqlalchemy" in line
    ]



def test_stage_and_flow_metadata_is_complete() -> None:
    assert set(STAGE_LABELS) == {STAGE_IN, STAGE_OUT}
    assert set(FLOW_LABELS) == {FLOW_IN, FLOW_OUT, FLOW_ZERO_NET}
    assert FORM_FIELDS == (
        FIELD_PLATE_NUMBER,
        FIELD_DRIVER_NAME,
        FIELD_PARTNER_ID,
        FIELD_MATERIAL_ID,
        FIELD_DO_NUMBER,
        FIELD_SUPPLIER_WEIGHT,
    )
    assert all(extension.startswith(".") for extension in PHOTO_EXTENSIONS)
    assert all(extension.islower() for extension in PHOTO_EXTENSIONS)


# -----------------------------------------------------------------------------
# Kilogram parser and formatter
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("12340,5", Decimal("12340.50")),
        ("12.340,50", Decimal("12340.50")),
        ("12340.50", Decimal("12340.50")),
        ("12.340 kg", Decimal("12340.00")),
        (" 1.000 ", Decimal("1000.00")),
        ("0", Decimal("0.00")),
    ],
)
def test_parse_weight_text_accepts_indonesian_notation(
    raw_value: str,
    expected: Decimal,
) -> None:
    assert parse_weight_text(raw_value, "Berat") == expected


@pytest.mark.parametrize(
    ("raw_value", "fragment"),
    [
        ("", "wajib diisi"),
        ("   ", "wajib diisi"),
        ("dua belas", "harus berupa angka"),
        ("-5", "tidak boleh negatif"),
        ("1000001", "melebihi batas wajar"),
        ("NaN", "angka yang valid"),
    ],
)
def test_parse_weight_text_rejects_invalid_input(
    raw_value: str,
    fragment: str,
) -> None:
    with pytest.raises(ValueError) as error:
        parse_weight_text(raw_value, "Berat Surat Jalan")

    assert fragment in str(error.value)
    assert "Berat Surat Jalan" in str(error.value)


def test_parse_weight_text_handles_none() -> None:
    with pytest.raises(ValueError, match="wajib diisi"):
        parse_weight_text(None, "Berat")


def test_format_weight_renders_kilograms_or_placeholder() -> None:
    assert format_weight(None) == EMPTY_VALUE_DISPLAY
    assert format_weight(Decimal("12340.5")) == "12.340,50 kg"


# -----------------------------------------------------------------------------
# Value objects
# -----------------------------------------------------------------------------
def test_choice_option_is_hashable() -> None:
    option = ChoiceOption(value=3, label="CUST-003 - CV Maju")

    assert option in {option}
    assert option.label == "CUST-003 - CV Maju"


def test_open_ticket_row_renders_label_and_detail() -> None:
    row = OpenTicketRow(
        ticket_id=11,
        ticket_no="WB-20261208-0001",
        plate_number="B1234XY",
        weight_1_kg=Decimal("18500.00"),
        time_1_display="08/12/2026 08:30",
        partner_name="PT Sumber Makmur",
        material_name="Pasir Beton",
        do_number="DO-77",
    )

    assert row.weight_1_display == "18.500,00 kg"
    assert row.label == "WB-20261208-0001 · B1234XY · 18.500,00 kg"
    assert row.detail == (
        "08/12/2026 08:30 · DO DO-77 · PT Sumber Makmur · Pasir Beton"
    )


def test_open_ticket_row_without_optional_values() -> None:
    row = OpenTicketRow(ticket_id=1, ticket_no="WB-1", plate_number="B1")

    assert row.weight_1_display == EMPTY_VALUE_DISPLAY
    assert row.detail == "-"


def test_weight_preview_displays_every_field() -> None:
    preview = WeightPreview(
        gross_kg=Decimal("18500.00"),
        tare_kg=Decimal("8000.00"),
        net_kg=Decimal("10500.00"),
        flow_type=FLOW_IN,
        supplier_weight_kg=Decimal("10525.00"),
        weight_variance_kg=Decimal("-25.00"),
    )

    assert preview.gross_display == "18.500,00 kg"
    assert preview.tare_display == "8.000,00 kg"
    assert preview.net_display == "10.500,00 kg"
    assert preview.flow_display == FLOW_LABELS[FLOW_IN]
    assert preview.variance_display == "-25,00 kg"
    assert preview.variance_note.startswith("Netto lebih ringan")
    assert preview.is_inbound is True


def test_weight_preview_without_supplier_weight() -> None:
    preview = WeightPreview(
        gross_kg=Decimal("1000.00"),
        tare_kg=Decimal("400.00"),
        net_kg=Decimal("600.00"),
        flow_type=FLOW_OUT,
    )

    assert preview.supplier_weight_display == "Belum diisi"
    assert preview.variance_display == EMPTY_VALUE_DISPLAY
    assert preview.variance_note == ""
    assert preview.is_inbound is False


def test_weight_preview_renders_the_supplier_weight() -> None:
    preview = WeightPreview(supplier_weight_kg=Decimal("12340.50"))

    assert preview.supplier_weight_display == "12.340,50 kg"


def test_weight_preview_equal_net_and_supplier_weight() -> None:
    preview = WeightPreview(
        net_kg=Decimal("600.00"),
        supplier_weight_kg=Decimal("600.00"),
        weight_variance_kg=Decimal("0.00"),
    )

    assert preview.variance_display == "+0,00 kg"
    assert preview.variance_note == "Netto sama dengan Surat Jalan."


def test_weight_preview_overweight_note() -> None:
    preview = WeightPreview(weight_variance_kg=Decimal("12.50"))

    assert preview.variance_display == "+12,50 kg"
    assert preview.variance_note.startswith("Netto lebih berat")


# -----------------------------------------------------------------------------
# Scale indicator
# -----------------------------------------------------------------------------
def test_fresh_state_is_disconnected_and_cannot_start() -> None:
    state = WeighingState()

    assert state.stage == STAGE_IN
    assert state.is_stage_in is True
    assert state.is_stage_out is False
    assert state.stage_label == STAGE_LABELS[STAGE_IN]
    assert state.scale_status == SCALE_STATUS_DISCONNECTED
    assert state.is_connected is False
    assert state.weight_display == "----"
    assert state.stability_display == STABILITY_UNKNOWN_TEXT
    assert state.has_positive_reading is False
    assert state.can_start is False
    assert state.can_close is False
    assert state.zero_band_hint == ""


def test_apply_scale_updates_reading_and_stability() -> None:
    state = WeighingState()

    state.apply_scale(
        Decimal("18500.00"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )

    assert state.is_connected is True
    assert state.weight_display == "18.500,00"
    assert state.weight_stable is True
    assert state.stability_display == STABILITY_STABLE_TEXT
    assert state.has_positive_reading is True


def test_apply_scale_keeps_status_and_stability_when_omitted() -> None:
    state = WeighingState(
        scale_status=SCALE_STATUS_SIMULATOR,
        weight_stable=True,
    )

    state.apply_scale(Decimal("0.00"))

    assert state.scale_status == SCALE_STATUS_SIMULATOR
    assert state.weight_stable is True
    assert state.has_positive_reading is False
    assert state.stability_display == STABILITY_STABLE_TEXT


def test_stability_display_reports_unstable_and_unknown() -> None:
    state = WeighingState(
        scale_status=SCALE_STATUS_CONNECTED,
        weight_kg=Decimal("1200.00"),
        weight_stable=False,
    )

    assert state.stability_display == STABILITY_UNSTABLE_TEXT

    state.apply_scale(None)

    assert state.stability_display == STABILITY_UNKNOWN_TEXT


def test_needs_zero_return_until_the_platform_is_empty() -> None:
    state = WeighingState(pending_zero_return=True, weight_kg=Decimal("18500.00"))

    assert state.needs_zero_return is True
    assert "Platform belum kembali nol" in state.zero_band_hint
    assert "10,00 kg" in state.zero_band_hint

    state.apply_scale(Decimal("4.00"))

    assert state.needs_zero_return is False
    assert state.pending_zero_return is False
    assert state.zero_band_hint == ""


def test_needs_zero_return_is_false_without_a_reading() -> None:
    state = WeighingState(pending_zero_return=True, weight_kg=None)

    assert state.needs_zero_return is False


# -----------------------------------------------------------------------------
# Session and configuration
# -----------------------------------------------------------------------------
def test_sync_session_strips_the_identity() -> None:
    state = WeighingState()

    state.sync_session(4, "  Operator Satu  ", "  Operator ")

    assert state.operator_id == 4
    assert state.operator_name == "Operator Satu"
    assert state.role_label == "Operator"


def test_sync_session_tolerates_missing_values() -> None:
    state = WeighingState()

    state.sync_session(None, "", "")

    assert state.operator_id is None
    assert state.operator_name == ""
    assert state.role_label == ""


def test_apply_scale_config_ignores_none() -> None:
    state = WeighingState()

    state.apply_scale_config(None)

    assert state.zero_band_kg == Decimal("10.00")

    state.apply_scale_config(Decimal("5.50"))

    assert state.zero_band_kg == Decimal("5.50")


def test_set_options_prunes_a_vanished_selection() -> None:
    state = WeighingState(partner_id=9, material_id=9)

    state.set_options(
        [ChoiceOption(value=1, label="CUST-001 - PT A")],
        [ChoiceOption(value=1, label="MTL-001 - Pasir")],
    )

    assert state.partner_id is None
    assert state.material_id is None
    assert state.partner_options[0].value == 1
    assert state.material_options[0].value == 1


def test_set_options_keeps_a_valid_selection() -> None:
    state = WeighingState(partner_id=1, material_id=1)

    state.set_options(
        [ChoiceOption(value=1, label="CUST-001 - PT A")],
        [ChoiceOption(value=1, label="MTL-001 - Pasir")],
    )

    assert state.partner_id == 1
    assert state.material_id == 1


# -----------------------------------------------------------------------------
# Queue of OPEN tickets
# -----------------------------------------------------------------------------
def test_set_open_tickets_clears_a_vanished_selection() -> None:
    state = WeighingState(selected_ticket_id=99)

    state.set_open_tickets(
        [OpenTicketRow(ticket_id=1, ticket_no="WB-1", plate_number="B1")]
    )


    assert state.selected_ticket_id is None
    assert state.open_ticket_count == 1
    assert state.selected_ticket is None


def test_select_ticket_publishes_the_row() -> None:
    row = OpenTicketRow(ticket_id=5, ticket_no="WB-5", plate_number="B9")
    state = WeighingState(open_tickets=[row])

    state.select_ticket(5)

    assert state.selected_ticket is row

    state.select_ticket(None)

    assert state.selected_ticket is None


# -----------------------------------------------------------------------------
# Stage switching
# -----------------------------------------------------------------------------
def test_switch_stage_accepts_known_stages() -> None:
    state = WeighingState()

    state.switch_stage(STAGE_OUT)

    assert state.is_stage_out is True
    assert state.stage_label == STAGE_LABELS[STAGE_OUT]

    state.switch_stage(STAGE_IN)

    assert state.is_stage_in is True


def test_switch_stage_rejects_unknown_stage() -> None:
    state = WeighingState()

    with pytest.raises(ValueError, match="tidak dikenal"):
        state.switch_stage("SIDEWAYS")

    assert state.stage == STAGE_IN


# -----------------------------------------------------------------------------
# Form entries
# -----------------------------------------------------------------------------
def test_set_field_normalises_text_fields() -> None:
    state = WeighingState()

    state.set_field(FIELD_PLATE_NUMBER, "  b1234xy  ")
    state.set_field(FIELD_DRIVER_NAME, "  Budi  ")
    state.set_field(FIELD_DO_NUMBER, "  DO-77  ")
    state.set_field(FIELD_SUPPLIER_WEIGHT, " 12.340,50 ")

    assert state.plate_number == "B1234XY"
    assert state.driver_name == "Budi"
    assert state.do_number == "DO-77"
    assert state.supplier_weight_text == "12.340,50"


def test_set_field_converts_dropdown_keys() -> None:
    state = WeighingState()

    state.set_field(FIELD_PARTNER_ID, "3")
    state.set_field(FIELD_MATERIAL_ID, "4")

    assert state.partner_id == 3
    assert state.material_id == 4

    state.set_field(FIELD_PARTNER_ID, "")

    assert state.partner_id is None


def test_set_field_rejects_unknown_name_and_non_numeric_choice() -> None:
    state = WeighingState()

    with pytest.raises(ValueError, match="tidak dikenal"):
        state.set_field("unknown_field", "x")

    with pytest.raises(ValueError, match="Pilihan Relasi tidak valid"):
        state.set_field(FIELD_PARTNER_ID, "CUST-001")


def test_set_photo_and_reset_form() -> None:
    state = WeighingState()
    state.set_field(FIELD_PLATE_NUMBER, "B1234XY")
    state.set_photo("2026/12/SJ.jpg", "SJ.jpg")

    assert state.has_photo is True
    assert state.photo_display == "SJ.jpg"

    state.reset_form()

    assert state.has_photo is False
    assert state.photo_display == "Belum ada foto Surat Jalan."
    assert state.plate_number == ""


# -----------------------------------------------------------------------------
# Stage outcomes
# -----------------------------------------------------------------------------
def test_apply_stage_1_saved_stores_ticket_and_clears_form() -> None:
    state = WeighingState()
    state.set_field(FIELD_PLATE_NUMBER, "B1234XY")

    state.apply_stage_1_saved("WB-20261208-0001")

    assert state.last_ticket_no == "WB-20261208-0001"
    assert state.plate_number == ""
    assert state.stage == STAGE_IN


def test_apply_ticket_closed_requests_a_zero_return() -> None:
    preview = WeightPreview(net_kg=Decimal("10500.00"), flow_type=FLOW_IN)
    state = WeighingState(
        stage=STAGE_OUT,
        selected_ticket_id=8,
        weight_kg=Decimal("8000.00"),
    )

    state.apply_ticket_closed(
        "WB-20261208-0008",
        preview,
        tare_warning="Tara menyimpang dari master data.",
    )

    assert state.last_ticket_no == "WB-20261208-0008"
    assert state.preview is preview
    assert state.tare_warning == "Tara menyimpang dari master data."
    assert state.selected_ticket_id is None
    assert state.pending_zero_return is True
    assert state.stage == STAGE_IN
    assert state.needs_zero_return is True


def test_clear_messages_empties_both_banners() -> None:
    state = WeighingState(error_message="Gagal", success_message="Berhasil")

    state.clear_messages()

    assert state.error_message == ""
    assert state.success_message == ""


# -----------------------------------------------------------------------------
# Repaint signature
# -----------------------------------------------------------------------------
def test_signature_compares_equal_states() -> None:
    assert WeighingState().signature() == WeighingState().signature()


def test_signature_changes_when_a_field_changes() -> None:
    before = WeighingState().signature()
    state = WeighingState()
    state.set_field(FIELD_PLATE_NUMBER, "B1234XY")

    assert state.signature() != before


# -----------------------------------------------------------------------------
# Button enablement
# -----------------------------------------------------------------------------
def _ready_state(**overrides: object) -> WeighingState:
    """Build a stable, connected state with a plate number filled in."""
    values: dict[str, object] = {
        "scale_status": SCALE_STATUS_CONNECTED,
        "weight_kg": Decimal("18500.00"),
        "weight_stable": True,
        "plate_number": "B1234XY",
    }
    values.update(overrides)
    return WeighingState(**values)  # type: ignore[arg-type]


def test_can_start_requires_stable_reading_and_plate_number() -> None:
    assert _ready_state().can_start is True
    assert _ready_state(weight_stable=False).can_start is False
    assert _ready_state(plate_number="").can_start is False
    assert _ready_state(pending_zero_return=True).can_start is False
    assert _ready_state(is_busy=True).can_start is False
    assert _ready_state(stage=STAGE_OUT).can_start is False


def test_can_close_requires_selected_ticket_and_stable_reading() -> None:
    row = OpenTicketRow(ticket_id=2, ticket_no="WB-2", plate_number="B1234XY")

    assert (
        _ready_state(
            stage=STAGE_OUT,
            open_tickets=[row],
            selected_ticket_id=2,
        ).can_close
        is True
    )
    assert _ready_state(stage=STAGE_OUT).can_close is False
    assert (
        _ready_state(
            stage=STAGE_OUT,
            open_tickets=[row],
            selected_ticket_id=2,
            weight_stable=False,
        ).can_close
        is False
    )
    assert (
        _ready_state(
            stage=STAGE_OUT,
            open_tickets=[row],
            selected_ticket_id=2,
            is_busy=True,
        ).can_close
        is False
    )



# -----------------------------------------------------------------------------
# Task T3.3.1 - two layer tolerance, Zero-Net/Override, and VOID dialogs
# -----------------------------------------------------------------------------
def _sample_threshold() -> WeightThreshold:
    return WeightThreshold(
        min_net_weight_kg=Decimal("50.00"),
        margin_error_kg=Decimal("200.00"),
        threshold_kg=Decimal("250.00"),
    )


def _sample_preview(net_kg: Decimal = Decimal("100.00")) -> WeightPreview:
    return WeightPreview(
        gross_kg=Decimal("18500.00"),
        tare_kg=Decimal("18500.00") - net_kg,
        net_kg=net_kg,
        flow_type=FLOW_IN,
    )


def _sample_close_request() -> CloseRequest:
    return CloseRequest(
        ticket_id=7,
        ticket_no="WB-20261208-0002",
        plate_number="B1234XY",
        weight_2_kg=Decimal("18400.00"),
        preview=_sample_preview(),
        threshold=_sample_threshold(),
    )


def _sample_void_request() -> VoidRequest:
    return VoidRequest(
        ticket_id=7,
        ticket_no="WB-20261208-0002",
        plate_number="B1234XY",
    )


def test_weight_threshold_exposes_both_layers_and_the_valid_limit() -> None:
    threshold = _sample_threshold()

    assert threshold.min_net_display == "50,00 kg"
    assert threshold.margin_display == "200,00 kg"
    assert threshold.threshold_display == "250,00 kg"
    assert "250,00 kg" in threshold.hint()
    assert "50,00 kg" in threshold.hint()
    assert "200,00 kg" in threshold.hint()


@pytest.mark.parametrize(
    ("net_kg", "expected"),
    [
        (Decimal("0.00"), True),
        (Decimal("249.99"), True),
        (Decimal("250.00"), True),
        (Decimal("250.01"), False),
        (Decimal("5000.00"), False),
    ],
)
def test_weight_threshold_requires_decision_at_the_boundary(
    net_kg: Decimal,
    expected: bool,
) -> None:
    assert _sample_threshold().requires_decision(net_kg) is expected


def test_threshold_hint_is_available_on_the_state() -> None:
    state = WeighingState()

    assert state.threshold_hint == ""

    state.apply_threshold(_sample_threshold())

    assert "250,00 kg" in state.threshold_hint
    assert state.threshold is not None


def test_close_request_formats_the_blocked_timbang_2() -> None:
    request = _sample_close_request()

    assert request.net_display == "100,00 kg"
    assert request.weight_2_display == "18.400,00 kg"
    assert request.detail == (
        "WB-20261208-0002 · B1234XY · Netto 100,00 kg"
    )


def test_void_request_detail_shows_the_ticket_status() -> None:
    assert _sample_void_request().detail == "WB-20261208-0002 · B1234XY · OPEN"


def test_begin_close_decision_resets_the_dialog_entries() -> None:
    state = WeighingState()
    state.set_pin_input("9999")
    state.set_dialog_error("PIN salah")

    state.begin_close_decision(_sample_close_request())

    assert state.needs_close_decision is True
    assert state.pin_input == ""
    assert state.dialog_error == ""

    state.set_pin_input("  2468  ")

    assert state.pin_input == "2468"

    state.clear_close_decision()

    assert state.needs_close_decision is False
    assert state.pin_input == ""


def test_begin_void_resets_the_reason_and_pin() -> None:
    state = WeighingState()
    state.set_void_reason("alasan lama")

    state.begin_void(_sample_void_request())

    assert state.needs_void_decision is True
    assert state.void_reason == ""
    assert state.pin_input == ""

    state.set_void_reason("  salah   input  plat  nomor ")

    assert state.void_reason == "salah input plat nomor"

    state.clear_void()

    assert state.needs_void_decision is False
    assert state.void_reason == ""
    assert state.pin_input == ""


def test_can_void_selected_tracks_selection_and_busy_flag() -> None:
    row = OpenTicketRow(ticket_id=7, ticket_no="WB-7", plate_number="B1234XY")
    state = WeighingState(open_tickets=[row], selected_ticket_id=7)

    assert state.can_void_selected is True

    state.is_busy = True

    assert state.can_void_selected is False

    state.is_busy = False
    state.selected_ticket_id = None

    assert state.can_void_selected is False


def test_apply_ticket_voided_clears_the_selection_and_requests_zero_return() -> None:
    row = OpenTicketRow(
        ticket_id=7,
        ticket_no="WB-20261208-0002",
        plate_number="B1234XY",
    )
    state = WeighingState(open_tickets=[row], selected_ticket_id=7)
    state.begin_void(_sample_void_request())

    state.apply_ticket_voided("WB-20261208-0002")

    assert state.last_voided_ticket_no == "WB-20261208-0002"
    assert state.selected_ticket_id is None
    assert state.pending_zero_return is True
    assert state.needs_void_decision is False


def test_apply_ticket_voided_keeps_an_unrelated_selection() -> None:
    row = OpenTicketRow(ticket_id=9, ticket_no="WB-9", plate_number="B9999ZZ")
    state = WeighingState(open_tickets=[row], selected_ticket_id=9)
    state.begin_void(_sample_void_request())

    state.apply_ticket_voided("WB-20261208-0002")

    assert state.selected_ticket_id == 9
    assert state.pending_zero_return is False
    assert state.needs_void_decision is False


def test_apply_ticket_closed_dismisses_the_tolerance_decision() -> None:
    state = WeighingState()
    state.begin_close_decision(_sample_close_request())

    state.apply_ticket_closed("WB-20261208-0002", _sample_preview())

    assert state.needs_close_decision is False
    assert state.pin_input == ""
    assert state.last_ticket_no == "WB-20261208-0002"
    assert state.pending_zero_return is True
    assert state.stage == STAGE_IN


def test_signature_ignores_the_dialog_entries() -> None:
    state = WeighingState()
    before = state.signature()

    state.set_pin_input("2468")
    state.set_void_reason("salah input plat nomor")
    state.set_dialog_error("PIN salah")

    assert state.signature() == before

    state.begin_close_decision(_sample_close_request())

    assert state.signature() != before


# -----------------------------------------------------------------------------
# On screen CCTV preview (Task 5.4.2 + Task J.2 role based cameras)
# -----------------------------------------------------------------------------
PREVIEW_MOMENT = datetime(2026, 12, 11, 9, 15, 30)
PREVIEW_FRAME = b"\xff\xd8\xff\xe0preview-frame"
PLATE_ROLE = weighing_state.CAMERA_ROLE_PLATE
LOAD_ROLE = weighing_state.CAMERA_ROLE_LOAD
DO_ROLE = weighing_state.CAMERA_ROLE_DO


def test_camera_preview_is_hidden_by_default() -> None:
    state = WeighingState()

    assert state.camera_available is False
    assert state.has_camera_frame is False
    assert state.camera_auto is False
    assert state.camera_stage == STAGE_IN
    assert state.camera_stage_label == weighing_state.CAMERA_STAGE_LABELS[STAGE_IN]
    assert state.camera_roles == ()
    assert state.camera_summary_for(PLATE_ROLE) == (
        weighing_state.CAMERA_ROLE_UNAVAILABLE_TEXT
    )


def test_set_camera_roles_normalises_dedupes_and_ignores_unknown_roles() -> None:
    state = WeighingState(camera_available=True)

    state.set_camera_roles([" load ", PLATE_ROLE, "LOAD"])
    state.set_camera_roles([PLATE_ROLE, "load", "BOGUS"])

    assert state.camera_roles == (PLATE_ROLE, LOAD_ROLE)
    assert state.is_camera_role_visible("plate") is True
    assert state.is_camera_role_visible(DO_ROLE) is False


def test_set_camera_roles_drops_the_frames_of_roles_that_stop_firing() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([PLATE_ROLE, DO_ROLE])
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)
    state.apply_camera_frame(DO_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    state.set_camera_roles([PLATE_ROLE])

    assert state.camera_frame_for(PLATE_ROLE) == PREVIEW_FRAME
    assert state.camera_frame_for(DO_ROLE) == b""
    assert state.camera_status_for(DO_ROLE) == ""


def test_apply_camera_frame_stores_the_frame_and_the_clock() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([PLATE_ROLE])

    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    assert state.has_camera_frame is True
    assert state.camera_frame_for(PLATE_ROLE) == PREVIEW_FRAME
    assert state.camera_status_for(PLATE_ROLE) == (
        weighing_state.CAMERA_STATUS_LABEL.format(
            time="09:15:30",
            camera=weighing_state.CAMERA_ROLE_LABELS[PLATE_ROLE],
        )
    )
    assert state.camera_summary_for(PLATE_ROLE) == state.camera_status_for(
        PLATE_ROLE
    )
    assert state.camera_error_for(PLATE_ROLE) == ""
    assert state.camera_error_for(LOAD_ROLE) == ""


def test_apply_camera_frame_keeps_each_role_separate() -> None:
    state = WeighingState(camera_available=True)

    state.apply_camera_frame(LOAD_ROLE, b"\xff\xd8\xff\xe0load", PREVIEW_MOMENT)

    assert state.camera_frame_for(LOAD_ROLE) == b"\xff\xd8\xff\xe0load"
    assert state.camera_frame_for(PLATE_ROLE) == b""


def test_camera_summary_for_prefers_the_status_of_a_visible_role() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([LOAD_ROLE])
    state.apply_camera_frame(LOAD_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    assert state.camera_summary_for(LOAD_ROLE) == state.camera_status_for(LOAD_ROLE)
    assert state.camera_summary_for(PLATE_ROLE) == (
        weighing_state.CAMERA_ROLE_UNAVAILABLE_TEXT
    )


def test_apply_camera_frame_rejects_an_unknown_role() -> None:
    with pytest.raises(ValueError):
        WeighingState().apply_camera_frame("BOGUS", PREVIEW_FRAME, PREVIEW_MOMENT)


def test_apply_camera_frame_without_a_payload_reports_the_error() -> None:
    state = WeighingState(camera_available=True)

    state.apply_camera_frame(PLATE_ROLE, b"", PREVIEW_MOMENT)

    assert state.has_camera_frame is False
    assert state.camera_status_for(PLATE_ROLE) == ""
    assert state.camera_error_for(PLATE_ROLE) == weighing_state.CAMERA_ERROR_TEXT
    assert state.camera_summary_for(PLATE_ROLE) == (
        weighing_state.CAMERA_ERROR_TEXT
    )


def test_set_camera_error_keeps_the_last_good_frame() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([PLATE_ROLE])
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    state.set_camera_error(PLATE_ROLE, "   ")

    assert state.camera_error_for(PLATE_ROLE) == weighing_state.CAMERA_ERROR_TEXT
    assert state.has_camera_frame is True

    state.set_camera_error(PLATE_ROLE, "  Kamera mati.  ")
    assert state.camera_error_for(PLATE_ROLE) == "Kamera mati."


def test_set_camera_error_without_a_role_marks_every_visible_card() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([PLATE_ROLE, LOAD_ROLE])

    state.set_camera_error("", "Kamera mati.")

    assert state.camera_error_for(PLATE_ROLE) == "Kamera mati."
    assert state.camera_error_for(LOAD_ROLE) == "Kamera mati."
    assert state.camera_error_for(DO_ROLE) == ""


def test_set_camera_stage_drops_the_previous_frame() -> None:
    state = WeighingState(camera_available=True)
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    state.set_camera_stage(STAGE_OUT)

    assert state.camera_stage == STAGE_OUT
    assert state.camera_frame_for(PLATE_ROLE) == b""
    assert state.camera_status_for(PLATE_ROLE) == ""
    assert state.camera_error_for(PLATE_ROLE) == ""

    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)
    state.set_camera_stage(STAGE_OUT)

    assert state.has_camera_frame is True


def test_set_camera_stage_rejects_an_unknown_stage() -> None:
    with pytest.raises(ValueError):
        WeighingState().set_camera_stage("MIDDLE")


def test_set_camera_available_false_drops_the_frame_and_the_auto_flag() -> None:
    state = WeighingState(camera_available=True, camera_auto=True)
    state.set_camera_roles([PLATE_ROLE])
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    state.set_camera_available(False)

    assert state.camera_available is False
    assert state.camera_auto is False
    assert state.camera_roles == ()
    assert state.camera_frame_for(PLATE_ROLE) == b""


def test_set_camera_auto_requires_an_available_camera() -> None:
    state = WeighingState()

    state.set_camera_auto(True)

    assert state.camera_auto is False

    state.set_camera_available(True)
    state.set_camera_auto(True)

    assert state.camera_auto is True


def test_clear_camera_frames_forgets_every_preview() -> None:
    state = WeighingState(camera_available=True)
    state.set_camera_roles([PLATE_ROLE, LOAD_ROLE])
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)
    state.apply_camera_frame(LOAD_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    state.clear_camera_frames()

    assert state.camera_frames == {}
    assert state.camera_statuses == {}
    assert state.camera_errors == {}
    assert state.has_camera_frame is False


def test_signature_tracks_the_visible_preview_state() -> None:
    state = WeighingState(camera_available=True)
    before = state.signature()

    state.set_camera_roles([PLATE_ROLE])

    assert state.signature() != before

    after_roles = state.signature()
    state.apply_camera_frame(PLATE_ROLE, PREVIEW_FRAME, PREVIEW_MOMENT)

    assert state.signature() != after_roles

    after_frame = state.signature()
    state.camera_busy = True

    assert state.signature() == after_frame

    state.camera_busy = False
    state.set_camera_auto(True)

    assert state.signature() != after_frame



