"""PDF receipt and Excel/PDF recap generators of the Laporan module.

Only ``history_logic.py`` calls these helpers; the view never builds a report.
Every file is written with an absolute path resolved by the logic layer, and a
filesystem failure is translated into :class:`core.exceptions.ReportError` with
an Indonesian message (``01-python-style.md``).
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Final
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core.exceptions import ReportError
from core.shell_state import format_weight_kg
from modules.history.history_state import (
    EMPTY_VALUE_DISPLAY,
    RecapSummary,
    ReceiptData,
    format_moment,
)

__all__ = [
    "RECEIPT_FILE_SUFFIX",
    "REPORT_TITLE",
    "build_receipt_lines",
    "write_recap_pdf",
    "write_recap_xlsx",
    "write_receipt_pdf",
]

logger = logging.getLogger(__name__)

RECEIPT_FILE_SUFFIX: Final = ".pdf"
REPORT_TITLE: Final = "REKAPITULASI PENIMBANGAN"
COMPANY_FALLBACK: Final = "JEMBATAN TIMBANG"
NO_DATA_TEXT: Final = "Belum ada data pada filter ini."

PAGE_MARGIN: Final = 18 * mm
LINE_HEIGHT: Final = 7 * mm
LABEL_COLUMN: Final = 62 * mm
VALUE_MAX_CHARS: Final = 52

RECAP_HEADERS: Final[tuple[str, ...]] = (
    "Kelompok",
    "Jumlah Tiket",
    "Netto (kg)",
    "Berat DO (kg)",
    "Selisih DO (kg)",
    "Zero-Net",
)


def build_receipt_lines(receipt: ReceiptData) -> list[tuple[str, str]]:
    """Return the label/value pairs printed on the ticket receipt."""
    return [
        ("No. Tiket", receipt.ticket_no),
        ("Nomor Polisi", receipt.plate_number),
        ("Pengemudi", receipt.driver_name or EMPTY_VALUE_DISPLAY),
        ("Relasi", receipt.partner_name or EMPTY_VALUE_DISPLAY),
        ("Material", receipt.material_name or EMPTY_VALUE_DISPLAY),
        ("Nomor Surat Jalan (DO)", receipt.do_number_display),
        ("Status Tiket", receipt.status_display),
        ("Jenis Alur", receipt.flow_display),
        ("Waktu Timbang 1", receipt.time_in),
        ("Waktu Timbang 2", receipt.time_out),
        ("Berat Timbang 1", receipt.weight_1),
        ("Berat Timbang 2", receipt.weight_2),
        ("Bruto", receipt.gross),
        ("Tara", receipt.tare),
        ("Netto", receipt.net),
        ("Berat Surat Jalan", receipt.supplier_weight),
        ("Selisih DO", receipt.variance),
        ("Penanda", receipt.markers_display),
        ("Operator Timbang 1", receipt.operator_in or EMPTY_VALUE_DISPLAY),
        ("Operator Timbang 2", receipt.operator_out or EMPTY_VALUE_DISPLAY),
        ("Waktu Cetak", receipt.printed_at),
    ]


def _fit(value: str) -> str:
    """Trim a string so it fits the receipt value column."""
    text = str(value)
    if len(text) <= VALUE_MAX_CHARS:
        return text
    return f"{text[: VALUE_MAX_CHARS - 3]}..."


def _ensure_parent(destination: Path) -> None:
    """Create the destination directory before writing a report file."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # pragma: no cover - depends on the filesystem
        raise ReportError(
            "Folder tujuan laporan tidak dapat dibuat.",
            details=str(destination.parent),
        ) from exc


def write_receipt_pdf(receipt: ReceiptData, destination: Path) -> Path:
    """Write the reprintable ticket receipt and return ``destination``."""
    _ensure_parent(destination)
    try:
        document = canvas.Canvas(str(destination), pagesize=A4)
        document.setTitle(f"{receipt.title} {receipt.ticket_no}")
        document.setAuthor(receipt.company_name or COMPANY_FALLBACK)

        width, height = A4
        left = PAGE_MARGIN
        top = height - PAGE_MARGIN
        centre = width / 2

        document.setFont("Helvetica-Bold", 14)
        document.drawCentredString(
            centre, top, receipt.company_name or COMPANY_FALLBACK
        )
        document.setFont("Helvetica-Bold", 12)
        document.drawCentredString(centre, top - 7 * mm, receipt.title)
        document.setFont("Helvetica", 10)
        document.drawCentredString(
            centre, top - 13 * mm, f"No. Tiket: {receipt.ticket_no}"
        )
        document.line(left, top - 17 * mm, width - PAGE_MARGIN, top - 17 * mm)

        cursor = top - 26 * mm
        for label, value in build_receipt_lines(receipt):
            document.setFont("Helvetica", 9)
            document.drawString(left, cursor, label)
            document.setFont("Helvetica-Bold", 9)
            document.drawString(left + LABEL_COLUMN, cursor, _fit(value))
            cursor -= LINE_HEIGHT

        cursor -= 2 * mm
        document.setFont("Helvetica-Oblique", 8)
        document.drawString(
            left, cursor, "Dicetak ulang dari aplikasi Jembatan Timbang."
        )
        document.showPage()
        document.save()
    except OSError as exc:
        logger.exception("Failed to write receipt PDF %s", destination)
        raise ReportError(
            "Struk tiket gagal dibuat. Periksa folder tujuan cetak.",
            details=str(exc),
        ) from exc
    return destination


