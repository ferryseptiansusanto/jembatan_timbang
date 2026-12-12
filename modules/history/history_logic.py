"""Business logic of the Laporan (history & report) module (Task T5.1.1).

``HistoryLogic`` inherits :class:`core.base_logic.BaseLogic` and never imports
``flet`` (``02-architecture-mvvc.md``): filtering, recap aggregation, photo path
resolution, PDF receipt reprint, and Excel/PDF export are 100% headless.

Every write is routed through :meth:`BaseLogic._mutate` so an ``AuditLog`` entry
is committed together with the action, and every expected failure becomes an
Indonesian ``state.error_message`` instead of a traceback in the UI.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Final
from urllib.parse import urlparse

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from core.base_logic import BaseLogic
from core.config import PROJECT_ROOT, Settings, get_settings
from core.exceptions import DataNotFoundError, ReportError, WeighbridgeError
from models.auth import User
from models.master import Material, Partner, ScaleConfig
from models.transaction import AuditLog, WeighingTicket
from modules.history.history_reports import (
    RECEIPT_FILE_SUFFIX,
    REPORT_TITLE,
    write_recap_pdf,
    write_recap_xlsx,
    write_receipt_pdf,
)
from modules.history.history_state import (
    EXPORT_FORMAT_LABELS,
    EXPORT_PDF,
    EXPORT_XLSX,
    GROUP_LABELS,
    GROUP_MATERIAL,
    GROUP_PARTNER,
    GROUP_PERIOD,
    PHOTO_KIND_DO,
    PHOTO_KIND_LABELS,
    PHOTO_KIND_LOAD_IN,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    PHOTO_KIND_PLATE_OUT,
    PHOTO_KINDS,
    STATUS_CLOSED,
    STATUS_LABELS,
    UNKNOWN_GROUP_DISPLAY,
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
)

logger = logging.getLogger(__name__)

__all__ = [
    "AUDIT_ACTION_EXPORT",
    "AUDIT_ACTION_PRINT",
    "PLATE_SANITIZER",
    "HistoryLogic",
    "build_date_bounds",
    "build_export_file_name",
    "build_photo_paths",
    "build_recap_summary",
    "build_receipt",
    "build_ticket_row",
    "describe_filter",
    "normalise_plate_filter",
    "parse_date_text",
    "parse_optional_int",
    "photo_kind_of",
    "recap_group_key",
    "resolve_photo_source",
]

AUDIT_ACTION_PRINT: Final = "PRINT_RECEIPT"
AUDIT_ACTION_EXPORT: Final = "EXPORT_REPORT"
AUDIT_TARGET_TABLE: Final = "weighing_tickets"

RECEIPT_DIRECTORY: Final = "receipts"
DEFAULT_EXPORT_DIRECTORY: Final = "exports"
REPORT_FILE_PREFIX: Final = "rekap_penimbangan"

DATE_FORMATS: Final[tuple[str, ...]] = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y")
PLATE_SANITIZER: Final = re.compile(r"[^A-Z0-9]")


# ---------------------------------------------------------------------------
# Pure validation helpers
# ---------------------------------------------------------------------------
def parse_date_text(raw: str, label: str) -> date | None:
    """Parse ``DD/MM/YYYY``, ``YYYY-MM-DD``, or ``DD-MM-YYYY``; ``""`` is unset."""
    text = (raw or "").strip()
    if not text:
        return None
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise ValueError(f"{label} harus berformat DD/MM/YYYY.")


def parse_optional_int(raw: str, label: str) -> int | None:
    """Parse a positive integer dropdown key; ``""`` means "no filter"."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(f"{label} tidak valid.") from exc
    if value <= 0:
        raise ValueError(f"{label} tidak valid.")
    return value


def normalise_plate_filter(raw: str) -> str:
    """Upper-case and strip punctuation so a partial plate search still works."""
    return PLATE_SANITIZER.sub("", (raw or "").upper())


def build_date_bounds(
    filters: TicketFilter,
) -> tuple[datetime | None, datetime | None]:
    """Return the inclusive start and exclusive end of the filter period."""
    if (
        filters.date_from is not None
        and filters.date_to is not None
        and filters.date_from > filters.date_to
    ):
        raise ValueError("Tanggal awal tidak boleh melebihi tanggal akhir.")
    start = (
        datetime.combine(filters.date_from, time.min, tzinfo=UTC)
        if filters.date_from is not None
        else None
    )
    end = (
        datetime.combine(
            filters.date_to + timedelta(days=1), time.min, tzinfo=UTC
        )
        if filters.date_to is not None
        else None
    )
    return start, end


