"""Reactive state of the Laporan (history & report) module (Task T5.1.1).

``HistoryState`` is a plain ``@dataclass``: it imports neither ``flet`` nor
``sqlalchemy`` (``.cline/rules/02-architecture-mvvc.md``), so the history table,
the Surat Jalan / CCTV photo preview modal, and the recap report can be asserted
headlessly with ``pytest``.

Scope (``20-1-app-blueprint.md``, menu *Laporan*):

* filter form of the ticket history (period, plate, status, partner, material),
* read-only ``TicketRow`` value objects rendered by ``history_view.py`` - every
  row exposes the DO number, the DO variance, and the manual / ``Zero-Net`` /
  ``Override`` markers required by the PDF receipt,
* ``ReceiptData`` used by the reportlab receipt generator,
* ``PhotoPreview`` resolved from a relative path inside ``BASE_IMAGE_URL``,
* ``RecapSummary`` / ``RecapRow`` of the period, material, or partner report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Final

from core.shell_state import format_weight_kg

__all__ = [
    "EMPTY_VALUE_DISPLAY",
    "EXPORT_FORMAT_LABELS",
    "EXPORT_PDF",
    "EXPORT_XLSX",
    "FILTER_STATUS_ALL",
    "FLOW_IN",
    "FLOW_LABELS",
    "FLOW_OUT",
    "FLOW_ZERO_NET",
    "GROUP_LABELS",
    "GROUP_MATERIAL",
    "GROUP_PARTNER",
    "GROUP_PERIOD",
    "HISTORY_ROW_LIMIT",
    "MARKER_MANUAL",
    "MARKER_OVERRIDE",
    "MARKER_ZERO_NET",
    "NO_DO_NUMBER_TEXT",
    "NO_DO_WEIGHT_TEXT",
    "PHOTO_KINDS",
    "PHOTO_KIND_DO",
    "PHOTO_KIND_LABELS",
    "PHOTO_KIND_LOAD_IN",
    "PHOTO_KIND_LOAD_OUT",
    "PHOTO_KIND_PLATE_IN",
    "PHOTO_KIND_PLATE_OUT",
    "STATUS_CLOSED",
    "STATUS_LABELS",
    "STATUS_OPEN",
    "STATUS_VOID",
    "TAB_HISTORY",
    "TAB_LABELS",
    "TAB_RECAP",
    "ChoiceOption",
    "HistoryState",
    "PhotoPreview",
    "RecapRow",
    "RecapSummary",
    "ReceiptData",
    "TicketFilter",
    "TicketRow",
    "format_variance",
    "format_weight",
]

# --- Tabs --------------------------------------------------------------------
TAB_HISTORY: Final = "history"
TAB_RECAP: Final = "recap"
TAB_LABELS: Final[dict[str, str]] = {
    TAB_HISTORY: "Riwayat Tiket",
    TAB_RECAP: "Rekapitulasi",
}

# --- Ticket status / flow labels --------------------------------------------
STATUS_OPEN: Final = "OPEN"
STATUS_CLOSED: Final = "CLOSED"
STATUS_VOID: Final = "VOID"
STATUS_LABELS: Final[dict[str, str]] = {
    STATUS_OPEN: "Menunggu Timbang 2",
    STATUS_CLOSED: "Selesai",
    STATUS_VOID: "Dibatalkan",
}

FLOW_IN: Final = "IN"
FLOW_OUT: Final = "OUT"
FLOW_ZERO_NET: Final = "ZERO_NET"
FLOW_LABELS: Final[dict[str, str]] = {
    FLOW_IN: "Bongkar (IN)",
    FLOW_OUT: "Muat (OUT)",
    FLOW_ZERO_NET: "Batal Muat",
}

FILTER_STATUS_ALL: Final = ""

# --- Recap grouping ----------------------------------------------------------
GROUP_PERIOD: Final = "period"
GROUP_MATERIAL: Final = "material"
GROUP_PARTNER: Final = "partner"
GROUP_LABELS: Final[dict[str, str]] = {
    GROUP_PERIOD: "Periode (tanggal)",
    GROUP_MATERIAL: "Material",
    GROUP_PARTNER: "Relasi",
}

# --- Export formats ----------------------------------------------------------
EXPORT_XLSX: Final = "xlsx"
EXPORT_PDF: Final = "pdf"
EXPORT_FORMAT_LABELS: Final[dict[str, str]] = {
    EXPORT_XLSX: "Excel (.xlsx)",
    EXPORT_PDF: "PDF",
}

# --- Photo preview kinds -----------------------------------------------------
# One kind per ``weighing_ticket_photos`` slot (``role`` + ``stage``), plus the
# Surat Jalan document (``DO``) that may come from the camera or the operator
# (``20-1-app-blueprint.md``).
PHOTO_KIND_DO: Final = "DO"
PHOTO_KIND_PLATE_IN: Final = "PLATE_IN"
PHOTO_KIND_PLATE_OUT: Final = "PLATE_OUT"
PHOTO_KIND_LOAD_IN: Final = "LOAD_IN"
PHOTO_KIND_LOAD_OUT: Final = "LOAD_OUT"
PHOTO_KIND_LABELS: Final[dict[str, str]] = {
    PHOTO_KIND_DO: "Foto Surat Jalan",
    PHOTO_KIND_PLATE_IN: "Foto Nomor Polisi Timbang 1",
    PHOTO_KIND_PLATE_OUT: "Foto Nomor Polisi Timbang 2",
    PHOTO_KIND_LOAD_IN: "Foto Muatan Timbang 1",
    PHOTO_KIND_LOAD_OUT: "Foto Muatan Timbang 2",
}
PHOTO_KINDS: Final[tuple[str, ...]] = (
    PHOTO_KIND_DO,
    PHOTO_KIND_PLATE_IN,
    PHOTO_KIND_PLATE_OUT,
    PHOTO_KIND_LOAD_IN,
    PHOTO_KIND_LOAD_OUT,
)

# --- Markers ----------------------------------------------------------------
MARKER_MANUAL: Final = "Manual"
MARKER_ZERO_NET: Final = "Zero-Net"
MARKER_OVERRIDE: Final = "Override"

# --- Display helpers ---------------------------------------------------------
EMPTY_VALUE_DISPLAY: Final = "-"
NO_DO_NUMBER_TEXT: Final = "Belum diisi"
NO_DO_WEIGHT_TEXT: Final = "Belum ada berat DO"
UNKNOWN_STATUS_DISPLAY: Final = "Tidak diketahui"
UNKNOWN_FLOW_DISPLAY: Final = "Belum ditentukan"
UNKNOWN_GROUP_DISPLAY: Final = "Tanpa keterangan"

#: Maximum number of rows rendered by the history table (performance guard).
HISTORY_ROW_LIMIT: Final = 500


def format_weight(value_kg: Decimal | None) -> str:
    """Render a kilogram value with the ``kg`` suffix (``"-"`` when empty)."""
    if value_kg is None:
        return EMPTY_VALUE_DISPLAY
    return f"{format_weight_kg(value_kg)} kg"


def format_variance(value_kg: Decimal | None) -> str:
    """Render a DO variance with an explicit sign (negative means short)."""
    if value_kg is None:
        return EMPTY_VALUE_DISPLAY
    sign = "+" if value_kg > 0 else ""
    return f"{sign}{format_weight_kg(value_kg)} kg"


@dataclass(frozen=True, slots=True)
class ChoiceOption:
    """One selectable entry of the partner / material filter dropdown."""

    value: int
    label: str


@dataclass(frozen=True, slots=True)
class TicketFilter:
    """Validated filter of the history table and the recap report."""

    date_from: date | None = None
    date_to: date | None = None
    plate_number: str = ""
    status: str = FILTER_STATUS_ALL
    partner_id: int | None = None
    material_id: int | None = None

    @property
    def has_period(self) -> bool:
        """``True`` when at least one period boundary is set."""
        return self.date_from is not None or self.date_to is not None

    @property
    def is_empty(self) -> bool:
        """``True`` when no restriction is applied (all tickets match)."""
        return not (
            self.has_period
            or self.plate_number
            or self.status
            or self.partner_id is not None
            or self.material_id is not None
        )


def format_moment(moment: datetime | None) -> str:
    """Render a ticket timestamp as ``08/12/2026 09:15`` in local time."""
    if moment is None:
        return EMPTY_VALUE_DISPLAY
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d/%m/%Y %H:%M")


def format_date(moment: date | None) -> str:
    """Render a date as ``08/12/2026`` or the empty placeholder."""
    if moment is None:
        return EMPTY_VALUE_DISPLAY
    return moment.strftime("%d/%m/%Y")


@dataclass(frozen=True, slots=True)
class TicketRow:
    """One read-only row of the history table.

    ``history_logic.py`` builds the row from a ``WeighingTicket`` ORM instance;
    the view never touches the session (``03-flet-ui.md``).
    """

    ticket_id: int
    ticket_no: str
    plate_number: str
    driver_name: str = ""
    partner_name: str = ""
    material_name: str = ""
    do_number: str = ""
    status: str = STATUS_OPEN
    flow_type: str = ""
    time_in: datetime | None = None
    time_out: datetime | None = None
    weight_1_kg: Decimal | None = None
    weight_2_kg: Decimal | None = None
    gross_kg: Decimal | None = None
    tare_kg: Decimal | None = None
    net_kg: Decimal | None = None
    supplier_weight_kg: Decimal | None = None
    weight_variance_kg: Decimal | None = None
    is_manual_weight: bool = False
    is_zero_net: bool = False
    is_overridden: bool = False
    photo_paths: dict[str, str] = field(default_factory=dict)

    @property
    def status_display(self) -> str:
        """Indonesian label of the ticket status."""
        return STATUS_LABELS.get(self.status, UNKNOWN_STATUS_DISPLAY)

    @property
    def flow_display(self) -> str:
        """Indonesian label of the flow type."""
        return FLOW_LABELS.get(self.flow_type, UNKNOWN_FLOW_DISPLAY)

    @property
    def moment(self) -> datetime | None:
        """Most relevant timestamp of the ticket (Timbang 2 first)."""
        return self.time_out or self.time_in

    @property
    def moment_display(self) -> str:
        """Formatted ticket timestamp."""
        return format_moment(self.moment)

    @property
    def time_in_display(self) -> str:
        """Formatted Timbang 1 timestamp."""
        return format_moment(self.time_in)

    @property
    def time_out_display(self) -> str:
        """Formatted Timbang 2 timestamp."""
        return format_moment(self.time_out)

    @property
    def net_display(self) -> str:
        """Formatted net weight."""
        return format_weight(self.net_kg)

    @property
    def gross_display(self) -> str:
        """Formatted gross weight."""
        return format_weight(self.gross_kg)

    @property
    def tare_display(self) -> str:
        """Formatted tare weight."""
        return format_weight(self.tare_kg)

    @property
    def weight_1_display(self) -> str:
        """Formatted Timbang 1 weight."""
        return format_weight(self.weight_1_kg)

    @property
    def weight_2_display(self) -> str:
        """Formatted Timbang 2 weight."""
        return format_weight(self.weight_2_kg)

    @property
    def supplier_weight_display(self) -> str:
        """Formatted surat jalan (DO) weight."""
        return format_weight(self.supplier_weight_kg)

    @property
    def variance_display(self) -> str:
        """Formatted DO variance (net weight minus DO weight)."""
        return format_variance(self.weight_variance_kg)

    @property
    def do_number_display(self) -> str:
        """DO number or the "not filled" hint."""
        return self.do_number or NO_DO_NUMBER_TEXT

    @property
    def partner_display(self) -> str:
        """Partner name or the empty placeholder."""
        return self.partner_name or EMPTY_VALUE_DISPLAY

    @property
    def material_display(self) -> str:
        """Material name or the empty placeholder."""
        return self.material_name or EMPTY_VALUE_DISPLAY

    @property
    def markers(self) -> tuple[str, ...]:
        """Anti-fraud markers printed on the receipt."""
        labels: list[str] = []
        if self.is_manual_weight:
            labels.append(MARKER_MANUAL)
        if self.is_zero_net:
            labels.append(MARKER_ZERO_NET)
        if self.is_overridden:
            labels.append(MARKER_OVERRIDE)
        return tuple(labels)

    @property
    def markers_display(self) -> str:
        """Comma separated markers, or the empty placeholder."""
        return ", ".join(self.markers) or EMPTY_VALUE_DISPLAY

    @property
    def has_do_photo(self) -> bool:
        """``True`` when a surat jalan photo path is stored."""
        return self.has_photo(PHOTO_KIND_DO)

    def has_photo(self, kind: str) -> bool:
        """``True`` when the requested ``weighing_ticket_photos`` slot exists."""
        return bool(self.photo_path(kind))

    def photo_path(self, kind: str) -> str:
        """Return the stored relative path of the requested photo kind."""
        return self.photo_paths.get(kind, "")


@dataclass(frozen=True, slots=True)
class PhotoPreview:
    """Resolved surat jalan / CCTV snapshot shown in the preview modal."""

    ticket_no: str
    kind: str
    label: str
    relative_path: str
    source: str
    is_remote: bool
    exists: bool

    @property
    def is_missing(self) -> bool:
        """``True`` when a local file is not found on the shared storage."""
        return not self.exists

    @property
    def dialog_title(self) -> str:
        """Title of the preview dialog."""
        return f"{self.label} - {self.ticket_no}"

    @property
    def caption(self) -> str:
        """Path caption printed under the image."""
        location = "URL kamera" if self.is_remote else "Folder gambar"
        return f"{location}: {self.relative_path}"


@dataclass(frozen=True, slots=True)
class RecapRow:
    """One aggregated line of the recap report."""

    key: str
    label: str
    ticket_count: int = 0
    net_weight_kg: Decimal = Decimal("0.00")
    supplier_weight_kg: Decimal = Decimal("0.00")
    variance_kg: Decimal = Decimal("0.00")
    zero_net_count: int = 0

    @property
    def net_display(self) -> str:
        """Formatted net weight of the group."""
        return format_weight(self.net_weight_kg)

    @property
    def supplier_weight_display(self) -> str:
        """Formatted surat jalan weight of the group."""
        return format_weight(self.supplier_weight_kg)

    @property
    def variance_display(self) -> str:
        """Formatted DO variance of the group."""
        return format_variance(self.variance_kg)

    @property
    def ticket_count_display(self) -> str:
        """Ticket count rendered as text."""
        return str(self.ticket_count)


TOTAL_ROW_LABEL: Final = "TOTAL"


@dataclass(frozen=True, slots=True)
class RecapSummary:
    """Aggregated recap report rendered in the second tab and exported."""

    group_by: str = GROUP_PERIOD
    rows: tuple[RecapRow, ...] = ()
    ticket_count: int = 0
    net_weight_kg: Decimal = Decimal("0.00")
    supplier_weight_kg: Decimal = Decimal("0.00")
    variance_kg: Decimal = Decimal("0.00")
    zero_net_count: int = 0
    period_label: str = ""
    generated_at: datetime | None = None

    @property
    def group_label(self) -> str:
        """Indonesian label of the active grouping."""
        return GROUP_LABELS.get(self.group_by, self.group_by)

    @property
    def is_empty(self) -> bool:
        """``True`` when no ticket matched the recap filters."""
        return not self.rows

    @property
    def net_display(self) -> str:
        """Formatted total net weight."""
        return format_weight(self.net_weight_kg)

    @property
    def supplier_weight_display(self) -> str:
        """Formatted total surat jalan weight."""
        return format_weight(self.supplier_weight_kg)

    @property
    def variance_display(self) -> str:
        """Formatted total DO variance."""
        return format_variance(self.variance_kg)

    @property
    def net_ton_display(self) -> str:
        """Total net weight rendered in tons (``12,34 ton``)."""
        tons = (self.net_weight_kg / Decimal("1000")).quantize(Decimal("0.01"))
        return f"{format_weight_kg(tons)} ton"

    @property
    def generated_display(self) -> str:
        """Formatted generation timestamp."""
        return format_moment(self.generated_at)

    @property
    def total_row(self) -> RecapRow:
        """The ``TOTAL`` line of the recap table."""
        return RecapRow(
            key="__total__",
            label=TOTAL_ROW_LABEL,
            ticket_count=self.ticket_count,
            net_weight_kg=self.net_weight_kg,
            supplier_weight_kg=self.supplier_weight_kg,
            variance_kg=self.variance_kg,
            zero_net_count=self.zero_net_count,
        )


@dataclass(frozen=True, slots=True)
class ReceiptData:
    """Everything printed on the reprintable ticket receipt (PDF)."""

    ticket_no: str
    plate_number: str
    driver_name: str
    partner_name: str
    material_name: str
    do_number: str
    status_display: str
    flow_display: str
    time_in: str
    time_out: str
    weight_1: str
    weight_2: str
    gross: str
    tare: str
    net: str
    supplier_weight: str
    variance: str
    markers: tuple[str, ...]
    printed_at: str
    operator_in: str = ""
    operator_out: str = ""
    company_name: str = ""

    @property
    def markers_display(self) -> str:
        """Comma separated anti-fraud markers."""
        return ", ".join(self.markers) or EMPTY_VALUE_DISPLAY

    @property
    def do_number_display(self) -> str:
        """DO number or the "not filled" hint."""
        return self.do_number or NO_DO_NUMBER_TEXT

    @property
    def title(self) -> str:
        """Document title printed at the top of the receipt."""
        return "STRUK TIKET TIMBANG"

    @property
    def document_name(self) -> str:
        """File stem used for the receipt PDF."""
        return f"struk_{_safe_file_stem(self.ticket_no) or 'tiket'}"


def _safe_file_stem(raw: str) -> str:
    """Keep ``A-Z``, ``0-9``, ``-`` and ``_`` so the stem is filesystem safe."""
    return "".join(char for char in raw if char.isalnum() or char in "-_")


def _option_label(options: list[ChoiceOption], raw_key: str) -> str:
    """Return the label of the chosen dropdown option (``""`` when unset)."""
    try:
        selected = int(raw_key)
    except (TypeError, ValueError):
        return ""
    for option in options:
        if option.value == selected:
            return option.label
    return ""


@dataclass(slots=True)
class HistoryState:
    """Reactive state of the *Laporan* screen (history + recap tabs)."""

    date_from_text: str = ""
    date_to_text: str = ""
    plate_text: str = ""
    status_filter: str = FILTER_STATUS_ALL
    partner_key: str = ""
    material_key: str = ""
    group_by: str = GROUP_PERIOD

    partner_options: list[ChoiceOption] = field(default_factory=list)
    material_options: list[ChoiceOption] = field(default_factory=list)

    tickets: list[TicketRow] = field(default_factory=list)
    selected_ticket_id: int | None = None
    truncated: bool = False
    row_limit: int = HISTORY_ROW_LIMIT

    recap: RecapSummary | None = None
    active_tab: str = TAB_HISTORY
    photo_preview: PhotoPreview | None = None

    base_image_url: str = ""
    is_busy: bool = False
    error_message: str = ""
    success_message: str = ""
    last_export_path: str = ""

    # -- reference data ------------------------------------------------------
    def set_reference_options(
        self,
        partners: list[ChoiceOption],
        materials: list[ChoiceOption],
    ) -> None:
        """Replace the partner / material dropdown entries."""
        self.partner_options = list(partners)
        self.material_options = list(materials)

    # -- history table -------------------------------------------------------
    def set_tickets(
        self,
        rows: list[TicketRow],
        *,
        truncated: bool = False,
    ) -> None:
        """Replace the history rows and keep a valid selection."""
        self.tickets = list(rows)
        self.truncated = truncated
        if self.selected_ticket_id is not None and not any(
            row.ticket_id == self.selected_ticket_id for row in self.tickets
        ):
            self.selected_ticket_id = None

    @property
    def selected_ticket(self) -> TicketRow | None:
        """Currently selected history row (``None`` when nothing is selected)."""
        for row in self.tickets:
            if row.ticket_id == self.selected_ticket_id:
                return row
        return None

    def select_ticket(self, ticket_id: int | None) -> bool:
        """Select ``ticket_id`` when it exists in the current result set."""
        if ticket_id is None:
            self.selected_ticket_id = None
            return True
        if not any(row.ticket_id == ticket_id for row in self.tickets):
            return False
        self.selected_ticket_id = ticket_id
        return True

    @property
    def ticket_count(self) -> int:
        """Number of loaded history rows."""
        return len(self.tickets)

    @property
    def ticket_summary(self) -> str:
        """Status line above the history table."""
        if self.is_busy:
            return "Memuat data tiket ..."
        if not self.tickets:
            return "Belum ada tiket yang sesuai filter."
        summary = f"{len(self.tickets)} tiket ditampilkan"
        if self.truncated:
            summary += f" (dibatasi {self.row_limit} baris, persempit filter)"
        return summary

    # -- filters -------------------------------------------------------------
    @property
    def status_label(self) -> str:
        """Indonesian label of the active status filter."""
        return STATUS_LABELS.get(self.status_filter, "Semua status")

    @property
    def partner_label(self) -> str:
        """Label of the selected partner filter (``""`` when unset)."""
        return _option_label(self.partner_options, self.partner_key)

    @property
    def material_label(self) -> str:
        """Label of the selected material filter (``""`` when unset)."""
        return _option_label(self.material_options, self.material_key)

    @property
    def filter_summary(self) -> str:
        """Human readable filter description used on reports."""
        parts: list[str] = []
        if self.date_from_text or self.date_to_text:
            start = self.date_from_text or "awal"
            end = self.date_to_text or "akhir"
            parts.append(f"Periode {start} s/d {end}")
        if self.plate_text:
            parts.append(f"Plat {self.plate_text.upper()}")
        if self.status_filter:
            parts.append(self.status_label)
        if self.partner_label:
            parts.append(f"Relasi {self.partner_label}")
        if self.material_label:
            parts.append(f"Material {self.material_label}")
        return " | ".join(parts) or "Semua tiket"

    def reset_filters(self) -> None:
        """Clear every history / recap filter back to "all tickets"."""
        self.date_from_text = ""
        self.date_to_text = ""
        self.plate_text = ""
        self.status_filter = FILTER_STATUS_ALL
        self.partner_key = ""
        self.material_key = ""

    # -- recap ---------------------------------------------------------------
    def set_recap(self, recap: RecapSummary | None) -> None:
        """Store the freshly computed recap report."""
        self.recap = recap

    @property
    def recap_summary(self) -> str:
        """Status line above the recap table."""
        if self.is_busy:
            return "Menghitung rekapitulasi ..."
        if self.recap is None:
            return "Rekapitulasi belum dimuat."
        if self.recap.is_empty:
            return "Belum ada tiket selesai pada filter ini."
        return (
            f"{self.recap.group_label}: {self.recap.ticket_count} tiket | "
            f"Netto {self.recap.net_display} ({self.recap.net_ton_display})"
        )

    def switch_tab(self, tab: str) -> str:
        """Activate ``history`` or ``recap`` and return the active tab."""
        if tab not in TAB_LABELS:
            raise ValueError(f"Tab laporan tidak dikenal: {tab}.")
        self.active_tab = tab
        return self.active_tab

    @property
    def can_export(self) -> bool:
        """``True`` when the recap table holds data ready to be exported."""
        return self.recap is not None and not self.recap.is_empty and not self.is_busy

    # -- photo preview -------------------------------------------------------
    def open_photo_preview(self, preview: PhotoPreview) -> None:
        """Open the modal for the resolved surat jalan / CCTV snapshot."""
        self.photo_preview = preview

    def close_photo_preview(self) -> None:
        """Close the photo preview modal."""
        self.photo_preview = None

    @property
    def has_photo_preview(self) -> bool:
        """``True`` while the preview modal is open."""
        return self.photo_preview is not None

    # -- messages ------------------------------------------------------------
    def clear_messages(self) -> None:
        """Clear both the error and the success banner."""
        self.error_message = ""
        self.success_message = ""

    def show_error(self, message: str) -> None:
        """Show an Indonesian error banner and drop any stale success text."""
        self.error_message = message
        self.success_message = ""

    def show_success(self, message: str, *, export_path: str = "") -> None:
        """Show an Indonesian success banner and remember the exported file."""
        self.success_message = message
        self.error_message = ""
        if export_path:
            self.last_export_path = export_path

    # -- busy ----------------------------------------------------------------
    def begin_busy(self) -> None:
        """Mark the screen as busy (disables the action buttons)."""
        self.is_busy = True
        self.clear_messages()

    def finish_busy(self) -> None:
        """Release the busy flag."""
        self.is_busy = False
