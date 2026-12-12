"""Unit tests for ``modules.history.history_state`` (Task T5.1.1).

The Laporan state must stay a plain ``@dataclass`` (no ``flet``, no
``sqlalchemy``) so every display helper, the selection rule, and the busy guard
can be asserted headlessly (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from modules.history.history_state import (
    EMPTY_VALUE_DISPLAY,
    FILTER_STATUS_ALL,
    GROUP_LABELS,
    GROUP_MATERIAL,
    GROUP_PARTNER,
    GROUP_PERIOD,
    MARKER_MANUAL,
    MARKER_OVERRIDE,
    MARKER_ZERO_NET,
    NO_DO_NUMBER_TEXT,
    PHOTO_KIND_DO,
    PHOTO_KIND_LABELS,
    PHOTO_KIND_LOAD_IN,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    PHOTO_KIND_PLATE_OUT,
    PHOTO_KINDS,
    STATUS_CLOSED,
    STATUS_OPEN,
    TAB_HISTORY,
    TAB_RECAP,
    ChoiceOption,
    HistoryState,
    PhotoPreview,
    RecapRow,
    RecapSummary,
    ReceiptData,
    TicketFilter,
    TicketRow,
    format_date,
    format_moment,
    format_variance,
    format_weight,
)

TICKET_NO = "WB-20261208-0001"
PLATE = "B1234XY"


def sample_row(**overrides: object) -> TicketRow:
    """One closed inbound ticket with DO data and every photo path filled."""
    values: dict[str, object] = {
        "ticket_id": 7,
        "ticket_no": TICKET_NO,
        "plate_number": PLATE,
        "driver_name": "Budi",
        "partner_name": "PT Sumber Makmur",
        "material_name": "Pasir Beton",
        "do_number": "DO-2026-001",
        "status": STATUS_CLOSED,
        "flow_type": "IN",
        "time_in": datetime(2026, 12, 8, 8, 30, tzinfo=UTC),
        "time_out": datetime(2026, 12, 8, 9, 15, tzinfo=UTC),
        "weight_1_kg": Decimal("20500.00"),
        "weight_2_kg": Decimal("8250.00"),
        "gross_kg": Decimal("20500.00"),
        "tare_kg": Decimal("8250.00"),
        "net_kg": Decimal("12250.00"),
        "supplier_weight_kg": Decimal("12300.00"),
        "weight_variance_kg": Decimal("-50.00"),
        "photo_paths": {
            PHOTO_KIND_DO: "2026/12/WB-20261208-0001_do.jpg",
            PHOTO_KIND_PLATE_IN: "2026/12/WB-20261208-0001_PLATE_in.jpg",
            PHOTO_KIND_PLATE_OUT: "2026/12/WB-20261208-0001_PLATE_out.jpg",
            PHOTO_KIND_LOAD_IN: "2026/12/WB-20261208-0001_LOAD_in.jpg",
            PHOTO_KIND_LOAD_OUT: "2026/12/WB-20261208-0001_LOAD_out.jpg",
        },
    }
    values.update(overrides)
    return TicketRow(**values)  # type: ignore[arg-type]


def sample_preview(**overrides: object) -> PhotoPreview:
    """Remote surat jalan preview used by the modal assertions."""
    values: dict[str, object] = {
        "ticket_no": TICKET_NO,
        "kind": PHOTO_KIND_DO,
        "label": "Foto Surat Jalan",
        "relative_path": "2026/12/WB-20261208-0001_sj.jpg",
        "source": "http://cctv.local/images/WB-20261208-0001_sj.jpg",
        "is_remote": True,
        "exists": True,
    }
    values.update(overrides)
    return PhotoPreview(**values)  # type: ignore[arg-type]


def sample_recap() -> RecapSummary:
    """Two material groups plus their totals."""
    rows = (
        RecapRow(
            key="batu",
            label="Batu Split",
            ticket_count=1,
            net_weight_kg=Decimal("7550.00"),
            supplier_weight_kg=Decimal("7550.00"),
            variance_kg=Decimal("0.00"),
        ),
        RecapRow(
            key="pasir",
            label="Pasir Beton",
            ticket_count=2,
            net_weight_kg=Decimal("24500.00"),
            supplier_weight_kg=Decimal("24600.00"),
            variance_kg=Decimal("-100.00"),
            zero_net_count=1,
        ),
    )
    return RecapSummary(
        group_by=GROUP_MATERIAL,
        rows=rows,
        ticket_count=3,
        net_weight_kg=Decimal("32050.00"),
        supplier_weight_kg=Decimal("32150.00"),
        variance_kg=Decimal("-100.00"),
        zero_net_count=1,
        period_label="Semua tiket",
        generated_at=datetime(2026, 12, 8, 10, 0),
    )


def sample_receipt(**overrides: object) -> ReceiptData:
    """Receipt payload of :func:`sample_row`."""
    values: dict[str, object] = {
        "ticket_no": TICKET_NO,
        "plate_number": PLATE,
        "driver_name": "Budi",
        "partner_name": "PT Sumber Makmur",
        "material_name": "Pasir Beton",
        "do_number": "DO-2026-001",
        "status_display": "Selesai",
        "flow_display": "Bongkar (IN)",
        "time_in": "08/12/2026 08:30",
        "time_out": "08/12/2026 09:15",
        "weight_1": "20.500,00 kg",
        "weight_2": "8.250,00 kg",
        "gross": "20.500,00 kg",
        "tare": "8.250,00 kg",
        "net": "12.250,00 kg",
        "supplier_weight": "12.300,00 kg",
        "variance": "-50,00 kg",
        "markers": (MARKER_MANUAL,),
        "printed_at": "08/12/2026 10:00",
    }
    values.update(overrides)
    return ReceiptData(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------
def test_format_weight_uses_indonesian_separators() -> None:
    assert format_weight(Decimal("18500.5")) == "18.500,50 kg"
    assert format_weight(Decimal("0.00")) == "0,00 kg"


def test_format_weight_renders_the_placeholder_for_missing_values() -> None:
    assert format_weight(None) == EMPTY_VALUE_DISPLAY


def test_format_variance_shows_an_explicit_sign() -> None:
    assert format_variance(Decimal("50.00")) == "+50,00 kg"
    assert format_variance(Decimal("-50.00")) == "-50,00 kg"
    assert format_variance(Decimal("0.00")) == "0,00 kg"
    assert format_variance(None) == EMPTY_VALUE_DISPLAY


def test_format_moment_converts_aware_timestamps_to_local_time() -> None:
    moment = datetime(2026, 12, 8, 9, 15, tzinfo=UTC)
    expected = moment.astimezone().strftime("%d/%m/%Y %H:%M")

    assert format_moment(moment) == expected
    assert format_moment(datetime(2026, 12, 8, 9, 15)) == "08/12/2026 09:15"
    assert format_moment(None) == EMPTY_VALUE_DISPLAY


def test_format_date_renders_dd_mm_yyyy() -> None:
    assert format_date(date(2026, 12, 8)) == "08/12/2026"
    assert format_date(None) == EMPTY_VALUE_DISPLAY


# ---------------------------------------------------------------------------
# TicketFilter
# ---------------------------------------------------------------------------
def test_empty_filter_matches_every_ticket() -> None:
    filters = TicketFilter()

    assert filters.is_empty is True
    assert filters.has_period is False


@pytest.mark.parametrize(
    "filters",
    [
        TicketFilter(date_from=date(2026, 12, 1)),
        TicketFilter(date_to=date(2026, 12, 8)),
        TicketFilter(plate_number="B1234"),
        TicketFilter(status=STATUS_CLOSED),
        TicketFilter(partner_id=1),
        TicketFilter(material_id=2),
    ],
)
def test_any_restriction_makes_the_filter_non_empty(
    filters: TicketFilter,
) -> None:
    assert filters.is_empty is False


def test_only_a_period_marks_the_filter_as_dated() -> None:
    assert TicketFilter(plate_number="B1234").has_period is False
    assert TicketFilter(date_to=date(2026, 12, 8)).has_period is True


# ---------------------------------------------------------------------------
# TicketRow
# ---------------------------------------------------------------------------
def test_ticket_row_renders_every_display_column() -> None:
    row = sample_row()

    assert row.moment_display == row.time_out_display
    assert row.gross_display == "20.500,00 kg"
    assert row.tare_display == "8.250,00 kg"
    assert row.net_display == "12.250,00 kg"
    assert row.variance_display == "-50,00 kg"
    assert row.supplier_weight_display == "12.300,00 kg"
    assert row.do_number_display == "DO-2026-001"
    assert row.status_display == "Selesai"
    assert row.flow_display == "Bongkar (IN)"


def test_ticket_row_falls_back_to_the_inbound_time() -> None:
    row = sample_row(time_out=None, status=STATUS_OPEN, flow_type="")

    assert row.moment is row.time_in
    assert row.moment_display == row.time_in_display
    assert row.time_out_display == EMPTY_VALUE_DISPLAY
    assert row.flow_display == "Belum ditentukan"


def test_unknown_status_gets_a_neutral_label() -> None:
    assert sample_row(status="UNKNOWN").status_display == "Tidak diketahui"


def test_empty_optional_fields_render_placeholders() -> None:
    row = sample_row(
        driver_name="",
        partner_name="",
        material_name="",
        do_number="",
        net_kg=None,
        weight_variance_kg=None,
    )

    assert row.partner_display == EMPTY_VALUE_DISPLAY
    assert row.material_display == EMPTY_VALUE_DISPLAY
    assert row.do_number_display == NO_DO_NUMBER_TEXT
    assert row.net_display == EMPTY_VALUE_DISPLAY
    assert row.variance_display == EMPTY_VALUE_DISPLAY


def test_markers_follow_the_antifraud_flags() -> None:
    row = sample_row(
        is_manual_weight=True,
        is_zero_net=True,
        is_overridden=True,
    )

    assert row.markers == (MARKER_MANUAL, MARKER_ZERO_NET, MARKER_OVERRIDE)
    assert row.markers_display == "Manual, Zero-Net, Override"


def test_no_marker_renders_the_placeholder() -> None:
    row = sample_row()

    assert row.markers == ()
    assert row.markers_display == EMPTY_VALUE_DISPLAY


def test_photo_availability_and_path_lookup() -> None:
    row = sample_row()

    assert row.has_do_photo is True
    assert row.has_photo(PHOTO_KIND_PLATE_IN) is True
    assert row.has_photo(PHOTO_KIND_LOAD_OUT) is True
    assert row.photo_path(PHOTO_KIND_DO) == row.photo_paths[PHOTO_KIND_DO]
    assert row.photo_path(PHOTO_KIND_LOAD_OUT) == (
        row.photo_paths[PHOTO_KIND_LOAD_OUT]
    )
    assert row.photo_path("UNKNOWN") == ""


def test_photo_kinds_cover_every_role_and_stage() -> None:
    assert PHOTO_KINDS == (
        PHOTO_KIND_DO,
        PHOTO_KIND_PLATE_IN,
        PHOTO_KIND_PLATE_OUT,
        PHOTO_KIND_LOAD_IN,
        PHOTO_KIND_LOAD_OUT,
    )
    assert set(PHOTO_KINDS) == set(PHOTO_KIND_LABELS)


def test_missing_photo_paths_are_reported_as_unavailable() -> None:
    row = sample_row(photo_paths={})

    assert row.has_do_photo is False
    for kind in PHOTO_KINDS:
        assert row.has_photo(kind) is False
        assert row.photo_path(kind) == ""


# ---------------------------------------------------------------------------
# PhotoPreview
# ---------------------------------------------------------------------------
def test_remote_preview_is_never_missing() -> None:
    preview = sample_preview()

    assert preview.is_missing is False
    assert preview.dialog_title == f"Foto Surat Jalan - {TICKET_NO}"
    assert preview.caption == f"URL kamera: {preview.relative_path}"


def test_local_preview_reports_a_missing_file() -> None:
    preview = sample_preview(
        source="D:/timbang/images/2026/12/x.jpg",
        is_remote=False,
        exists=False,
    )

    assert preview.is_missing is True
    assert preview.caption.startswith("Folder gambar: ")


# ---------------------------------------------------------------------------
# RecapRow / RecapSummary
# ---------------------------------------------------------------------------
def test_recap_row_renders_its_aggregates() -> None:
    row = sample_recap().rows[1]

    assert row.ticket_count_display == "2"
    assert row.net_display == "24.500,00 kg"
    assert row.supplier_weight_display == "24.600,00 kg"
    assert row.variance_display == "-100,00 kg"


def test_recap_summary_exposes_the_totals_and_tonnage() -> None:
    summary = sample_recap()

    assert summary.is_empty is False
    assert summary.group_label == GROUP_LABELS[GROUP_MATERIAL]
    assert summary.net_display == "32.050,00 kg"
    assert summary.net_ton_display == "32,05 ton"
    assert summary.variance_display == "-100,00 kg"
    assert summary.generated_display == "08/12/2026 10:00"
    assert summary.total_row.label == "TOTAL"
    assert summary.total_row.ticket_count == 3
    assert summary.total_row.zero_net_count == 1


def test_empty_recap_is_reported_as_empty() -> None:
    summary = RecapSummary()

    assert summary.is_empty is True
    assert summary.group_label == GROUP_LABELS[GROUP_PERIOD]


# ---------------------------------------------------------------------------
# ReceiptData
# ---------------------------------------------------------------------------
def test_receipt_renders_markers_and_document_name() -> None:
    receipt = sample_receipt()

    assert receipt.markers_display == MARKER_MANUAL
    assert receipt.do_number_display == "DO-2026-001"
    assert receipt.title == "STRUK TIKET TIMBANG"
    assert receipt.document_name == f"struk_{TICKET_NO}"


def test_receipt_sanitises_the_file_stem_and_placeholders() -> None:
    receipt = sample_receipt(ticket_no="WB/2026 12*001", do_number="", markers=())

    assert receipt.document_name == "struk_WB202612001"
    assert receipt.do_number_display == NO_DO_NUMBER_TEXT
    assert receipt.markers_display == EMPTY_VALUE_DISPLAY


# ---------------------------------------------------------------------------
# HistoryState
# ---------------------------------------------------------------------------
@pytest.fixture
def state() -> HistoryState:
    """State preloaded with two partner / material options."""
    history_state = HistoryState()
    history_state.set_reference_options(
        [ChoiceOption(value=1, label="CUST-001 - PT Sumber Makmur")],
        [ChoiceOption(value=2, label="MTL-001 - Pasir Beton")],
    )
    return history_state


def test_set_reference_options_stores_independent_copies(state: HistoryState) -> None:
    partners = [ChoiceOption(value=9, label="SUP-009 - PT Lain")]

    state.set_reference_options(partners, [])
    partners.append(ChoiceOption(value=10, label="SUP-010 - PT Lain 2"))

    assert len(state.partner_options) == 1
    assert state.material_options == []


def test_set_tickets_drops_a_stale_selection(state: HistoryState) -> None:
    state.set_tickets([sample_row()])
    state.select_ticket(7)

    state.set_tickets([sample_row(ticket_id=8, ticket_no="WB-20261208-0002")])

    assert state.selected_ticket_id is None
    assert state.selected_ticket is None


def test_set_tickets_keeps_a_selection_that_still_exists(state: HistoryState) -> None:
    state.set_tickets([sample_row()], truncated=True)

    assert state.select_ticket(7) is True
    state.set_tickets([sample_row()], truncated=True)

    assert state.selected_ticket_id == 7
    assert state.selected_ticket is not None
    assert state.truncated is True


def test_select_ticket_rejects_an_unknown_row(state: HistoryState) -> None:
    state.set_tickets([sample_row()])

    assert state.select_ticket(99) is False
    assert state.selected_ticket_id is None
    assert state.select_ticket(None) is True


def test_ticket_summary_reports_busy_empty_and_truncated_states(
    state: HistoryState,
) -> None:
    assert state.ticket_summary == "Belum ada tiket yang sesuai filter."

    state.set_tickets([sample_row()])
    assert state.ticket_summary == "1 tiket ditampilkan"

    state.set_tickets([sample_row()], truncated=True)
    assert "dibatasi" in state.ticket_summary

    state.is_busy = True
    assert state.ticket_summary == "Memuat data tiket ..."
    assert state.ticket_count == 1


def test_status_label_falls_back_to_all_statuses(state: HistoryState) -> None:
    assert state.status_label == "Semua status"

    state.status_filter = STATUS_CLOSED

    assert state.status_label == "Selesai"


def test_choice_labels_resolve_the_selected_option(state: HistoryState) -> None:
    assert state.partner_label == ""
    assert state.material_label == ""

    state.partner_key = "1"
    state.material_key = "2"

    assert state.partner_label == "CUST-001 - PT Sumber Makmur"
    assert state.material_label == "MTL-001 - Pasir Beton"


@pytest.mark.parametrize("raw_key", ["", "abc", "99"])
def test_choice_labels_ignore_unknown_keys(
    state: HistoryState,
    raw_key: str,
) -> None:
    state.partner_key = raw_key

    assert state.partner_label == ""


def test_filter_summary_without_restrictions(state: HistoryState) -> None:
    assert state.filter_summary == "Semua tiket"


def test_filter_summary_lists_every_active_restriction(state: HistoryState) -> None:
    state.date_from_text = "01/12/2026"
    state.date_to_text = "08/12/2026"
    state.plate_text = "b1234xy"
    state.status_filter = STATUS_CLOSED
    state.partner_key = "1"
    state.material_key = "2"

    summary = state.filter_summary

    assert "Periode 01/12/2026 s/d 08/12/2026" in summary
    assert "Plat B1234XY" in summary
    assert "Selesai" in summary
    assert "Relasi CUST-001 - PT Sumber Makmur" in summary
    assert "Material MTL-001 - Pasir Beton" in summary


def test_filter_summary_uses_open_ended_period_words(state: HistoryState) -> None:
    state.date_to_text = "08/12/2026"

    assert state.filter_summary == "Periode awal s/d 08/12/2026"


def test_reset_filters_clears_every_field(state: HistoryState) -> None:
    state.date_from_text = "01/12/2026"
    state.date_to_text = "08/12/2026"
    state.plate_text = "B1234XY"
    state.status_filter = STATUS_CLOSED
    state.partner_key = "1"
    state.material_key = "2"

    state.reset_filters()

    assert state.filter_summary == "Semua tiket"
    assert state.partner_options  # options survive a reset


def test_recap_summary_reacts_to_busy_empty_and_filled_states(
    state: HistoryState,
) -> None:
    assert state.recap_summary == "Rekapitulasi belum dimuat."

    state.set_recap(RecapSummary())
    assert state.recap_summary == "Belum ada tiket selesai pada filter ini."

    state.set_recap(sample_recap())
    summary = state.recap_summary
    assert "Material: 3 tiket" in summary
    assert "32.050,00 kg" in summary
    assert "32,05 ton" in summary

    state.is_busy = True
    assert state.recap_summary == "Menghitung rekapitulasi ..."


def test_can_export_requires_a_filled_recap(state: HistoryState) -> None:
    assert state.can_export is False

    state.set_recap(RecapSummary())
    assert state.can_export is False

    state.set_recap(sample_recap())
    assert state.can_export is True

    state.is_busy = True
    assert state.can_export is False


def test_switch_tab_activates_a_known_tab(state: HistoryState) -> None:
    assert state.active_tab == TAB_HISTORY
    assert state.switch_tab(TAB_RECAP) == TAB_RECAP
    assert state.active_tab == TAB_RECAP


def test_switch_tab_rejects_an_unknown_tab(state: HistoryState) -> None:
    with pytest.raises(ValueError, match="Tab laporan tidak dikenal"):
        state.switch_tab("rekap")

    assert state.active_tab == TAB_HISTORY


def test_photo_preview_lifecycle(state: HistoryState) -> None:
    assert state.has_photo_preview is False

    state.open_photo_preview(sample_preview())
    assert state.has_photo_preview is True
    assert state.photo_preview is not None
    assert state.photo_preview.kind == PHOTO_KIND_DO

    state.close_photo_preview()
    assert state.has_photo_preview is False
    assert state.photo_preview is None


def test_error_banner_clears_the_success_banner(state: HistoryState) -> None:
    state.show_success("Berhasil.", export_path="D:/laporan.xlsx")

    state.show_error("Gagal memuat data.")

    assert state.error_message == "Gagal memuat data."
    assert state.success_message == ""
    assert state.last_export_path == "D:/laporan.xlsx"


def test_success_banner_clears_the_error_and_keeps_the_export_path(
    state: HistoryState,
) -> None:
    state.show_error("Gagal.")
    state.show_success("Laporan tersimpan.")

    assert state.success_message == "Laporan tersimpan."
    assert state.error_message == ""
    assert state.last_export_path == ""


def test_busy_helpers_clear_the_banners(state: HistoryState) -> None:
    state.show_success("Tersimpan.")

    state.begin_busy()

    assert state.is_busy is True
    assert state.error_message == ""
    assert state.success_message == ""

    state.finish_busy()
    assert state.is_busy is False