def describe_filter(filters: TicketFilter, state: HistoryState) -> str:
    """Render a human readable filter description for report headers."""
    parts: list[str] = []
    if filters.has_period:
        start = format_date(filters.date_from)
        end = format_date(filters.date_to)
        parts.append(f"Periode {start} s/d {end}")
    if filters.plate_number:
        parts.append(f"Plat {filters.plate_number}")
    if filters.status:
        parts.append(STATUS_LABELS.get(filters.status, filters.status))
    if state.partner_label:
        parts.append(f"Relasi {state.partner_label}")
    if state.material_label:
        parts.append(f"Material {state.material_label}")
    return " | ".join(parts) or "Semua tiket"


def resolve_photo_source(
    relative_path: str,
    base_image_url: str,
) -> tuple[str, bool]:
    """Resolve a stored relative path into a local path or a remote URL.

    Returns ``(source, is_remote)``. Absolute paths and ``..`` traversal are
    rejected because the database must never point outside ``BASE_IMAGE_URL``.
    """
    path = (relative_path or "").strip()
    if not path:
        raise ValueError("Path foto tidak tersedia untuk tiket ini.")
    parsed = urlparse(path)
    if parsed.scheme in {"http", "https"}:
        return path, True

    root = (base_image_url or "").strip()
    if urlparse(root).scheme in {"http", "https"}:
        return f"{root.rstrip('/')}/{path.lstrip('/')}", True

    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError("Path foto harus relatif terhadap folder gambar.")
    if ".." in Path(path.replace("\\", "/")).parts:
        raise ValueError("Path foto tidak boleh keluar dari folder gambar.")
    base = Path(root).expanduser() if root else Path(".")
    return str(base / candidate), False


def build_export_file_name(
    prefix: str,
    extension: str,
    moment: datetime,
) -> str:
    """Build a timestamped report file name (``rekap_penimbangan_...``)."""
    local = moment.astimezone() if moment.tzinfo is not None else moment
    return f"{prefix}_{local.strftime('%Y%m%d_%H%M%S')}.{extension}"


# ---------------------------------------------------------------------------
# ORM -> value object converters (pure, no session access)
# ---------------------------------------------------------------------------
def _enum_value(value: object) -> str:
    """Return the raw string of a SQLAlchemy ``Enum`` value (``""`` if NULL)."""
    if value is None:
        return ""
    return str(getattr(value, "value", value))


def _decimal(value: Decimal | None) -> Decimal | None:
    """Return the stored ``Decimal`` unchanged (``None`` stays ``None``)."""
    return None if value is None else Decimal(value)


# ``weighing_ticket_photos`` role/stage/source values (mirrors
# ``models.transaction.PhotoRole``/``PhotoStage``/``PhotoSource``).
PHOTO_ROLE_DO: Final = "DO"
PHOTO_SOURCE_CAMERA: Final = "CAMERA"
PHOTO_SOURCE_UPLOAD: Final = "UPLOAD"
PHOTO_KIND_BY_ROLE_STAGE: Final[dict[tuple[str, str], str]] = {
    ("PLATE", "IN"): PHOTO_KIND_PLATE_IN,
    ("PLATE", "OUT"): PHOTO_KIND_PLATE_OUT,
    ("LOAD", "IN"): PHOTO_KIND_LOAD_IN,
    ("LOAD", "OUT"): PHOTO_KIND_LOAD_OUT,
}
# The Surat Jalan may exist twice: the operator upload is the document kept on
# file, so it wins over the camera snapshot of the same slot.
PHOTO_PREFERRED_SOURCE: Final[dict[str, str]] = {
    PHOTO_KIND_DO: PHOTO_SOURCE_UPLOAD,
}


def photo_kind_of(role: str, stage: str) -> str:
    """Return the preview kind of one ``(role, stage)`` photo slot."""
    if role == PHOTO_ROLE_DO:
        return PHOTO_KIND_DO
    return PHOTO_KIND_BY_ROLE_STAGE.get((role, stage), "")


