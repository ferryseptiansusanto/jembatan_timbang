"""Unit tests for :mod:`modules.weighing.weighing_view` (Task T3.2.1).

The view is a pure Flet 1.x renderer: every assertion here checks that it
copies ``WeighingState`` values into its controls and that every user event is
forwarded to the coordinator (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import base64
import types
from datetime import datetime
from decimal import Decimal

import flet as ft

import modules.weighing.weighing_view as weighing_view
from core import theme
from core.shell_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    scale_status_label,
)
from modules.weighing.weighing_state import (
    CAMERA_ROLE_DO,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CHOICE_NONE_LABEL,
    EMPTY_VALUE_DISPLAY,
    FIELD_DO_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    FLOW_IN,
    STABILITY_STABLE_TEXT,
    STAGE_IN,
    STAGE_OUT,
    ChoiceOption,
    CloseRequest,
    OpenTicketRow,
    VoidRequest,
    WeighingState,
    WeightPreview,
    WeightThreshold,
)
from modules.weighing.weighing_view import WeighingView


class RecordingCoordinator:
    """Minimal stand-in keeping the coordinator calls made by the view."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def switch_stage(self, stage: str) -> None:
        self.calls.append(("switch_stage", stage))

    def update_field(self, name: str, value: str) -> None:
        self.calls.append(("update_field", name, value))

    def select_ticket(self, raw_value: str) -> None:
        self.calls.append(("select_ticket", raw_value))

    def reload_open_tickets(self) -> None:
        self.calls.append(("reload_open_tickets",))

    def pick_photo(self) -> None:
        self.calls.append(("pick_photo",))

    def save(self) -> None:
        self.calls.append(("save",))

    def open_void_dialog(self) -> None:
        self.calls.append(("open_void_dialog",))

    def close_as_zero_net(self) -> None:
        self.calls.append(("close_as_zero_net",))

    def submit_override(self) -> None:
        self.calls.append(("submit_override",))

    def cancel_close_decision(self) -> None:
        self.calls.append(("cancel_close_decision",))

    def update_pin(self, value: str | None) -> None:
        self.calls.append(("update_pin", value))

    def update_void_reason(self, value: str | None) -> None:
        self.calls.append(("update_void_reason", value))

    def submit_void(self) -> None:
        self.calls.append(("submit_void",))

    def cancel_void(self) -> None:
        self.calls.append(("cancel_void",))

    def refresh_camera_preview(self) -> None:
        self.calls.append(("refresh_camera_preview",))

    def set_camera_auto(self, enabled: bool) -> None:
        self.calls.append(("set_camera_auto", enabled))


def build_view() -> tuple[WeighingView, WeighingState, RecordingCoordinator]:
    """Create a view wired to a recording coordinator."""
    state = WeighingState()
    coordinator = RecordingCoordinator()
    view = WeighingView(state, coordinator)  # type: ignore[arg-type]
    return view, state, coordinator


def sample_ticket(ticket_id: int = 7) -> OpenTicketRow:
    """One ``OPEN`` ticket rendered in the queue dropdown."""
    return OpenTicketRow(
        ticket_id=ticket_id,
        ticket_no=f"WB-20261207-{ticket_id:04d}",
        plate_number="B1234XY",
        weight_1_kg=Decimal("18500.00"),
        time_1_display="07:10:00",
        partner_name="PT Sumber Jaya",
        material_name="Pasir Beton",
        do_number="DO-001",
    )


# -----------------------------------------------------------------------------
# Panel lifecycle
# -----------------------------------------------------------------------------
def test_build_panel_returns_a_container_and_exposes_root() -> None:
    view, _state, _coordinator = build_view()

    assert view.root is None

    panel = view.build_panel()

    assert isinstance(panel, ft.Container)
    assert view.root is panel
    assert view.form_column.controls  # the form rows are mounted
    assert view.build_panel() is view.root


def test_refresh_is_safe_before_the_panel_is_built() -> None:
    view, state, _coordinator = build_view()
    state.error_message = "Gagal memuat data referensi."

    view.refresh()

    assert view.error_text.value == "Gagal memuat data referensi."
    assert view.error_text.visible is True