NUMBER_FORMAT: Final = "#,##0.00"
COLUMN_WIDTHS: Final[tuple[int, ...]] = (32, 14, 16, 16, 16, 12)
_PDF_COLUMN_WIDTHS: Final[tuple[float, ...]] = (
    80 * mm,
    28 * mm,
    34 * mm,
    34 * mm,
    34 * mm,
    24 * mm,
)


def _as_number(value: Decimal) -> float:
    """Convert a ``Decimal`` for an Excel cell (presentation only, no math)."""
    return float(value)


def _xlsx_totals_row(summary: RecapSummary) -> list[object]:
    """Return the ``TOTAL`` line of the Excel recap."""
    total = summary.total_row
    return [
        total.label,
        total.ticket_count,
        _as_number(total.net_weight_kg),
        _as_number(total.supplier_weight_kg),
        _as_number(total.variance_kg),
        total.zero_net_count,
    ]


def write_recap_xlsx(
    summary: RecapSummary,
    destination: Path,
    *,
    title: str = REPORT_TITLE,
    filter_label: str = "",
    generated_at: datetime | None = None,
) -> Path:
    """Write the recap report as an ``.xlsx`` workbook and return the path."""
    _ensure_parent(destination)
    generated = generated_at or summary.generated_at
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Rekap"
    sheet["A1"] = title
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["A2"] = f"Kelompok: {summary.group_label}"
    sheet["A3"] = f"Filter: {filter_label or 'Semua tiket'}"
    sheet["A4"] = f"Dicetak: {format_moment(generated)}"

    header_row = 6
    for index, header in enumerate(RECAP_HEADERS, start=1):
        cell = sheet.cell(row=header_row, column=index, value=header)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", wrap_text=True)

    row_index = header_row + 1
    for row in summary.rows:
        sheet.cell(row=row_index, column=1, value=row.label)
        sheet.cell(row=row_index, column=2, value=row.ticket_count)
        sheet.cell(row=row_index, column=3, value=_as_number(row.net_weight_kg))
        sheet.cell(
            row=row_index, column=4, value=_as_number(row.supplier_weight_kg)
        )
        sheet.cell(row=row_index, column=5, value=_as_number(row.variance_kg))
        sheet.cell(row=row_index, column=6, value=row.zero_net_count)
        for column in (3, 4, 5):
            sheet.cell(row=row_index, column=column).number_format = NUMBER_FORMAT
        row_index += 1

    if summary.is_empty:
        sheet.cell(row=row_index, column=1, value=NO_DATA_TEXT)
    else:
        for index, value in enumerate(_xlsx_totals_row(summary), start=1):
            cell = sheet.cell(row=row_index, column=index, value=value)
            cell.font = Font(bold=True)
            if index in (3, 4, 5):
                cell.number_format = NUMBER_FORMAT

    for index, width in enumerate(COLUMN_WIDTHS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = sheet.cell(row=header_row + 1, column=1)

    try:
        workbook.save(str(destination))
    except OSError as exc:
        logger.exception("Failed to write recap workbook %s", destination)
        raise ReportError(
            "Berkas Excel rekapitulasi gagal dibuat. Periksa folder tujuan.",
            details=str(exc),
        ) from exc
    return destination


def write_recap_pdf(
    summary: RecapSummary,
    destination: Path,
    *,
    title: str = REPORT_TITLE,
    filter_label: str = "",
    generated_at: datetime | None = None,
) -> Path:
    """Write the recap report as a landscape PDF and return the path."""
    _ensure_parent(destination)
    generated = generated_at or summary.generated_at
    styles = getSampleStyleSheet()
    try:
        document = SimpleDocTemplate(
            str(destination),
            pagesize=landscape(A4),
            leftMargin=15 * mm,
            rightMargin=15 * mm,
            topMargin=15 * mm,
            bottomMargin=15 * mm,
            title=title,
            author="Jembatan Timbang",
        )
        story = [
            Paragraph(escape(title), styles["Title"]),
            Paragraph(
                f"Kelompok: {escape(summary.group_label)}", styles["Normal"]
            ),
            Paragraph(
                f"Filter: {escape(filter_label or 'Semua tiket')}",
                styles["Normal"],
            ),
            Paragraph(f"Dicetak: {format_moment(generated)}", styles["Normal"]),
            Spacer(1, 6 * mm),
        ]
        if summary.is_empty:
            story.append(Paragraph(NO_DATA_TEXT, styles["Normal"]))
        else:
            data: list[list[str]] = [list(RECAP_HEADERS)]
            for row in (*summary.rows, summary.total_row):
                data.append(
                    [
                        row.label,
                        str(row.ticket_count),
                        format_weight_kg(row.net_weight_kg),
                        format_weight_kg(row.supplier_weight_kg),
                        format_weight_kg(row.variance_kg),
                        str(row.zero_net_count),
                    ]
                )
            table = Table(data, colWidths=list(_PDF_COLUMN_WIDTHS), repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
                        (
                            "BACKGROUND",
                            (0, 0),
                            (-1, 0),
                            colors.HexColor("#D9E2EC"),
                        ),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ]
                )
            )
            story.append(table)
        document.build(story)
    except OSError as exc:
        logger.exception("Failed to write recap PDF %s", destination)
        raise ReportError(
            "Berkas PDF rekapitulasi gagal dibuat. Periksa folder tujuan.",
            details=str(exc),
        ) from exc
    return destination