def build_photo_paths(ticket: WeighingTicket) -> dict[str, str]:
    """Map the ``TicketPhoto`` rows of ``ticket`` onto :data:`PHOTO_KINDS`.

    ``20-1-app-blueprint.md`` stores one file per ``(role, stage, source)``
    slot, so the history screen resolves the preview path per kind instead of
    reading a fixed column. A row without a role/stage combination known to
    this module is ignored, which keeps a hand edited database harmless.
    """
    paths: dict[str, str] = {}
    preferred: dict[str, bool] = {}
    for photo in ticket.photos or ():
        role = _enum_value(photo.role).upper()
        stage = _enum_value(photo.stage).upper()
        kind = photo_kind_of(role, stage)
        path = (photo.path or "").strip()
        if not kind or not path:
            continue
        wanted = PHOTO_PREFERRED_SOURCE.get(kind, PHOTO_SOURCE_CAMERA)
        is_preferred = _enum_value(photo.source).upper() == wanted
        if kind in paths and (preferred.get(kind, False) or not is_preferred):
            continue
        paths[kind] = path
        preferred[kind] = is_preferred
    return paths


def build_ticket_row(ticket: WeighingTicket) -> TicketRow:
    """Convert a ``WeighingTicket`` into the read-only ``TicketRow``."""
    return TicketRow(
        ticket_id=ticket.id,
        ticket_no=ticket.ticket_no,
        plate_number=ticket.plate_number,
        driver_name=ticket.driver_name or "",
        partner_name=ticket.partner.name if ticket.partner is not None else "",
        material_name=ticket.material.name if ticket.material is not None else "",
        do_number=ticket.do_number or "",
        status=_enum_value(ticket.status),
        flow_type=_enum_value(ticket.flow_type),
        time_in=ticket.time_1,
        time_out=ticket.time_2,
        weight_1_kg=_decimal(ticket.weight_1),
        weight_2_kg=_decimal(ticket.weight_2),
        gross_kg=_decimal(ticket.gross_weight),
        tare_kg=_decimal(ticket.tare_weight),
        net_kg=_decimal(ticket.net_weight),
        supplier_weight_kg=_decimal(ticket.supplier_weight),
        weight_variance_kg=_decimal(ticket.weight_variance),
        is_manual_weight=bool(ticket.is_manual_weight),
        is_zero_net=bool(ticket.is_zero_net),
        is_overridden=ticket.override_by is not None,
        photo_paths=build_photo_paths(ticket),
    )


def build_receipt(
    ticket: WeighingTicket,
    printed_at: datetime,
    *,
    company_name: str = "",
) -> ReceiptData:
    """Build the receipt payload printed by ``write_receipt_pdf``."""
    row = build_ticket_row(ticket)
    return ReceiptData(
        ticket_no=row.ticket_no,
        plate_number=row.plate_number,
        driver_name=row.driver_name,
        partner_name=row.partner_name,
        material_name=row.material_name,
        do_number=row.do_number,
        status_display=row.status_display,
        flow_display=row.flow_display,
        time_in=row.time_in_display,
        time_out=row.time_out_display,
        weight_1=row.weight_1_display,
        weight_2=row.weight_2_display,
        gross=row.gross_display,
        tare=row.tare_display,
        net=row.net_display,
        supplier_weight=row.supplier_weight_display,
        variance=row.variance_display,
        markers=row.markers,
        printed_at=format_moment(printed_at),
        company_name=company_name,
    )


def recap_group_key(row: TicketRow, group_by: str) -> tuple[str, str]:
    """Return the ``(sort key, label)`` of a row for the requested grouping."""
    if group_by == GROUP_PERIOD:
        moment = row.moment
        if moment is None:
            return "", UNKNOWN_GROUP_DISPLAY
        local_day = moment.astimezone().date() if moment.tzinfo else moment.date()
        return local_day.isoformat(), format_date(local_day)
    if group_by == GROUP_MATERIAL:
        label = row.material_name or UNKNOWN_GROUP_DISPLAY
        return label.casefold(), label
    if group_by == GROUP_PARTNER:
        label = row.partner_name or UNKNOWN_GROUP_DISPLAY
        return label.casefold(), label
    raise ValueError("Pengelompokan rekapitulasi tidak dikenal.")