# -----------------------------------------------------------------------------
# Stage switch
# -----------------------------------------------------------------------------
def test_stage_switch_marks_the_active_button() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.stage_label_text.value == state.stage_label
    assert view.stage_button(STAGE_IN).icon == ft.Icons.RADIO_BUTTON_CHECKED
    assert view.stage_button(STAGE_OUT).icon == ft.Icons.RADIO_BUTTON_UNCHECKED
    assert view.stage_button(STAGE_IN).bgcolor == theme.HIGHLIGHT_BACKGROUND_COLOR

    state.switch_stage(STAGE_OUT)
    view.refresh()

    assert view.stage_label_text.value == state.stage_label
    assert view.stage_button(STAGE_IN).icon == ft.Icons.RADIO_BUTTON_UNCHECKED
    assert view.stage_button(STAGE_OUT).icon == ft.Icons.RADIO_BUTTON_CHECKED
    assert view.stage_button(STAGE_OUT).bgcolor == theme.HIGHLIGHT_BACKGROUND_COLOR
    assert view.form_locked_hint.visible is True
    assert view.photo_button.disabled is True
    assert view.save_button.content == weighing_view.SAVE_STAGE_OUT_LABEL
    assert view.save_button.icon == ft.Icons.LOCK
    assert view.save_button.tooltip == weighing_view.SAVE_TOOLTIP_STAGE_OUT


def test_save_button_follows_the_stage_rules() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.save_button.content == weighing_view.SAVE_STAGE_IN_LABEL
    assert view.save_button.icon == ft.Icons.SAVE
    assert view.save_button.tooltip == weighing_view.SAVE_TOOLTIP_STAGE_IN
    assert view.save_button.disabled == (not state.can_start)
    assert view.save_button.disabled is True


# -----------------------------------------------------------------------------
# Form and dropdown binding
# -----------------------------------------------------------------------------
def test_form_fields_mirror_the_state() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    state.set_field(FIELD_PLATE_NUMBER, "b1234xy")
    state.set_field(FIELD_DRIVER_NAME, "Budi")
    state.set_field(FIELD_DO_NUMBER, "DO-001")
    state.set_field(FIELD_SUPPLIER_WEIGHT, "12.000,00")
    view.refresh()

    assert view.field(FIELD_PLATE_NUMBER).value == "B1234XY"
    assert view.field(FIELD_DRIVER_NAME).value == "Budi"
    assert view.field(FIELD_DO_NUMBER).value == "DO-001"
    assert view.field(FIELD_SUPPLIER_WEIGHT).value == "12.000,00"
    assert view.field_value(FIELD_PLATE_NUMBER) == "B1234XY"
    assert view.field(FIELD_PLATE_NUMBER).disabled is False


def test_dropdowns_are_filled_once_and_kept_in_sync() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    state.set_options(
        [ChoiceOption(value=3, label="PT Sumber Jaya")],
        [ChoiceOption(value=9, label="Pasir Beton")],
    )
    state.set_field(FIELD_PARTNER_ID, "3")
    view.refresh()

    partner = view.dropdown(FIELD_PARTNER_ID)
    assert [option.text for option in partner.options] == [
        CHOICE_NONE_LABEL,
        "PT Sumber Jaya",
    ]
    assert partner.value == "3"
    assert view.field_value(FIELD_PARTNER_ID) == "3"
    assert view.dropdown(FIELD_MATERIAL_ID).value == ""

    rendered = partner.options
    view.refresh()

    assert partner.options is rendered  # options are rebuilt only on change

    state.switch_stage(STAGE_OUT)
    view.refresh()

    assert partner.disabled is True
    assert view.dropdown(FIELD_MATERIAL_ID).disabled is True


# -----------------------------------------------------------------------------
# Surat Jalan photo card
# -----------------------------------------------------------------------------
def test_photo_card_shows_the_stored_relative_path() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.photo_text.value == state.photo_display
    assert view.photo_path_text.visible is False

    state.set_photo("2026/12/WB-20261207-0001_sj.jpg", "WB-20261207-0001_sj.jpg")
    view.refresh()

    assert view.photo_text.value == "WB-20261207-0001_sj.jpg"
    assert view.photo_text.color == theme.SUCCESS_COLOR
    assert view.photo_path_text.visible is True
    assert view.photo_path_text.value == weighing_view.PHOTO_PATH_LABEL.format(
        path="2026/12/WB-20261207-0001_sj.jpg"
    )
    assert view.photo_button.disabled is False


