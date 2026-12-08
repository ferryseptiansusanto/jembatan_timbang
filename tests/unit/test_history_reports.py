"""Unit tests for ``modules.history.history_reports`` (Task T5.1.1).

The PDF receipt and the Excel/PDF recap generators are exercised against a
temporary directory (``tmp_path``) so the suite never touches the shared image or
export folder and never needs a running Flet window
(``06-testing-pytest.md``).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from core.exceptions import ReportError
from modules.history import history_reports
from modules.history.history_reports import (
    NO_DATA_TEXT,
    RECAP_HEADERS,
    REPORT_TITLE,
    build_receipt_lines,
    write_recap_pdf,
    write_recap_xlsx,
    write_receipt_pdf,
)
from modules.history.history_state import (
    EMPTY_VALUE_DISPLAY,
    GROUP_PARTNER,
    MARKER_MANUAL,
    MARKER_ZERO_NET,
    RecapRow,
    RecapSummary,
    ReceiptData,
)

TICKET_NO = "WB-20261208-0001"
PDF_SIGNATURE = b"%PDF"


@pytest.fixture
def receipt() -> ReceiptData:
    """Complete receipt payload with both operators and two markers."""
    return ReceiptData(
        ticket_no=TICKET_NO,
        plate_number="B1234XY",
        driver_name="Budi Santoso",
        partner_name="PT Sumber Makmur",
        material_name="Pasir Beton",
        do_number="DO-2026-001",
        status_display="Selesai",
        flow_display="Bongkar (IN)",
        time_in="08/12/2026 08:30",
        time_out="08/12/2026 09:15",
        weight_1="20.500,00 kg",
        weight_2="8.250,00 kg",
        gross="20.500,00 kg",
        tare="8.250,00 kg",
        net="12.250,00 kg",
        supplier_weight="12.300,00 kg",
        variance="-50,00 kg",
        markers=(MARKER_MANUAL, MARKER_ZERO_NET),
        printed_at="08/12/2026 10:00",
        operator_in="Operator Masuk",
        operator_out="Operator Keluar",
        company_name="PT Uji Timbang",
    )


@pytest.fixture
def summary() -> RecapSummary:
    """Two partner groups plus their totals."""
    rows = (
        RecapRow(
            key="pt-sumber-makmur",
            label="PT Sumber Makmur",
            ticket_count=2,
            net_weight_kg=Decimal("24500.00"),
            supplier_weight_kg=Decimal("24600.00"),
            variance_kg=Decimal("-100.00"),
            zero_net_count=1,
        ),
        RecapRow(
            key="pt-batu-jaya",
            label="PT Batu Jaya",
            ticket_count=1,
            net_weight_kg=Decimal("7550.00"),
            supplier_weight_kg=Decimal("7550.00"),
            variance_kg=Decimal("0.00"),
        ),
    )
    return RecapSummary(
        group_by=GROUP_PARTNER,
        rows=rows,
        ticket_count=3,
        net_weight_kg=Decimal("32050.00"),
        supplier_weight_kg=Decimal("32150.00"),
        variance_kg=Decimal("-100.00"),
        zero_net_count=1,
        period_label="Periode 01/12/2026 s/d 08/12/2026",
        generated_at=datetime(2026, 12, 8, 10, 0),
    )


def test_build_receipt_lines_prints_every_field(receipt: ReceiptData) -> None:
    lines = dict(build_receipt_lines(receipt))

    assert lines["No. Tiket"] == TICKET_NO
    assert lines["Nomor Polisi"] == "B1234XY"
    assert lines["Pengemudi"] == "Budi Santoso"
    assert lines["Nomor Surat Jalan (DO)"] == "DO-2026-001"
    assert lines["Status Tiket"] == "Selesai"
    assert lines["Jenis Alur"] == "Bongkar (IN)"
    assert lines["Netto"] == "12.250,00 kg"
    assert lines["Selisih DO"] == "-50,00 kg"
    assert lines["Penanda"] == "Manual, Zero-Net"
    assert lines["Operator Timbang 1"] == "Operator Masuk"
    assert lines["Operator Timbang 2"] == "Operator Keluar"
    assert lines["Waktu Cetak"] == "08/12/2026 10:00"


def test_build_receipt_lines_uses_placeholders_for_blank_fields(
    receipt: ReceiptData,
) -> None:
    blank = replace(
        receipt,
        driver_name="",
        partner_name="",
        material_name="",
        do_number="",
        markers=(),
        operator_in="",
        operator_out="",
    )

    lines = dict(build_receipt_lines(blank))

    assert lines["Pengemudi"] == EMPTY_VALUE_DISPLAY
    assert lines["Relasi"] == EMPTY_VALUE_DISPLAY
    assert lines["Material"] == EMPTY_VALUE_DISPLAY
    assert lines["Nomor Surat Jalan (DO)"] == "Belum diisi"
    assert lines["Penanda"] == EMPTY_VALUE_DISPLAY
    assert lines["Operator Timbang 1"] == EMPTY_VALUE_DISPLAY
    assert lines["Operator Timbang 2"] == EMPTY_VALUE_DISPLAY


# ---------------------------------------------------------------------------
# Receipt PDF
# ---------------------------------------------------------------------------
def test_write_receipt_pdf_creates_the_file_and_parents(
    receipt: ReceiptData,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "receipts" / "2026" / f"struk_{TICKET_NO}.pdf"

    written = write_receipt_pdf(receipt, destination)

    assert written == destination
    assert destination.is_file()
    assert destination.read_bytes().startswith(PDF_SIGNATURE)


def test_write_receipt_pdf_wraps_a_filesystem_failure(
    receipt: ReceiptData,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("cakram penuh")

    monkeypatch.setattr(history_reports.canvas, "Canvas", boom)

    with pytest.raises(ReportError, match="Struk tiket gagal dibuat"):
        write_receipt_pdf(receipt, tmp_path / "struk.pdf")


def test_write_receipt_pdf_rejects_an_unusable_folder(
    receipt: ReceiptData,
    tmp_path: Path,
) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("bukan folder", encoding="utf-8")

    with pytest.raises(ReportError, match="Folder tujuan laporan"):
        write_receipt_pdf(receipt, blocked / "struk.pdf")


# ---------------------------------------------------------------------------
# Excel recap
# ---------------------------------------------------------------------------
def test_write_recap_xlsx_writes_the_report_and_the_total_row(
    summary: RecapSummary,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "rekap_penimbangan.xlsx"

    written = write_recap_xlsx(
        summary,
        destination,
        title=REPORT_TITLE,
        filter_label=summary.period_label,
    )

    assert written == destination
    assert destination.is_file()
    sheet = load_workbook(destination).active
    assert sheet["A1"].value == REPORT_TITLE
    assert sheet["A2"].value == "Kelompok: Relasi"
    assert sheet["A3"].value == f"Filter: {summary.period_label}"
    assert [sheet.cell(row=6, column=index).value for index in range(1, 7)] == (
        list(RECAP_HEADERS)
    )
    assert sheet["A7"].value == "PT Sumber Makmur"
    assert sheet["A8"].value == "PT Batu Jaya"
    assert sheet["B7"].value == 2
    assert sheet["C7"].value == pytest.approx(24500.0)
    assert sheet["F7"].value == 1
    assert sheet["A9"].value == "TOTAL"
    assert sheet["B9"].value == 3
    assert sheet["C9"].value == pytest.approx(32050.0)


def test_write_recap_xlsx_marks_an_empty_report(
    summary: RecapSummary,
    tmp_path: Path,
) -> None:
    empty = RecapSummary(
        group_by=summary.group_by,
        period_label=summary.period_label,
        generated_at=summary.generated_at,
    )
    destination = tmp_path / "rekap_kosong.xlsx"

    write_recap_xlsx(empty, destination)

    sheet = load_workbook(destination).active
    assert sheet["A3"].value == "Filter: Semua tiket"
    assert sheet["A7"].value == NO_DATA_TEXT


def test_write_recap_xlsx_wraps_a_save_failure(
    summary: RecapSummary,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("berkas terkunci")

    monkeypatch.setattr(history_reports.Workbook, "save", boom)

    with pytest.raises(ReportError, match="Berkas Excel rekapitulasi gagal"):
        write_recap_xlsx(summary, tmp_path / "rekap.xlsx")


# ---------------------------------------------------------------------------
# PDF recap
# ---------------------------------------------------------------------------
def test_write_recap_pdf_writes_a_pdf_document(
    summary: RecapSummary,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "rekap_penimbangan.pdf"

    written = write_recap_pdf(
        summary,
        destination,
        title=REPORT_TITLE,
        filter_label=summary.period_label,
        generated_at=summary.generated_at,
    )

    assert written == destination
    assert destination.read_bytes().startswith(PDF_SIGNATURE)


def test_write_recap_pdf_handles_an_empty_report(
    summary: RecapSummary,
    tmp_path: Path,
) -> None:
    empty = RecapSummary(group_by=summary.group_by)
    destination = tmp_path / "rekap_kosong.pdf"

    written = write_recap_pdf(empty, destination)

    assert written == destination
    assert destination.is_file()


def test_write_recap_pdf_wraps_a_build_failure(
    summary: RecapSummary,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("berkas terkunci")

    monkeypatch.setattr(history_reports, "SimpleDocTemplate", boom)

    with pytest.raises(ReportError, match="Berkas PDF rekapitulasi gagal"):
        write_recap_pdf(summary, tmp_path / "rekap.pdf")