@dataclass(slots=True)
class _RecapBucket:
    """Mutable accumulator used while aggregating the recap report."""

    label: str
    ticket_count: int = 0
    net_weight_kg: Decimal = Decimal("0.00")
    supplier_weight_kg: Decimal = Decimal("0.00")
    variance_kg: Decimal = Decimal("0.00")
    zero_net_count: int = 0


def build_recap_summary(
    rows: list[TicketRow],
    group_by: str,
    *,
    period_label: str = "",
    generated_at: datetime | None = None,
) -> RecapSummary:
    """Aggregate ``rows`` into the recap report of the active grouping."""
    if group_by not in GROUP_LABELS:
        raise ValueError("Pengelompokan rekapitulasi tidak dikenal.")
    buckets: dict[str, _RecapBucket] = {}
    for row in rows:
        key, label = recap_group_key(row, group_by)
        bucket = buckets.get(key)
        if bucket is None:
            bucket = _RecapBucket(label=label)
            buckets[key] = bucket
        bucket.ticket_count += 1
        bucket.net_weight_kg += row.net_kg or Decimal("0.00")
        bucket.supplier_weight_kg += row.supplier_weight_kg or Decimal("0.00")
        bucket.variance_kg += row.weight_variance_kg or Decimal("0.00")
        if row.is_zero_net:
            bucket.zero_net_count += 1

    recap_rows = tuple(
        RecapRow(
            key=key,
            label=buckets[key].label,
            ticket_count=buckets[key].ticket_count,
            net_weight_kg=buckets[key].net_weight_kg,
            supplier_weight_kg=buckets[key].supplier_weight_kg,
            variance_kg=buckets[key].variance_kg,
            zero_net_count=buckets[key].zero_net_count,
        )
        for key in sorted(buckets)
    )
    return RecapSummary(
        group_by=group_by,
        rows=recap_rows,
        ticket_count=sum(row.ticket_count for row in recap_rows),
        net_weight_kg=sum(
            (row.net_weight_kg for row in recap_rows), Decimal("0.00")
        ),
        supplier_weight_kg=sum(
            (row.supplier_weight_kg for row in recap_rows), Decimal("0.00")
        ),
        variance_kg=sum(
            (row.variance_kg for row in recap_rows), Decimal("0.00")
        ),
        zero_net_count=sum(row.zero_net_count for row in recap_rows),
        period_label=period_label,
        generated_at=generated_at,
    )