# -----------------------------------------------------------------------------
# Indicator, preview and queue
# -----------------------------------------------------------------------------
def test_indicator_reflects_the_scale_reading() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.weight_text.value == state.weight_display
    assert view.weight_text.color == theme.MUTED_TEXT_COLOR

    state.apply_scale(
        Decimal("12340.50"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )
    view.refresh()

    assert view.weight_text.value == "12.340,50"
    assert view.weight_text.color == theme.BRAND_SEED_COLOR
    assert view.status_text.value == (
        f"{weighing_view.INDICATOR_STATUS_LABEL}: "
        f"{scale_status_label(SCALE_STATUS_CONNECTED)}"
    )
    assert view.status_text.color == theme.SUCCESS_COLOR
    assert STABILITY_STABLE_TEXT in view.stability_text.value
    assert view.stability_text.color == theme.SUCCESS_COLOR

    state.apply_scale(None, stable=False, status=SCALE_STATUS_DISCONNECTED)
    view.refresh()

    assert view.status_text.color == theme.DANGER_COLOR
    assert view.weight_text.color == theme.MUTED_TEXT_COLOR
    assert view.stability_text.color == theme.MUTED_TEXT_COLOR


def test_zero_return_hint_is_toggled() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.zero_hint_text.visible is False

    state.pending_zero_return = True
    state.apply_scale(Decimal("8000.00"), stable=True, status=SCALE_STATUS_CONNECTED)
    view.refresh()

    assert state.needs_zero_return is True
    assert view.zero_hint_text.visible is True
    assert view.zero_hint_text.value == state.zero_band_hint

    state.apply_scale(Decimal("0.00"), stable=True, status=SCALE_STATUS_CONNECTED)
    view.refresh()

    assert view.zero_hint_text.visible is False


def test_preview_card_renders_the_calculation() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.gross_value.value == EMPTY_VALUE_DISPLAY
    assert view.net_value.value == EMPTY_VALUE_DISPLAY
    assert view.variance_note.value == ""
    assert view.last_ticket_text.visible is False

    preview = WeightPreview(
        gross_kg=Decimal("18500.00"),
        tare_kg=Decimal("8000.00"),
        net_kg=Decimal("10500.00"),
        flow_type=FLOW_IN,
        supplier_weight_kg=Decimal("10600.00"),
        weight_variance_kg=Decimal("-100.00"),
    )
    state.apply_ticket_closed("WB-20261207-0001", preview, tare_warning="Tara janggal")
    view.refresh()

    assert view.gross_value.value == preview.gross_display
    assert view.tare_value.value == preview.tare_display
    assert view.net_value.value == preview.net_display
    assert view.flow_value.value == preview.flow_display
    assert view.variance_value.value == preview.variance_display
    assert view.variance_note.value == preview.variance_note
    assert view.tare_warning_text.visible is True
    assert view.tare_warning_text.value == "Tara janggal"
    assert view.last_ticket_text.visible is True
    assert view.last_ticket_text.value == weighing_view.LAST_TICKET_LABEL.format(
        ticket_no="WB-20261207-0001"
    )
    assert view.save_button.content == weighing_view.SAVE_STAGE_IN_LABEL


def test_queue_dropdown_lists_the_open_tickets() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.ticket_dropdown.disabled is True
    assert view.ticket_detail_text.value == weighing_view.QUEUE_EMPTY_TEXT
    assert view.queue_count_text.value == weighing_view.QUEUE_COUNT_TEXT.format(
        count=0
    )

    state.set_open_tickets([sample_ticket(7), sample_ticket(8)])
    state.select_ticket(8)
    view.refresh()

    assert view.ticket_dropdown.disabled is False
    assert [option.key for option in view.ticket_dropdown.options] == ["7", "8"]
    assert view.ticket_dropdown.value == "8"
    assert view.ticket_detail_text.value == sample_ticket(8).detail
    assert view.queue_count_text.value == weighing_view.QUEUE_COUNT_TEXT.format(
        count=2
    )

    rows = view.ticket_dropdown.options
    view.refresh()

    assert view.ticket_dropdown.options is rows

    state.set_open_tickets([])
    view.refresh()

    assert view.ticket_dropdown.disabled is True
    assert view.ticket_dropdown.value is None
    assert view.ticket_detail_text.value == weighing_view.QUEUE_EMPTY_TEXT


def test_messages_and_busy_spinner_are_bound() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.error_text.visible is False
    assert view.success_text.visible is False
    assert view.progress.visible is False

    state.error_message = "Indikator belum terhubung."
    state.success_message = "Tiket OPEN berhasil dibuat."
    state.is_busy = True
    view.refresh()

    assert view.error_text.visible is True
    assert view.error_text.value == "Indikator belum terhubung."
    assert view.success_text.visible is True
    assert view.success_text.value == "Tiket OPEN berhasil dibuat."
    assert view.progress.visible is True
    assert view.save_button.disabled is True
    assert view.queue_button.disabled is True


# -----------------------------------------------------------------------------
# Event delegation (the view never calls the business logic directly)
# -----------------------------------------------------------------------------
def test_stage_buttons_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_panel()

    view.stage_button(STAGE_OUT).on_click(None)
    view.stage_button(STAGE_IN).on_click(None)

    assert coordinator.calls == [
        ("switch_stage", STAGE_OUT),
        ("switch_stage", STAGE_IN),
    ]


def test_field_and_dropdown_changes_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_panel()

    view.field(FIELD_DO_NUMBER).value = "DO-009"
    view.field(FIELD_DO_NUMBER).on_change(None)
    view.dropdown(FIELD_MATERIAL_ID).value = "9"
    view.dropdown(FIELD_MATERIAL_ID).on_select(None)

    assert coordinator.calls == [
        ("update_field", FIELD_DO_NUMBER, "DO-009"),
        ("update_field", FIELD_MATERIAL_ID, "9"),
    ]


def test_queue_widgets_delegate_to_the_coordinator() -> None:
    view, state, coordinator = build_view()
    view.build_panel()

    view.queue_button.on_click(None)
    state.set_open_tickets([sample_ticket(7)])
    view.refresh()

    view.ticket_dropdown.value = "7"
    view.ticket_dropdown.on_select(None)

    assert coordinator.calls == [
        ("reload_open_tickets",),
        ("select_ticket", "7"),
    ]


def test_action_buttons_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_panel()

    view.photo_button.on_click(None)
    view.save_button.on_click(None)

    assert coordinator.calls == [("pick_photo",), ("save",)]


# -----------------------------------------------------------------------------
# Task T3.3.1 - tolerance and VOID dialogs
# -----------------------------------------------------------------------------
def sample_threshold() -> WeightThreshold:
    """Two layer tolerance used by the dialog assertions."""
    return WeightThreshold(
        min_net_weight_kg=Decimal("50.00"),
        margin_error_kg=Decimal("200.00"),
        threshold_kg=Decimal("250.00"),
    )


def sample_close_request() -> CloseRequest:
    """Pending tolerance decision of the ``OPEN`` ticket ``7``."""
    return CloseRequest(
        ticket_id=7,
        ticket_no="WB-20261208-0002",
        plate_number="B1234XY",
        weight_2_kg=Decimal("18400.00"),
        preview=WeightPreview(
            gross_kg=Decimal("18500.00"),
            tare_kg=Decimal("18400.00"),
            net_kg=Decimal("100.00"),
            flow_type=FLOW_IN,
        ),
        threshold=sample_threshold(),
    )


def test_close_dialog_renders_the_pending_decision() -> None:
    view, state, _coordinator = build_view()
    state.begin_close_decision(sample_close_request())
    state.set_dialog_error("PIN Supervisor tidak dikenali.")
    state.set_pin_input("2468")

    dialog = view.build_close_dialog()

    assert isinstance(dialog, ft.AlertDialog)
    assert dialog.modal is True
    assert dialog is view.close_dialog
    assert "Validasi Toleransi Timbang 2" in str(dialog.title)
    assert view.close_dialog_detail.value == (
        "WB-20261208-0002 · B1234XY · Netto 100,00 kg"
    )
    assert "250,00 kg" in view.close_dialog_threshold.value
    assert "50,00 kg" in view.close_dialog_threshold.value
    assert "200,00 kg" in view.close_dialog_threshold.value
    assert view.close_pin_field.value == "2468"
    assert view.close_dialog_error.value == "PIN Supervisor tidak dikenali."
    assert view.close_dialog_error.visible is True


def test_close_dialog_refresh_follows_the_state() -> None:
    view, state, _coordinator = build_view()
    state.begin_close_decision(sample_close_request())
    view.build_close_dialog()

    state.clear_close_decision()
    view.refresh_close_dialog()

    assert view.close_dialog_detail.visible is False
    assert view.close_dialog_threshold.visible is False
    assert view.close_pin_field.value == ""
    assert view.close_dialog_error.visible is False

    state.is_busy = True
    view.refresh_close_dialog()

    assert view.close_pin_field.disabled is True
    assert view.zero_net_button.disabled is True
    assert view.override_button.disabled is True


def test_close_dialog_handlers_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_close_dialog()

    view.zero_net_button.on_click(None)
    view.override_button.on_click(None)
    view.close_cancel_button.on_click(None)
    view.close_pin_field.value = "2468"
    view.close_pin_field.on_change(None)
    view.close_pin_field.on_submit(None)

    assert coordinator.calls == [
        ("close_as_zero_net",),
        ("submit_override",),
        ("cancel_close_decision",),
        ("update_pin", "2468"),
        ("submit_override",),
    ]


def test_threshold_caption_mirrors_the_state() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.threshold_text.visible is False

    state.apply_threshold(sample_threshold())
    view.refresh()

    assert view.threshold_text.visible is True
    assert view.threshold_text.value.endswith(state.threshold_hint)
    assert "250,00" in view.threshold_text.value

    state.apply_threshold(None)
    view.refresh()

    assert view.threshold_text.value == ""
    assert view.threshold_text.visible is False


def test_void_button_delegates_and_tracks_the_selection() -> None:
    view, state, coordinator = build_view()
    view.build_panel()

    assert view.void_button.disabled is True

    view.void_button.on_click(None)
    state.set_open_tickets([sample_ticket(7)])
    state.select_ticket(7)
    view.refresh()

    assert view.void_button.disabled is False
    assert coordinator.calls == [("open_void_dialog",)]


def test_void_dialog_renders_and_refreshes_the_state() -> None:
    view, state, _coordinator = build_view()
    state.begin_void(
        VoidRequest(
            ticket_id=7,
            ticket_no="WB-20261208-0002",
            plate_number="B1234XY",
        )
    )
    state.set_void_reason("salah input plat nomor")
    state.set_pin_input("2468")
    state.set_dialog_error("Alasan pembatalan tiket wajib diisi.")

    dialog = view.build_void_dialog()

    assert isinstance(dialog, ft.AlertDialog)
    assert dialog is view.void_dialog
    assert "Pembatalan Tiket (VOID)" in str(dialog.title)
    assert view.void_dialog_detail.value == (
        "WB-20261208-0002 · B1234XY · OPEN"
    )
    assert view.void_reason_field.value == "salah input plat nomor"
    assert view.void_pin_field.value == "2468"
    assert view.void_dialog_error.value == "Alasan pembatalan tiket wajib diisi."
    assert view.void_dialog_error.visible is True

    state.clear_void()
    state.is_busy = True
    view.refresh_void_dialog()

    assert view.void_dialog_detail.visible is False
    assert view.void_submit_button.disabled is True
    assert view.void_submit_button.content == "Memproses..."


def test_void_dialog_handlers_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_void_dialog()

    view.void_reason_field.value = "salah input plat nomor"
    view.void_reason_field.on_change(None)
    view.void_pin_field.value = "2468"
    view.void_pin_field.on_change(None)
    view.void_submit_button.on_click(None)
    view.void_cancel_button.on_click(None)

    assert coordinator.calls == [
        ("update_void_reason", "salah input plat nomor"),
        ("update_pin", "2468"),
        ("submit_void",),
        ("cancel_void",),
    ]


def test_view_module_does_not_depend_on_the_database_layer() -> None:
    imported = {
        name
        for name, value in vars(weighing_view).items()
        if isinstance(value, types.ModuleType)
    }

    assert "sqlalchemy" not in imported
    assert "FilePicker" not in vars(weighing_view)


# -----------------------------------------------------------------------------
# On screen CCTV preview (Task 5.4.2 + Task J.2 role based cameras)
# -----------------------------------------------------------------------------
PLATE_ROLE = CAMERA_ROLE_PLATE
LOAD_ROLE = CAMERA_ROLE_LOAD
DO_ROLE = CAMERA_ROLE_DO
PREVIEW_MOMENT = datetime(2026, 12, 11, 9, 15, 30)


def test_camera_card_is_hidden_without_a_cctv_plugin() -> None:
    view, _state, _coordinator = build_view()

    view.build_panel()

    assert view.camera_card is not None
    assert view.camera_card.visible is False
    for role in weighing_view.CAMERA_ROLE_ORDER:
        assert view.camera_tiles[role].visible is False
        assert view.camera_images[role].visible is False
        assert view.camera_placeholders[role].visible is True
        assert (
            view.camera_placeholders[role].value
            == weighing_view.CAMERA_ROLE_UNAVAILABLE_TEXT
        )
        assert (
            view.camera_summary_texts[role].value
            == weighing_view.CAMERA_ROLE_UNAVAILABLE_TEXT
        )


def test_camera_card_paints_every_visible_role_frame() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([PLATE_ROLE, LOAD_ROLE])
    plate_frame = b"\xff\xd8\xff\xe0plate-frame"
    load_frame = b"\x89PNG\r\n\x1a\nload-frame"

    state.apply_camera_frame(PLATE_ROLE, plate_frame, PREVIEW_MOMENT)
    state.apply_camera_frame(LOAD_ROLE, load_frame, PREVIEW_MOMENT)
    view.refresh()

    assert view.camera_card is not None
    assert view.camera_card.visible is True
    assert view.camera_tiles[PLATE_ROLE].visible is True
    assert view.camera_tiles[LOAD_ROLE].visible is True
    assert view.camera_tiles[DO_ROLE].visible is False
    assert view.camera_images[PLATE_ROLE].src.endswith(
        base64.b64encode(plate_frame).decode("ascii")
    )
    assert view.camera_images[PLATE_ROLE].src.startswith("data:image/jpeg;base64,")
    assert view.camera_images[LOAD_ROLE].src.startswith("data:image/png;base64,")
    assert view.camera_images[PLATE_ROLE].visible is True
    assert view.camera_placeholders[PLATE_ROLE].visible is False
    assert view.camera_summary_texts[PLATE_ROLE].value == (
        state.camera_summary_for(PLATE_ROLE)
    )
    assert view.camera_summary_texts[PLATE_ROLE].visible is True
    assert view.camera_summary_texts[DO_ROLE].value == (
        weighing_view.CAMERA_ROLE_UNAVAILABLE_TEXT
    )


def test_camera_tile_placeholder_waits_for_the_first_frame() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([DO_ROLE])

    view.refresh()

    assert view.camera_tiles[DO_ROLE].visible is True
    assert view.camera_images[DO_ROLE].visible is False
    assert view.camera_placeholders[DO_ROLE].visible is True
    assert (
        view.camera_placeholders[DO_ROLE].value
        == weighing_view.CAMERA_ROLE_EMPTY_TEXT
    )
    assert view.camera_summary_texts[DO_ROLE].value == (
        weighing_view.CAMERA_ROLE_EMPTY_TEXT
    )


def test_camera_source_is_encoded_once_per_frame() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([PLATE_ROLE, LOAD_ROLE])
    state.apply_camera_frame(PLATE_ROLE, b"\xff\xd8\xff\xe0plate", PREVIEW_MOMENT)
    state.apply_camera_frame(LOAD_ROLE, b"\xff\xd8\xff\xe0load", PREVIEW_MOMENT)

    view.refresh()
    plate_source = view.camera_images[PLATE_ROLE].src
    load_source = view.camera_images[LOAD_ROLE].src
    view.refresh()

    assert view.camera_images[PLATE_ROLE].src is plate_source
    assert view.camera_images[LOAD_ROLE].src is load_source
    assert plate_source != load_source


def test_camera_tiles_use_gapless_playback() -> None:
    view, _state, _coordinator = build_view()

    view.build_panel()

    for role in weighing_view.CAMERA_ROLE_ORDER:
        assert view.camera_images[role].gapless_playback is True


def test_camera_tile_swaps_the_source_when_a_new_frame_arrives() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([PLATE_ROLE])
    first_frame = b"\xff\xd8\xff\xe0first-frame"
    second_frame = b"\xff\xd8\xff\xe0second-frame"
    state.apply_camera_frame(PLATE_ROLE, first_frame, PREVIEW_MOMENT)

    view.refresh()
    first_source = view.camera_images[PLATE_ROLE].src
    state.apply_camera_frame(PLATE_ROLE, second_frame, PREVIEW_MOMENT)
    view.refresh()
    second_source = view.camera_images[PLATE_ROLE].src

    assert first_source.endswith(base64.b64encode(first_frame).decode("ascii"))
    assert second_source.endswith(base64.b64encode(second_frame).decode("ascii"))
    assert second_source != first_source


def test_camera_tile_keeps_the_source_for_an_identical_frame() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([PLATE_ROLE])
    frame = b"\xff\xd8\xff\xe0same-frame"
    state.apply_camera_frame(PLATE_ROLE, frame, PREVIEW_MOMENT)

    view.refresh()
    first_source = view.camera_images[PLATE_ROLE].src
    view.refresh()

    assert view.camera_images[PLATE_ROLE].src is first_source


def test_camera_source_detects_png_and_bmp_frames() -> None:
    view, _state, _coordinator = build_view()

    assert view._guess_image_mime(b"\x89PNG\r\n") == "image/png"
    assert view._guess_image_mime(b"BM1234") == "image/bmp"
    assert view._guess_image_mime(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"
    assert view._guess_image_mime(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert view._camera_source(PLATE_ROLE, b"") == ""


def test_camera_card_shows_the_soft_error_and_keeps_the_frame() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()
    state.set_camera_available(True)
    state.set_camera_roles([PLATE_ROLE, LOAD_ROLE])
    payload = b"\xff\xd8\xff\xe0preview-frame"
    state.apply_camera_frame(PLATE_ROLE, payload, PREVIEW_MOMENT)

    state.set_camera_error(PLATE_ROLE, "Pratinjau kamera gagal diambil.")
    view.refresh()

    summary = view.camera_summary_texts[PLATE_ROLE]
    assert summary.visible is True
    assert summary.value == "Pratinjau kamera gagal diambil."
    assert summary.color == theme.WARNING_COLOR
    assert view.camera_images[PLATE_ROLE].visible is True
    assert (
        view.camera_summary_texts[LOAD_ROLE].value
        == weighing_view.CAMERA_ROLE_EMPTY_TEXT
    )
    assert view.camera_summary_texts[LOAD_ROLE].color == theme.MUTED_TEXT_COLOR


def test_camera_widgets_follow_the_busy_and_available_state() -> None:
    view, state, _coordinator = build_view()
    view.build_panel()

    assert view.camera_button.disabled is True
    assert view.camera_auto_switch.disabled is True

    state.set_camera_available(True)
    view.refresh()

    assert view.camera_button.disabled is True
    assert view.camera_auto_switch.disabled is False

    state.set_camera_roles([PLATE_ROLE])
    view.refresh()

    assert view.camera_button.disabled is False

    state.camera_busy = True
    view.refresh()

    assert view.camera_button.disabled is True

    state.camera_busy = False
    state.set_camera_auto(True)
    view.refresh()

    assert view.camera_auto_switch.value is True


def test_camera_widgets_delegate_to_the_coordinator() -> None:
    view, _state, coordinator = build_view()
    view.build_panel()
    view.camera_auto_switch.value = True

    view.camera_button.on_click(None)
    view.camera_auto_switch.on_change(None)

    assert coordinator.calls == [
        ("refresh_camera_preview",),
        ("set_camera_auto", True),
    ]



