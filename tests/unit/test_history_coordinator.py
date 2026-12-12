"""Unit tests for ``HistoryCoordinator`` (Task T5.1.1).

The stub Logic layer records every call, so the tests assert the whole
``event -> Logic -> state -> repaint`` cycle without a database, a Flet window, or
a real PDF/XLSX writer (``.cline/rules/02-architecture-mvvc.md``,
``06-testing-pytest.md``).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import flet as ft
import pytest

from core import permissions
from core.app_coordinator import LOCKED_MENU_TITLE, AppCoordinator
from core.exceptions import DatabaseError
from modules.history.history_coordinator import (
    EXPORT_FAILED_MESSAGE,
    GROUP_FAILED_MESSAGE,
    LOAD_FAILED_MESSAGE,
    PHOTO_FAILED_MESSAGE,
    REPRINT_FAILED_MESSAGE,
    HistoryCoordinator,
)
from modules.history.history_state import (
    EXPORT_PDF,
    EXPORT_XLSX,
    GROUP_MATERIAL,
    GROUP_PARTNER,
    PHOTO_KIND_DO,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    STATUS_CLOSED,
    TAB_HISTORY,
    TAB_RECAP,
    HistoryState,
    PhotoPreview,
    RecapRow,
    RecapSummary,
    TicketRow,
)
from tests.fakes import FakePage

RECEIPT_PATH = Path("out/receipts/struk_WB-20261207-0001.pdf")
EXPORT_PATH = Path("out/exports/rekap_penimbangan.xlsx")


def sample_ticket_row(ticket_id: int = 11) -> TicketRow:
    """Closed ticket ``WB-20261207-0001`` used by the history assertions."""
    return TicketRow(
        ticket_id=ticket_id,
        ticket_no="WB-20261207-0001",
        plate_number="B1234XY",
        driver_name="Slamet",
        partner_name="PT Sumber Makmur",
        material_name="Pasir Beton",
        do_number="DO-77",
        status=STATUS_CLOSED,
        flow_type="IN",
        time_in=datetime(2026, 12, 7, 8, 15),
        time_out=datetime(2026, 12, 7, 9, 5),
        weight_1_kg=Decimal("18500.00"),
        weight_2_kg=Decimal("8300.00"),
        gross_kg=Decimal("18500.00"),
        tare_kg=Decimal("8300.00"),
        net_kg=Decimal("10200.00"),
        supplier_weight_kg=Decimal("10000.00"),
        weight_variance_kg=Decimal("200.00"),
        photo_paths={
            PHOTO_KIND_DO: "2026/12/WB-20261207-0001_DO_in.jpg",
            PHOTO_KIND_PLATE_IN: "2026/12/WB-20261207-0001_PLATE_in.jpg",
        },
    )


def sample_recap() -> RecapSummary:
    """Recap with one material group and a matching total."""
    row = RecapRow(
        key="1",
        label="Pasir Beton",
        ticket_count=1,
        net_weight_kg=Decimal("10200.00"),
        supplier_weight_kg=Decimal("10000.00"),
        variance_kg=Decimal("200.00"),
    )
    return RecapSummary(
        group_by=GROUP_MATERIAL,
        rows=(row,),
        ticket_count=1,
        net_weight_kg=Decimal("10200.00"),
        supplier_weight_kg=Decimal("10000.00"),
        variance_kg=Decimal("200.00"),
        period_label="Semua tiket",
        generated_at=datetime(2026, 12, 7, 9, 30),
    )


def sample_preview() -> PhotoPreview:
    """Resolved surat jalan photo of the sample ticket."""
    return PhotoPreview(
        ticket_no="WB-20261207-0001",
        kind="DO",
        label="Foto Surat Jalan",
        relative_path="2026/12/WB-20261207-0001_sj.jpg",
        source="http://cctv.local/snapshots/WB-20261207-0001_sj.jpg",
        is_remote=True,
        exists=True,
    )


class StubHistoryLogic:
    """Duck typed replacement for the ``modules.history`` Logic layer."""

    def __init__(self, state: HistoryState) -> None:
        self.state = state
        self.users: list[tuple[int | None, str]] = []
        self.refresh_calls = 0
        self.select_calls: list[int | None] = []
        self.group_calls: list[str] = []
        self.reprint_calls = 0
        self.preview_calls: list[str] = []
        self.export_calls: list[str] = []
        self.refresh_result = True
        self.refresh_error: Exception | None = None
        self.select_result = True
        self.select_error: Exception | None = None
        self.group_error: Exception | None = None
        self.reprint_result: Path | None = RECEIPT_PATH
        self.reprint_error: Exception | None = None
        self.preview_result: PhotoPreview | None = sample_preview()
        self.preview_error: Exception | None = None
        self.export_result: Path | None = EXPORT_PATH
        self.export_error: Exception | None = None

    def attach_user(self, user_id: int | None, role: str = "") -> None:
        self.users.append((user_id, role))

    def refresh(self) -> bool:
        self.refresh_calls += 1
        if self.refresh_error is not None:
            raise self.refresh_error
        if self.refresh_result:
            self.state.set_tickets([sample_ticket_row()])
            self.state.set_recap(sample_recap())
        return self.refresh_result

    def select_ticket(self, ticket_id: int | None) -> bool:
        self.select_calls.append(ticket_id)
        if self.select_error is not None:
            raise self.select_error
        if not self.select_result:
            return False
        return self.state.select_ticket(ticket_id)

    def change_group(self, group_by: str) -> str:
        self.group_calls.append(group_by)
        if self.group_error is not None:
            raise self.group_error
        self.state.group_by = group_by
        self.state.set_recap(sample_recap())
        return group_by

    def reprint_receipt(self, ticket_id: int | None = None) -> Path | None:
        self.reprint_calls += 1
        if self.reprint_error is not None:
            raise self.reprint_error
        if self.reprint_result is not None:
            message = f"Struk tiket berhasil dibuat: {self.reprint_result}"
            self.state.show_success(message)
        return self.reprint_result

    def preview_photo(
        self,
        ticket_id: int | None = None,
        kind: str = "DO",
    ) -> PhotoPreview | None:
        self.preview_calls.append(kind)
        if self.preview_error is not None:
            raise self.preview_error
        if self.preview_result is not None:
            self.state.open_photo_preview(self.preview_result)
        return self.preview_result

    def export_recap(self, export_format: str = EXPORT_XLSX) -> Path | None:
        self.export_calls.append(export_format)
        if self.export_error is not None:
            raise self.export_error
        if self.export_result is not None:
            self.state.show_success(
                "Rekap diekspor.",
                export_path=str(self.export_result),
            )
        return self.export_result


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------
@pytest.fixture
def history_page() -> FakePage:
    """Fake Flet page executing the scheduled tasks synchronously."""
    return FakePage()


@pytest.fixture
def app_coordinator(history_page: FakePage) -> AppCoordinator:
    """Root shell mounted on :class:`FakePage`."""
    return AppCoordinator(history_page)


@pytest.fixture
def history_state() -> HistoryState:
    """Empty Laporan state."""
    return HistoryState()


@pytest.fixture
def stub_logic(history_state: HistoryState) -> StubHistoryLogic:
    """Stub Logic layer sharing the fixture state."""
    return StubHistoryLogic(history_state)


@pytest.fixture
def coordinator(
    app_coordinator: AppCoordinator,
    history_state: HistoryState,
    stub_logic: StubHistoryLogic,
) -> HistoryCoordinator:
    """Coordinator wired to the fake shell and the stub Logic."""
    return HistoryCoordinator(
        app_coordinator,
        state=history_state,
        logic=stub_logic,
    )


def sign_in(app: AppCoordinator, role: str = permissions.ROLE_ADMIN) -> None:
    """Authenticate the fake shell with ``role``."""
    app.show_shell(full_name="Ferry", role=role, user_id=1)


# -----------------------------------------------------------------------------
# Lifecycle wiring
# -----------------------------------------------------------------------------
def test_start_registers_the_laporan_menu_view(
    coordinator: HistoryCoordinator,
    app_coordinator: AppCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.start()

    sign_in(app_coordinator)
    app_coordinator.open_menu(permissions.MENU_LAPORAN)

    assert stub_logic.users == [(1, permissions.ROLE_ADMIN)]
    assert stub_logic.refresh_calls == 1
    assert coordinator.view.root is not None
    assert coordinator.state.ticket_count == 1
    assert coordinator.state.active_tab == "history"


def test_open_history_without_a_login_is_locked(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
) -> None:
    root = coordinator.open_history()

    assert isinstance(root, ft.Container)
    assert root.expand is True
    assert isinstance(history_page.last_dialog, ft.AlertDialog)
    assert history_page.last_dialog.title == LOCKED_MENU_TITLE
    assert stub_logic.users == []
    assert stub_logic.refresh_calls == 0


def test_open_history_keeps_working_for_an_operator(
    coordinator: HistoryCoordinator,
    app_coordinator: AppCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    sign_in(app_coordinator, permissions.ROLE_OPERATOR)

    root = coordinator.open_history()

    assert isinstance(root, ft.Control)
    assert stub_logic.users == [(1, permissions.ROLE_OPERATOR)]
    assert stub_logic.refresh_calls == 1
    assert coordinator.state.recap is not None


# -----------------------------------------------------------------------------
# Data loading
# -----------------------------------------------------------------------------
def test_load_data_publishes_the_history_and_the_recap(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())

    assert stub_logic.refresh_calls == 1
    assert coordinator.state.is_busy is False
    assert coordinator.state.tickets[0].plate_number == "B1234XY"
    assert coordinator.state.recap is not None
    assert coordinator.state.error_message == ""


def test_load_data_is_skipped_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    asyncio.run(coordinator.load_data())

    assert stub_logic.refresh_calls == 0
    assert coordinator.state.is_busy is True


def test_load_data_reports_a_failed_refresh(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.refresh_result = False

    asyncio.run(coordinator.load_data())

    assert coordinator.state.error_message == LOAD_FAILED_MESSAGE
    assert coordinator.state.is_busy is False
    assert coordinator.state.tickets == []


def test_load_data_maps_a_database_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.refresh_error = DatabaseError("Koneksi ke server terputus.")

    asyncio.run(coordinator.load_data())

    assert coordinator.state.error_message == "Koneksi ke server terputus."
    assert coordinator.state.is_busy is False


def test_load_data_maps_an_unexpected_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.refresh_error = RuntimeError("boom")

    asyncio.run(coordinator.load_data())

    assert coordinator.state.error_message == LOAD_FAILED_MESSAGE


# -----------------------------------------------------------------------------
# Filters
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "value", "attribute"),
    [
        ("date_from", "01/12/2026", "date_from_text"),
        ("date_to", "07/12/2026", "date_to_text"),
        ("plate", "b1234xy", "plate_text"),
        ("status", "CLOSED", "status_filter"),
        ("partner", "1", "partner_key"),
        ("material", "2", "material_key"),
    ],
)
def test_update_filter_stores_the_form_value(
    coordinator: HistoryCoordinator,
    field: str,
    value: str,
    attribute: str,
) -> None:
    coordinator.update_filter(field, value)

    assert getattr(coordinator.state, attribute) == value
    assert coordinator.state.is_busy is False


def test_update_filter_ignores_an_unknown_field(
    coordinator: HistoryCoordinator,
) -> None:
    coordinator.update_filter("unknown", "x")

    assert coordinator.state.filter_summary == "Semua tiket"


def test_apply_filters_reloads_with_the_active_filter(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.update_filter("date_from", "01/12/2026")
    coordinator.update_filter("plate", "b1234xy")
    coordinator.apply_filters()

    assert stub_logic.refresh_calls == 1
    assert "01/12/2026" in coordinator.state.filter_summary
    assert "B1234XY" in coordinator.state.filter_summary


def test_reload_data_reuses_the_apply_filters_path(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.reload_data()

    assert stub_logic.refresh_calls == 1


def test_reset_filters_clears_the_form_and_reloads(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.update_filter("plate", "b1234xy")
    coordinator.update_filter("status", "CLOSED")
    updates_before = history_page.updates

    coordinator.reset_filters()

    assert coordinator.state.plate_text == ""
    assert coordinator.state.status_filter == ""
    assert stub_logic.refresh_calls == 1
    assert history_page.updates > updates_before


def test_filter_actions_are_ignored_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.apply_filters()
    coordinator.reset_filters()

    assert stub_logic.refresh_calls == 0
    assert coordinator.state.is_busy is True


# -----------------------------------------------------------------------------
# Tabs, selection, and grouping
# -----------------------------------------------------------------------------
def test_switch_tab_activates_the_recap_tab(
    coordinator: HistoryCoordinator,
) -> None:
    coordinator.switch_tab(TAB_RECAP)

    assert coordinator.state.active_tab == TAB_RECAP


def test_switch_tab_ignores_an_unknown_tab(
    coordinator: HistoryCoordinator,
) -> None:
    coordinator.switch_tab("unknown")

    assert coordinator.state.active_tab == TAB_HISTORY


def test_select_ticket_selects_then_toggles_the_row(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())

    coordinator.select_ticket(11)
    assert stub_logic.select_calls == [11]
    assert coordinator.state.selected_ticket_id == 11

    coordinator.select_ticket(11)
    assert stub_logic.select_calls == [11, None]
    assert coordinator.state.selected_ticket_id is None


def test_select_ticket_reports_an_unknown_row(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())
    stub_logic.select_result = False

    coordinator.select_ticket(11)

    assert "tidak ditemukan" in coordinator.state.error_message
    assert coordinator.state.selected_ticket_id is None


def test_select_ticket_maps_a_value_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())
    stub_logic.select_error = ValueError("Tiket sudah dibatalkan.")

    coordinator.select_ticket(11)

    assert "tidak ditemukan" in coordinator.state.error_message
    assert coordinator.state.selected_ticket_id is None


def test_change_group_recalculates_the_recap(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.change_group(GROUP_PARTNER)

    assert stub_logic.group_calls == [GROUP_PARTNER]
    assert coordinator.state.group_by == GROUP_PARTNER
    assert coordinator.state.recap is not None
    assert coordinator.state.is_busy is False


def test_change_group_maps_a_logic_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.group_error = DatabaseError("Server rekap tidak merespons.")

    coordinator.change_group(GROUP_MATERIAL)

    assert coordinator.state.error_message == "Server rekap tidak merespons."
    assert coordinator.state.is_busy is False


def test_change_group_maps_an_unexpected_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.group_error = RuntimeError("boom")

    coordinator.change_group(GROUP_MATERIAL)

    assert coordinator.state.error_message == GROUP_FAILED_MESSAGE


def test_change_group_is_ignored_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.change_group(GROUP_MATERIAL)

    assert stub_logic.group_calls == []


# -----------------------------------------------------------------------------
# Receipt PDF
# -----------------------------------------------------------------------------
def test_reprint_receipt_writes_the_selected_ticket(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())
    coordinator.select_ticket(11)

    coordinator.reprint_receipt()

    assert stub_logic.reprint_calls == 1
    assert coordinator.state.error_message == ""
    assert "struk_WB-20261207-0001.pdf" in coordinator.state.success_message
    assert coordinator.state.is_busy is False


def test_reprint_receipt_reports_a_failed_write(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.reprint_result = None

    coordinator.reprint_receipt()

    assert coordinator.state.error_message == REPRINT_FAILED_MESSAGE
    assert coordinator.state.is_busy is False


def test_reprint_receipt_maps_a_logic_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.reprint_error = ValueError(
        "Pilih tiket pada tabel riwayat terlebih dahulu."
    )

    coordinator.reprint_receipt()

    assert (
        coordinator.state.error_message
        == "Pilih tiket pada tabel riwayat terlebih dahulu."
    )


def test_reprint_receipt_maps_an_unexpected_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.reprint_error = RuntimeError("boom")

    coordinator.reprint_receipt()

    assert coordinator.state.error_message == REPRINT_FAILED_MESSAGE


def test_reprint_receipt_is_ignored_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.reprint_receipt()

    assert stub_logic.reprint_calls == 0


# -----------------------------------------------------------------------------
# Surat Jalan / CCTV photo preview
# -----------------------------------------------------------------------------
def test_preview_photo_opens_the_modal(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
) -> None:
    asyncio.run(coordinator.load_data())
    coordinator.select_ticket(11)

    coordinator.preview_photo()

    assert stub_logic.preview_calls == [PHOTO_KIND_DO]
    assert coordinator.state.has_photo_preview is True
    assert isinstance(history_page.last_dialog, ft.AlertDialog)
    assert history_page.last_dialog.title.value == sample_preview().dialog_title


def test_preview_photo_resolves_the_requested_kind(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.preview_photo(PHOTO_KIND_LOAD_OUT)

    assert stub_logic.preview_calls == [PHOTO_KIND_LOAD_OUT]
    assert coordinator.state.is_busy is False


def test_preview_photo_reports_a_missing_file(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.preview_result = None

    coordinator.preview_photo()

    assert coordinator.state.error_message == PHOTO_FAILED_MESSAGE
    assert history_page.dialogs == []
    assert coordinator.state.has_photo_preview is False


def test_preview_photo_maps_a_logic_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.preview_error = ValueError(
        "Foto Surat Jalan tidak tersedia untuk tiket ini."
    )

    coordinator.preview_photo()

    assert (
        coordinator.state.error_message
        == "Foto Surat Jalan tidak tersedia untuk tiket ini."
    )


def test_preview_photo_maps_an_unexpected_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.preview_error = RuntimeError("boom")

    coordinator.preview_photo()

    assert coordinator.state.error_message == PHOTO_FAILED_MESSAGE


def test_preview_photo_is_ignored_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.preview_photo()

    assert stub_logic.preview_calls == []


def test_close_photo_preview_pops_the_modal(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
) -> None:
    coordinator.preview_photo()
    assert len(history_page.dialogs) == 1

    coordinator.close_photo_preview()

    assert history_page.dialogs == []
    assert coordinator.state.photo_preview is None


def test_close_photo_preview_without_a_modal_is_safe(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
) -> None:
    updates_before = history_page.updates

    coordinator.close_photo_preview()

    assert history_page.dialogs == []
    assert history_page.updates > updates_before


def test_close_photo_preview_repaints_when_the_dialog_stays(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator.preview_photo()
    monkeypatch.setattr(history_page, "pop_dialog", None)

    coordinator.close_photo_preview()

    assert len(history_page.dialogs) == 1
    assert coordinator.state.photo_preview is None


# -----------------------------------------------------------------------------
# Recap export
# -----------------------------------------------------------------------------
def test_export_recap_writes_the_xlsx(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.export_recap()

    assert stub_logic.export_calls == [EXPORT_XLSX]
    assert coordinator.state.error_message == ""
    assert coordinator.state.last_export_path == str(EXPORT_PATH)


def test_export_recap_writes_the_pdf(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.export_recap(EXPORT_PDF)

    assert stub_logic.export_calls == [EXPORT_PDF]
    assert coordinator.state.is_busy is False


def test_export_recap_reports_a_failed_write(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.export_result = None

    coordinator.export_recap()

    assert coordinator.state.error_message == EXPORT_FAILED_MESSAGE
    assert coordinator.state.last_export_path == ""


def test_export_recap_maps_a_logic_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.export_error = ValueError("Format ekspor tidak dikenal.")

    coordinator.export_recap("csv")

    assert coordinator.state.error_message == "Format ekspor tidak dikenal."


def test_export_recap_maps_an_unexpected_error(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    stub_logic.export_error = RuntimeError("boom")

    coordinator.export_recap()

    assert coordinator.state.error_message == EXPORT_FAILED_MESSAGE


def test_export_recap_is_ignored_while_busy(
    coordinator: HistoryCoordinator,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.export_recap()

    assert stub_logic.export_calls == []


# -----------------------------------------------------------------------------
# Background helpers
# -----------------------------------------------------------------------------
def test_run_background_falls_back_without_a_task_runner(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(history_page, "run_task", None)

    coordinator.apply_filters()

    assert history_page.tasks == []
    assert stub_logic.refresh_calls == 1
    assert coordinator.state.is_busy is False


def test_scheduled_tasks_are_recorded_on_the_page(
    coordinator: HistoryCoordinator,
    history_page: FakePage,
    stub_logic: StubHistoryLogic,
) -> None:
    coordinator.export_recap()

    assert len(history_page.tasks) == 1
    assert stub_logic.export_calls == [EXPORT_XLSX]