# ---------------------------------------------------------------------------
# Logic layer
# ---------------------------------------------------------------------------
class HistoryLogic(BaseLogic):
    """Filter, reprint, preview, and export the weighing history (headless)."""

    def __init__(
        self,
        state: HistoryState | None = None,
        session: Session | None = None,
        *,
        settings: Settings | None = None,
        clock: Callable[[], datetime] | None = None,
        export_dir: Path | str | None = None,
    ) -> None:
        super().__init__(state, session)
        self._settings = settings if settings is not None else get_settings()
        self.clock = clock or (lambda: datetime.now(UTC))
        self._export_dir = Path(export_dir) if export_dir is not None else None
        self.company_name = str(
            getattr(self._settings, "company_name", "") or ""
        ).strip()
        self.user_id: int | None = None
        self.role: str = ""

    # -- configuration -------------------------------------------------------
    @property
    def now(self) -> datetime:
        """Current timestamp (injectable for deterministic tests)."""
        return self.clock()

    @property
    def export_dir(self) -> Path:
        """Directory holding the exported recap files and receipt PDFs."""
        if self._export_dir is not None:
            return self._export_dir
        return PROJECT_ROOT / DEFAULT_EXPORT_DIRECTORY

    @property
    def receipt_dir(self) -> Path:
        """Directory holding the reprinted receipt PDFs."""
        return self.export_dir / RECEIPT_DIRECTORY

    def attach_user(self, user_id: int | None, role: str = "") -> None:
        """Remember the signed-in user so every action is audited."""
        self.user_id = user_id
        self.role = (role or "").upper()

    def _require_state(self) -> HistoryState:
        """Return the typed state or fail loudly when it was never attached."""
        if not isinstance(self.state, HistoryState):
            raise ValueError("State laporan belum siap digunakan.")
        return self.state

    # -- reference data ------------------------------------------------------
    def load_reference_data(self) -> None:
        """Load the partner / material dropdowns and the image base URL."""
        state = self._require_state()
        partners, materials, base_image_url = self._read(
            self._query_reference_data
        )
        state.set_reference_options(
            [ChoiceOption(value=item.id, label=self._partner_label(item))
             for item in partners],
            [ChoiceOption(value=item.id, label=self._material_label(item))
             for item in materials],
        )
        state.base_image_url = base_image_url or self._settings.base_image_url

    @staticmethod
    def _partner_label(partner: Partner) -> str:
        """``KODE - Nama`` label of a partner dropdown entry."""
        return f"{partner.code} - {partner.name}" if partner.code else partner.name

    @staticmethod
    def _material_label(material: Material) -> str:
        """``KODE - Nama`` label of a material dropdown entry."""
        return (
            f"{material.code} - {material.name}"
            if material.code
            else material.name
        )

    @staticmethod
    def _query_reference_data(
        session: Session,
    ) -> tuple[list[Partner], list[Material], str]:
        """Read the filter reference data from the database."""
        partners = list(session.scalars(select(Partner).order_by(Partner.name)))
        materials = list(
            session.scalars(select(Material).order_by(Material.name))
        )
        config = session.scalars(
            select(ScaleConfig).order_by(ScaleConfig.id)
        ).first()
        return partners, materials, config.base_image_url if config else ""

    # -- filters -------------------------------------------------------------
    def build_filter(self) -> TicketFilter:
        """Validate the filter form held by the state.

        Raises ``ValueError`` with an Indonesian message when a date, a
        dropdown key, or the status is invalid (``01-python-style.md``).
        """
        state = self._require_state()
        status = (state.status_filter or "").strip().upper()
        if status and status not in STATUS_LABELS:
            raise ValueError("Status tiket tidak dikenal.")
        return TicketFilter(
            date_from=parse_date_text(state.date_from_text, "Tanggal awal"),
            date_to=parse_date_text(state.date_to_text, "Tanggal akhir"),
            plate_number=normalise_plate_filter(state.plate_text),
            status=status,
            partner_id=parse_optional_int(state.partner_key, "Relasi"),
            material_id=parse_optional_int(state.material_key, "Material"),
        )

    # -- queries -------------------------------------------------------------
    @staticmethod
    def _statement(filters: TicketFilter) -> Select[tuple[WeighingTicket]]:
        """Build the ``select()`` of the history table (newest ticket first)."""
        moment = func.coalesce(
            WeighingTicket.time_2,
            WeighingTicket.time_1,
            WeighingTicket.created_at,
        )
        conditions = []
        start, end = build_date_bounds(filters)
        if start is not None:
            conditions.append(moment >= start)
        if end is not None:
            conditions.append(moment < end)
        if filters.plate_number:
            conditions.append(
                WeighingTicket.plate_number.like(f"%{filters.plate_number}%")
            )
        if filters.status:
            conditions.append(WeighingTicket.status == filters.status)
        if filters.partner_id is not None:
            conditions.append(WeighingTicket.partner_id == filters.partner_id)
        if filters.material_id is not None:
            conditions.append(
                WeighingTicket.material_id == filters.material_id
            )
        statement = select(WeighingTicket).order_by(
            moment.desc(), WeighingTicket.id.desc()
        )
        if conditions:
            statement = statement.where(*conditions)
        return statement

    def _fetch_rows(
        self,
        session: Session,
        filters: TicketFilter,
        limit: int | None = None,
    ) -> tuple[list[TicketRow], bool]:
        """Fetch the history rows (plus a ``truncated`` flag)."""
        statement = self._statement(filters)
        if limit is not None:
            statement = statement.limit(limit + 1)
        tickets = list(session.scalars(statement).unique())
        truncated = limit is not None and len(tickets) > limit
        if truncated:
            tickets = tickets[:limit]
        return [build_ticket_row(ticket) for ticket in tickets], truncated

    @staticmethod
    def _operator_names(
        session: Session,
        ticket: WeighingTicket,
    ) -> tuple[str, str]:
        """Resolve the Timbang 1 / Timbang 2 operator full names."""
        ids = {
            operator_id
            for operator_id in (ticket.operator_in_id, ticket.operator_out_id)
            if operator_id is not None
        }
        if not ids:
            return "", ""
        rows = session.execute(
            select(User.id, User.full_name).where(User.id.in_(ids))
        ).all()
        names = {row[0]: row[1] for row in rows}
        return (
            names.get(ticket.operator_in_id, ""),
            names.get(ticket.operator_out_id, ""),
        )

    def _load_ticket_view(self, ticket_id: int) -> tuple[TicketRow, ReceiptData]:
        """Load one ticket and build its row plus its printable receipt."""

        def operation(session: Session) -> tuple[TicketRow, ReceiptData]:
            ticket = session.get(WeighingTicket, ticket_id)
            if ticket is None:
                raise DataNotFoundError(
                    "Tiket tidak ditemukan atau sudah dihapus."
                )
            row = build_ticket_row(ticket)
            operator_in, operator_out = self._operator_names(session, ticket)
            receipt = replace(
                build_receipt(
                    ticket, self.now, company_name=self.company_name
                ),
                operator_in=operator_in,
                operator_out=operator_out,
            )
            return row, receipt

        return self._read(operation)

    # -- refresh -------------------------------------------------------------
    def refresh_tickets(self) -> bool:
        """Reload the history table using the filters held by the state."""
        state = self._require_state()
        try:
            filters = self.build_filter()
            rows, truncated = self._read(
                lambda session: self._fetch_rows(
                    session, filters, state.row_limit
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Riwayat tiket gagal dimuat: %s", exc)
            state.show_error(str(exc))
            return False
        state.set_tickets(rows, truncated=truncated)
        return True

    def refresh_recap(self) -> bool:
        """Recompute the recap report of the finished (``CLOSED``) tickets."""
        state = self._require_state()
        try:
            filters = replace(self.build_filter(), status=STATUS_CLOSED)
            rows, _ = self._read(
                lambda session: self._fetch_rows(session, filters, None)
            )
            summary = build_recap_summary(
                rows,
                state.group_by,
                period_label=describe_filter(filters, state),
                generated_at=self.now,
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Rekapitulasi gagal dihitung: %s", exc)
            state.show_error(str(exc))
            return False
        state.set_recap(summary)
        return True

    def refresh(self) -> bool:
        """Load the reference dropdowns, the history table, and the recap."""
        state = self._require_state()
        state.begin_busy()
        try:
            self.load_reference_data()
            loaded = self.refresh_tickets()
            recap_ready = self.refresh_recap()
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Data laporan gagal dimuat: %s", exc)
            state.show_error(str(exc))
            return False
        finally:
            state.finish_busy()
        return loaded and recap_ready

    # -- UI driven commands --------------------------------------------------
    def select_ticket(self, ticket_id: int | None) -> bool:
        """Select a history row (``None`` clears the selection)."""
        state = self._require_state()
        if not state.select_ticket(ticket_id):
            state.show_error("Tiket yang dipilih tidak ada pada daftar.")
            return False
        state.clear_messages()
        return True

    def switch_tab(self, tab: str) -> bool:
        """Activate the *Riwayat Tiket* or the *Rekapitulasi* tab."""
        state = self._require_state()
        try:
            state.switch_tab(tab)
        except ValueError as exc:
            state.show_error(str(exc))
            return False
        state.clear_messages()
        return True

    def change_group(self, group_by: str) -> bool:
        """Change the recap grouping and recompute the report."""
        state = self._require_state()
        if group_by not in GROUP_LABELS:
            state.show_error("Pengelompokan rekapitulasi tidak dikenal.")
            return False
        if group_by == state.group_by and state.recap is not None:
            return True
        state.group_by = group_by
        return self.refresh_recap()

    def reset_filters(self) -> bool:
        """Clear the filter form and reload both tabs."""
        state = self._require_state()
        state.reset_filters()
        tickets_ready = self.refresh_tickets()
        recap_ready = self.refresh_recap()
        return tickets_ready and recap_ready

    @staticmethod
    def _target_ticket_id(
        state: HistoryState,
        ticket_id: int | None,
    ) -> int:
        """Return the explicit or the selected ticket id."""
        target = (
            ticket_id if ticket_id is not None else state.selected_ticket_id
        )
        if target is None:
            raise ValueError(
                "Pilih tiket pada tabel riwayat terlebih dahulu."
            )
        return int(target)

    def preview_photo(
        self,
        ticket_id: int | None = None,
        kind: str = PHOTO_KIND_DO,
    ) -> PhotoPreview | None:
        """Resolve the surat jalan / CCTV snapshot of a ticket for preview."""
        state = self._require_state()
        state.clear_messages()
        if kind not in PHOTO_KINDS:
            state.show_error("Jenis foto tidak dikenal.")
            return None
        try:
            target = self._target_ticket_id(state, ticket_id)
            row, _ = self._load_ticket_view(target)
            relative_path = row.photo_path(kind)
            if not relative_path:
                label = PHOTO_KIND_LABELS.get(kind, "Foto")
                raise ValueError(f"{label} tidak tersedia untuk tiket ini.")
            base_image_url = (
                state.base_image_url or self._settings.base_image_url
            )
            source, is_remote = resolve_photo_source(
                relative_path, base_image_url
            )
            exists = True if is_remote else Path(source).is_file()
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Pratinjau foto gagal dibuka: %s", exc)
            state.show_error(str(exc))
            return None
        preview = PhotoPreview(
            ticket_no=row.ticket_no,
            kind=kind,
            label=PHOTO_KIND_LABELS.get(kind, kind),
            relative_path=relative_path,
            source=source,
            is_remote=is_remote,
            exists=exists,
        )
        state.open_photo_preview(preview)
        if preview.is_missing:
            state.show_error(
                "Berkas foto tidak ditemukan pada folder gambar bersama."
            )
        return preview

    def reprint_receipt(self, ticket_id: int | None = None) -> Path | None:
        """Write the PDF receipt of a ticket and return the written path."""
        state = self._require_state()
        state.clear_messages()
        try:
            target = self._target_ticket_id(state, ticket_id)
            _, receipt = self._load_ticket_view(target)
            file_name = build_export_file_name(
                receipt.document_name,
                RECEIPT_FILE_SUFFIX.lstrip("."),
                self.now,
            )
            written = write_receipt_pdf(receipt, self.receipt_dir / file_name)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Struk tiket gagal dicetak: %s", exc)
            state.show_error(str(exc))
            return None
        self._record_audit(
            AUDIT_ACTION_PRINT,
            target,
            f"Cetak ulang struk {receipt.ticket_no}",
        )
        state.show_success(
            f"Struk {receipt.ticket_no} tersimpan di {written}."
        )
        return written

    def export_recap(self, export_format: str = EXPORT_XLSX) -> Path | None:
        """Export the recap report as ``.xlsx`` or ``.pdf``."""
        state = self._require_state()
        state.clear_messages()
        summary = state.recap
        if summary is None or summary.is_empty:
            state.show_error(
                "Rekapitulasi belum tersedia. Muat data terlebih dahulu."
            )
            return None
        chosen = (export_format or EXPORT_XLSX).strip().lower()
        if chosen not in EXPORT_FORMAT_LABELS:
            state.show_error("Format ekspor tidak dikenal.")
            return None
        extension = EXPORT_PDF if chosen == EXPORT_PDF else EXPORT_XLSX
        destination = self.export_dir / build_export_file_name(
            REPORT_FILE_PREFIX, extension, self.now
        )
        try:
            if extension == EXPORT_PDF:
                written = write_recap_pdf(
                    summary,
                    destination,
                    title=REPORT_TITLE,
                    filter_label=summary.period_label,
                    generated_at=summary.generated_at,
                )
            else:
                written = write_recap_xlsx(
                    summary,
                    destination,
                    title=REPORT_TITLE,
                    filter_label=summary.period_label,
                    generated_at=summary.generated_at,
                )
        except ReportError as exc:
            logger.warning("Rekapitulasi gagal diekspor: %s", exc)
            state.show_error(str(exc))
            return None
        self._record_audit(
            AUDIT_ACTION_EXPORT,
            None,
            f"Ekspor rekapitulasi {extension.upper()} "
            f"({summary.ticket_count} tiket)",
        )
        state.show_success(
            f"Rekapitulasi berhasil diekspor ke {written}.",
            export_path=str(written),
        )
        return written

    def _record_audit(
        self,
        action: str,
        target_id: int | None,
        details: str,
    ) -> None:
        """Append an ``AuditLog`` entry; auditing never blocks the action."""
        user_id = self.user_id

        def operation(session: Session) -> None:
            session.add(
                AuditLog(
                    user_id=user_id,
                    action=action,
                    target_table=AUDIT_TARGET_TABLE,
                    target_id=target_id,
                    details=details,
                )
            )

        try:
            self._mutate(operation)
        except Exception:  # noqa: BLE001 - audit must never break the UI
            logger.exception("Audit log %s gagal ditulis", action)
