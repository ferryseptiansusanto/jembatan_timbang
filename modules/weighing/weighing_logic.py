"""Business rules of the two stage weighing screen (Task T3.2.1 + T3.3.1).

The Logic layer is 100% headless: it imports ``sqlalchemy`` and ``models`` but
never ``flet``, so every rule is tested with ``pytest`` without a GUI window
(``.cline/rules/02-architecture-mvvc.md``).

Scope (``20-1-app-blueprint.md`` + ``20-2-weighbridge-domain.md``):

* :meth:`WeighingLogic.load_reference_data` - ``Relasi`` / ``Material`` choices,
  the ``zero_band_kg`` and the two layer tolerance of ``scale_configs``,
* :meth:`WeighingLogic.refresh_open_tickets` - the ``OPEN`` queue of Timbang 2,
* :meth:`WeighingLogic.register_stage_1` - validate the stable reading, reject a
  second ``OPEN`` ticket for the same plate and issue ``WB-YYYYMMDD-XXXX``,
* :meth:`WeighingLogic.close_stage_2` - derive Bruto/Tara/Netto (``Decimal``),
  detect ``IN``/``OUT``, compute the Surat Jalan variance and close the ticket;
  a netto that does not exceed ``min_net_weight_kg + margin_error`` is blocked
  and handed to the ``Zero-Net`` / Supervisor PIN decision (Task T3.3.1),
* :meth:`WeighingLogic.void_ticket` - cancel a ticket with a mandatory reason and
  a Supervisor PIN, recorded in ``AuditLog`` (Task T3.3.1).

Every weight is a :class:`decimal.Decimal` quantised to ``0.01`` kg; a
``ValueError`` with an Indonesian message is raised for a rejected rule and
translated into ``state.error_message`` by :meth:`BaseLogic._mutate`.
"""

from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from core import security
from core.base_logic import BaseLogic
from core.shell_state import format_weight_kg
from hardware.plugins.base import PLUGIN_CONFIG_KEYS
from hardware.plugins.camera_spec import CAMERA_ROLES, CameraSpec, camera_specs
from models.auth import User, UserRole
from models.master import (
    Camera,
    Material,
    Partner,
    ScaleConfig,
    Vehicle,
    normalize_plate_number,
)
from models.transaction import (
    MAX_DAILY_TICKET_SEQUENCE,
    MAX_DO_NUMBER_LENGTH,
    MAX_DRIVER_NAME_LENGTH,
    MAX_RELATIVE_PATH_LENGTH,
    MAX_VOID_REASON_LENGTH,
    TICKET_NO_PREFIX,
    AuditLog,
    FlowType,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketPhoto,
    TicketStatus,
    WeighingTicket,
    build_ticket_no,
)
from modules.weighing.weighing_state import (
    FIELD_DO_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    FLOW_IN,
    FLOW_OUT,
    FLOW_ZERO_NET,
    PHOTO_EXTENSIONS,
    STAGE_IN,
    STAGE_OUT,
    WEIGHT_QUANTUM,
    ZERO_WEIGHT,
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

logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_CLOSE_TICKET",
    "ACTION_CREATE_TICKET",
    "ACTION_OVERRIDE_TICKET",
    "ACTION_VOID_TICKET",
    "ACTION_ZERO_NET_TICKET",
    "ALLOWED_PHOTO_EXTENSIONS",
    "AUDIT_TARGET_TABLE",
    "MAX_PHOTO_BYTES",
    "MAX_SUPPLIER_WEIGHT_KG",
    "OPEN_TICKET_LIMIT",
    "SUCCESS_PHOTO_STORED",
    "TARE_WARNING_PERCENT",
    "WeighingLogic",
    "build_photo_file_name",
    "build_stage_1_values",
    "build_tare_warning",
    "build_threshold",
    "build_threshold_message",
    "calculate_margin_error_kg",
    "calculate_valid_threshold_kg",
    "compute_preview",
    "detect_flow_type",
    "format_ticket_time",
    "normalize_optional_text",
    "normalize_void_reason",
    "parse_choice_id",
    "quantize_weight",
]

# --- Audit trail -------------------------------------------------------------
ACTION_CREATE_TICKET: Final = "CREATE_WEIGHING_TICKET"
ACTION_CLOSE_TICKET: Final = "CLOSE_WEIGHING_TICKET"
ACTION_OVERRIDE_TICKET: Final = "OVERRIDE_WEIGHING_TICKET"
ACTION_ZERO_NET_TICKET: Final = "ZERO_NET_WEIGHING_TICKET"
ACTION_VOID_TICKET: Final = "VOID_WEIGHING_TICKET"
AUDIT_TARGET_TABLE: Final = "weighing_tickets"

# --- Limits ------------------------------------------------------------------
OPEN_TICKET_LIMIT: Final = 50
MAX_SUPPLIER_WEIGHT_KG: Final = Decimal("1000000.00")
TARE_WARNING_PERCENT: Final = Decimal("10.00")
LOAD_CELL_PERCENT_BASE: Final = Decimal("100")
EMPTY_THRESHOLD_TEXT: Final = "belum diatur"

# --- Indonesian messages -----------------------------------------------------
ERROR_STATE_NOT_READY: Final = "State modul Penimbangan belum siap."
ERROR_SCALE_DISCONNECTED: Final = (
    "Indikator timbangan belum terhubung. Periksa kabel dan port serial."
)
ERROR_WEIGHT_EMPTY: Final = "Belum ada pembacaan berat dari indikator timbangan."
ERROR_WEIGHT_UNSTABLE: Final = (
    "Berat belum stabil. Tunggu indikator menampilkan tanda stabil (ST) "
    "sebelum menyimpan."
)
ERROR_WEIGHT_ZERO: Final = (
    "Berat kendaraan terbaca nol. Pastikan kendaraan sudah berada di atas "
    "platform timbangan."
)
ERROR_ZERO_RETURN: Final = (
    "Platform belum kembali nol. Turunkan kendaraan terlebih dahulu sebelum "
    "memulai tiket baru."
)
ERROR_DUPLICATE_OPEN: Final = (
    "Nomor polisi {plate} masih memiliki tiket OPEN ({ticket_no}). "
    "Selesaikan Timbang 2 terlebih dahulu."
)
ERROR_ROW_NOT_FOUND: Final = (
    "Tiket yang dipilih sudah tidak ada. Muat ulang daftar antrean."
)
ERROR_TICKET_NOT_OPEN: Final = (
    "Tiket yang dipilih tidak berstatus OPEN. Muat ulang daftar antrean."
)
ERROR_TICKET_WITHOUT_WEIGHT: Final = (
    "Tiket tidak memiliki berat Timbang 1 sehingga tidak dapat ditutup."
)
ERROR_TICKET_REQUIRED: Final = (
    "Pilih tiket OPEN yang akan ditimbang keluar terlebih dahulu."
)
ERROR_PARTNER_MISSING: Final = "Relasi yang dipilih tidak ditemukan."
ERROR_MATERIAL_MISSING: Final = "Material yang dipilih tidak ditemukan."
ERROR_INVALID_CHOICE: Final = "{label} yang dipilih tidak valid."
ERROR_REQUIRED: Final = "{label} wajib diisi."
ERROR_TOO_LONG: Final = "{label} maksimal {length} karakter."
ERROR_PHOTO_TOO_LONG: Final = (
    "Nama berkas foto Surat Jalan terlalu panjang (maksimal {length} karakter)."
)
ERROR_DAILY_LIMIT: Final = (
    "Nomor tiket harian sudah mencapai batas {limit}. Hubungi Admin."
)
ERROR_PHOTO_SOURCE_MISSING: Final = (
    "Berkas foto '{name}' tidak ditemukan. Pilih ulang foto Surat Jalan."
)
ERROR_PHOTO_EXTENSION: Final = (
    "Format foto '{name}' tidak didukung. Gunakan salah satu dari: {extensions}."
)
ERROR_PHOTO_EMPTY: Final = "Berkas foto '{name}' kosong. Pilih berkas lain."
ERROR_PHOTO_TOO_LARGE: Final = (
    "Ukuran foto '{name}' melebihi batas {megabytes} MB. Perkecil foto dulu."
)
ERROR_STORAGE_NOT_CONFIGURED: Final = (
    "Folder penyimpanan foto (BASE_IMAGE_URL) belum diatur. Hubungi Admin "
    "melalui menu Settings."
)
ERROR_PHOTO_STORAGE: Final = (
    "Foto Surat Jalan gagal disalin ke folder penyimpanan. Periksa folder "
    "BASE_IMAGE_URL dan hak aksesnya."
)

# --- Toleransi 2 lapis, Zero-Net/Override, dan VOID (Task T3.3.1) ------------
ERROR_THRESHOLD_BLOCKED: Final = (
    "Netto {netto} belum melewati ambang batas valid {threshold} (minimal "
    "muatan {min_net} + margin error load cell {margin}). Pilih 'Tutup sebagai "
    "Batal Muat (Zero-Net)' atau minta PIN Supervisor untuk override."
)
ERROR_PIN_REQUIRED: Final = (
    "PIN Supervisor wajib diisi untuk mengotorisasi tindakan ini."
)
ERROR_PIN_FORMAT: Final = "PIN Supervisor harus berupa {length} digit angka."
ERROR_PIN_INVALID: Final = (
    "PIN Supervisor tidak dikenali. Pastikan PIN milik akun Supervisor atau "
    "Admin yang masih aktif."
)
ERROR_VOID_REASON_REQUIRED: Final = "Alasan pembatalan tiket wajib diisi."
ERROR_VOID_REASON_TOO_LONG: Final = (
    "Alasan pembatalan maksimal {length} karakter."
)
ERROR_TICKET_IMMUTABLE: Final = (
    "Tiket CLOSED bersifat tetap dan beratnya tidak dapat diubah. Gunakan "
    "pembatalan (VOID) bila terjadi kesalahan."
)
ERROR_TICKET_VOID: Final = (
    "Tiket sudah berstatus VOID sehingga tidak dapat diproses lagi."
)
ERROR_THRESHOLD_NOT_CONFIGURED: Final = (
    "Netto tiket ini {netto}. Ambang batas toleransi (minimal muatan dan "
    "margin error load cell) belum diatur di menu Settings. Pilih 'Tutup "
    "sebagai Batal Muat (Zero-Net)' atau minta PIN Supervisor untuk override."
)
ERROR_ZERO_NET_NOT_REQUIRED: Final = (
    "Netto {netto} sudah melewati ambang batas valid {threshold}, sehingga "
    "tiket harus ditutup sebagai transaksi normal."
)

SUCCESS_ZERO_NET: Final = (
    "Tiket {ticket_no} ditutup sebagai Batal Muat (Zero-Net). Netto 0,00 kg "
    "dan tidak dihitung ke akumulasi tonase."
)
SUCCESS_OVERRIDE: Final = (
    "Tiket {ticket_no} ditutup (CLOSED) dengan override {supervisor}. Netto "
    "{netto}, arah {flow}."
)
SUCCESS_VOID: Final = (
    "Tiket {ticket_no} dibatalkan (VOID). Alasan: {reason}."
)

SUCCESS_STAGE_1: Final = (
    "Tiket {ticket_no} dibuat (OPEN) dengan berat Timbang 1 {weight}."
)
SUCCESS_STAGE_2: Final = (
    "Tiket {ticket_no} ditutup (CLOSED). Netto {netto}, arah {flow}."
)
SUCCESS_PHOTO_STORED: Final = (
    "Foto Surat Jalan '{name}' tersimpan sebagai {path}."
)

# --- Surat Jalan photo storage (``20-1-app-blueprint.md``) -------------------
PHOTO_NAME_PREFIX: Final = "SJ"
ALLOWED_PHOTO_EXTENSIONS: Final = PHOTO_EXTENSIONS
MAX_PHOTO_BYTES: Final = 8 * 1024 * 1024
MEGABYTE: Final = 1024 * 1024
_PLATE_SAFE_PATTERN: Final = re.compile(r"[^A-Z0-9]")

# --- Hardware plugin bridge (Task T4.1.1, ``20-3``) --------------------------
# ``scale_configs`` columns read by ``HardwarePluginManager.apply_config()``;
# the tuple is derived from the plugin contract so the two layers never drift.
PLUGIN_CONFIG_COLUMNS: Final[tuple[str, ...]] = tuple(
    column for columns in PLUGIN_CONFIG_KEYS.values() for column in columns
)
PLUGIN_FLAG_COLUMNS: Final[frozenset[str]] = frozenset(
    {"cctv_enabled", "gate_enabled", "rfid_anpr_enabled"}
)
ERROR_SNAPSHOT_TICKET_REQUIRED: Final = (
    "Snapshot CCTV tidak dapat disimpan karena nomor tiket kosong."
)
ERROR_SNAPSHOT_PATH_REQUIRED: Final = (
    "Snapshot CCTV tidak dapat disimpan karena path berkas kosong."
)
ERROR_SNAPSHOT_PATH_TOO_LONG: Final = (
    "Path snapshot CCTV terlalu panjang (maksimal {length} karakter)."
)
ERROR_SNAPSHOT_STAGE: Final = "Tahap penimbangan '{stage}' tidak dikenal."
ERROR_SNAPSHOT_ROLE: Final = "Peran foto kamera '{role}' tidak dikenal."


# =============================================================================
# Pure validation helpers (imported by the Logic layer and by the tests)
# =============================================================================
def _as_decimal(value: Any) -> Decimal | None:
    """Return ``value`` as :class:`Decimal` (``None`` stays ``None``)."""
    if value is None:
        return None
    return Decimal(str(value))


def quantize_weight(value: Decimal) -> Decimal:
    """Round ``value`` to the two decimal kilogram quantum."""
    return Decimal(value).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)


def normalize_optional_text(
    raw_value: str | None,
    label: str,
    *,
    max_length: int,
) -> str | None:
    """Return the collapsed optional text, or ``None`` when it is empty."""
    text = " ".join((raw_value or "").split())
    if not text:
        return None
    if len(text) > max_length:
        raise ValueError(ERROR_TOO_LONG.format(label=label, length=max_length))
    return text


def parse_choice_id(raw_value: str | None, label: str) -> int | None:
    """Parse a dropdown value into a primary key (empty stays ``None``)."""
    text = (raw_value or "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise ValueError(ERROR_INVALID_CHOICE.format(label=label))
    return int(text)


def build_stage_1_values(payload: Mapping[str, str]) -> dict[str, Any]:
    """Validate the Timbang 1 form and return the ``WeighingTicket`` values."""
    supplier_weight = None
    raw_supplier = (payload.get(FIELD_SUPPLIER_WEIGHT) or "").strip()
    if raw_supplier:
        supplier_weight = parse_weight_text(raw_supplier, "Berat Surat Jalan")
        if supplier_weight <= ZERO_WEIGHT:
            raise ValueError("Berat Surat Jalan harus lebih besar dari nol.")
        if supplier_weight > MAX_SUPPLIER_WEIGHT_KG:
            raise ValueError("Berat Surat Jalan melebihi batas wajar.")
    return {
        "plate_number": normalize_plate_number(payload.get(FIELD_PLATE_NUMBER)),
        "driver_name": normalize_optional_text(
            payload.get(FIELD_DRIVER_NAME),
            "Nama pengemudi",
            max_length=MAX_DRIVER_NAME_LENGTH,
        ),
        "partner_id": parse_choice_id(payload.get(FIELD_PARTNER_ID), "Relasi"),
        "material_id": parse_choice_id(
            payload.get(FIELD_MATERIAL_ID), "Material"
        ),
        "do_number": normalize_optional_text(
            payload.get(FIELD_DO_NUMBER),
            "Nomor Surat Jalan",
            max_length=MAX_DO_NUMBER_LENGTH,
        ),
        "supplier_weight": supplier_weight,
    }


def detect_flow_type(weight_1_kg: Decimal, weight_2_kg: Decimal) -> str:
    """Return ``IN`` (bongkar), ``OUT`` (muat) or ``ZERO_NET`` when equal."""
    first = quantize_weight(weight_1_kg)
    second = quantize_weight(weight_2_kg)
    if first > second:
        return FLOW_IN
    if second > first:
        return FLOW_OUT
    return FLOW_ZERO_NET


def compute_preview(
    weight_1_kg: Decimal,
    weight_2_kg: Decimal,
    supplier_weight_kg: Decimal | None = None,
) -> WeightPreview:
    """Derive Bruto, Tara, Netto, direction and Surat Jalan variance.

    ``20-2-weighbridge-domain.md``: ``gross_weight = max(weight_1, weight_2)``,
    ``tare_weight = min(...)``, ``net_weight = gross - tare`` and
    ``weight_variance = net - supplier_weight`` (negative means susut).
    """
    first = quantize_weight(weight_1_kg)
    second = quantize_weight(weight_2_kg)
    gross_kg = max(first, second)
    tare_kg = min(first, second)
    net_kg = quantize_weight(gross_kg - tare_kg)
    supplier = None if supplier_weight_kg is None else quantize_weight(
        supplier_weight_kg
    )
    variance = None if supplier is None else quantize_weight(net_kg - supplier)
    return WeightPreview(
        gross_kg=gross_kg,
        tare_kg=tare_kg,
        net_kg=net_kg,
        flow_type=detect_flow_type(first, second),
        supplier_weight_kg=supplier,
        weight_variance_kg=variance,
    )


def build_tare_warning(
    tare_kg: Decimal,
    standard_tare_kg: Decimal | None,
    plate_number: str,
) -> str:
    """Return a soft warning when the empty weight deviates from the master."""
    if standard_tare_kg is None or standard_tare_kg <= ZERO_WEIGHT:
        return ""
    deviation = (
        abs(tare_kg - standard_tare_kg) / standard_tare_kg * Decimal("100")
    )
    deviation = deviation.quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)
    if deviation <= TARE_WARNING_PERCENT:
        return ""
    return (
        f"Berat kosong {plate_number} ({format_weight(tare_kg)}) menyimpang "
        f"{format_weight_kg(deviation)}% dari tara standar "
        f"({format_weight(standard_tare_kg)}). Periksa kembali kendaraan."
    )


def format_ticket_time(moment: datetime | None) -> str:
    """Render a ticket timestamp as ``08/12/2026 09:15`` in local time."""
    if moment is None:
        return "-"
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%d/%m/%Y %H:%M")


def calculate_margin_error_kg(
    loadcell_count: int | None,
    loadcell_capacity_kg: Decimal | None,
    loadcell_error_percent: Decimal | None,
) -> Decimal:
    """Return the load cell margin error in kg (second tolerance layer).

    ``20-2-weighbridge-domain.md``:
    ``count * capacity * (error_percent / 100)``. A missing or zero
    configuration yields ``0.00`` so the rule degrades to the minimal load only.
    """
    count = int(loadcell_count or 0)
    capacity = _as_decimal(loadcell_capacity_kg) or ZERO_WEIGHT
    percent = _as_decimal(loadcell_error_percent) or ZERO_WEIGHT
    if count <= 0 or capacity <= ZERO_WEIGHT or percent <= ZERO_WEIGHT:
        return ZERO_WEIGHT
    margin = Decimal(count) * capacity * (percent / LOAD_CELL_PERCENT_BASE)
    return quantize_weight(margin)


def calculate_valid_threshold_kg(
    min_net_weight_kg: Decimal | None,
    margin_error_kg: Decimal | None,
) -> Decimal:
    """Return ``min_net_weight_kg + margin_error_kg`` (smallest valid Netto)."""
    minimum = _as_decimal(min_net_weight_kg) or ZERO_WEIGHT
    margin = _as_decimal(margin_error_kg) or ZERO_WEIGHT
    return quantize_weight(max(minimum, ZERO_WEIGHT) + max(margin, ZERO_WEIGHT))


def build_threshold(
    min_net_weight_kg: Decimal | None,
    loadcell_count: int | None,
    loadcell_capacity_kg: Decimal | None,
    loadcell_error_percent: Decimal | None,
) -> WeightThreshold:
    """Combine both tolerance layers of ``scale_configs`` into one value."""
    margin = calculate_margin_error_kg(
        loadcell_count,
        loadcell_capacity_kg,
        loadcell_error_percent,
    )
    return WeightThreshold(
        min_net_weight_kg=quantize_weight(
            _as_decimal(min_net_weight_kg) or ZERO_WEIGHT
        ),
        margin_error_kg=margin,
        threshold_kg=calculate_valid_threshold_kg(min_net_weight_kg, margin),
    )


def build_threshold_message(
    preview: WeightPreview,
    threshold: WeightThreshold,
) -> str:
    """Explain why ``preview`` did not exceed the two layer tolerance."""
    return ERROR_THRESHOLD_BLOCKED.format(
        netto=preview.net_display,
        threshold=threshold.threshold_display,
        min_net=threshold.min_net_display,
        margin=threshold.margin_display,
    )


def normalize_void_reason(raw_reason: str | None) -> str:
    """Return the collapsed ``VOID`` reason or raise an Indonesian error."""
    reason = " ".join((raw_reason or "").split())
    if not reason:
        raise ValueError(ERROR_VOID_REASON_REQUIRED)
    if len(reason) > MAX_VOID_REASON_LENGTH:
        raise ValueError(
            ERROR_VOID_REASON_TOO_LONG.format(length=MAX_VOID_REASON_LENGTH)
        )
    return reason


def build_photo_file_name(
    moment: datetime,
    plate_number: str | None,
    suffix: str,
) -> str:
    """Build the stored name of a Surat Jalan photo, e.g. ``SJ-...-B1234XY.jpg``.

    The name carries the capture clock and the normalised plate number so an
    operator can recognise the file inside ``BASE_IMAGE_URL`` without opening the
    database (``20-1-app-blueprint.md``).
    """
    extension = suffix if suffix.startswith(".") else f".{suffix}"
    parts = [PHOTO_NAME_PREFIX, moment.strftime("%Y%m%d-%H%M%S")]
    safe_plate = _PLATE_SAFE_PATTERN.sub("", (plate_number or "").upper())
    if safe_plate:
        parts.append(safe_plate)
    return "-".join(parts) + extension.lower()


def _utc_now() -> datetime:
    """Return the current UTC time (injectable through ``clock``)."""
    return datetime.now(UTC)


def _insert_audit(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    details: str,
    target_id: int | None,
) -> None:
    """Append one ``AuditLog`` row to the running transaction."""
    if user_id is None:
        logger.info("Audit %s dilewati: pengguna belum diketahui.", action)
        return
    session.add(
        AuditLog(
            user_id=user_id,
            action=action,
            target_table=AUDIT_TARGET_TABLE,
            target_id=target_id,
            details=details,
        )
    )


# =============================================================================
# Logic layer
# =============================================================================
class WeighingLogic(BaseLogic):
    """Business rules of the Timbang 1 -> OPEN / Timbang 2 -> CLOSED cycle."""

    def __init__(
        self,
        state: WeighingState | None = None,
        session: Session | None = None,
        *,
        user_id: int | None = None,
        role: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(state, session)
        self.user_id = user_id
        self.role = role
        self.clock = clock if clock is not None else _utc_now

    # ------------------------------------------------------------------
    # Session identity
    # ------------------------------------------------------------------
    def apply_session(
        self,
        user_id: int | None,
        role: str | None = None,
    ) -> None:
        """Update the signed in identity used in ``operator_in_id``."""
        self.user_id = user_id
        if role is not None:
            self.role = role

    def now(self) -> datetime:
        """Return the transaction timestamp (UTC, injected in tests)."""
        moment = self.clock()
        if moment.tzinfo is None:
            return moment.replace(tzinfo=UTC)
        return moment

    def _require_state(self) -> WeighingState:
        """Return the injected state or fail with a clear message."""
        if self.state is None:
            raise ValueError(ERROR_STATE_NOT_READY)
        return self.state

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------
    def load_reference_data(self) -> None:
        """Reload the dropdown choices, ``zero_band_kg`` and the tolerance."""
        state = self._require_state()
        partners, materials, zero_band, threshold = self._read(
            self._select_reference
        )
        state.set_options(partners, materials)
        state.apply_scale_config(zero_band)
        state.apply_threshold(threshold)

    @classmethod
    def _select_reference(
        cls,
        session: Session,
    ) -> tuple[
        list[ChoiceOption],
        list[ChoiceOption],
        Decimal | None,
        WeightThreshold | None,
    ]:
        """Read ``partners``, ``materials`` and the single ``scale_configs``."""
        partners = [
            ChoiceOption(value=row.id, label=f"{row.code} - {row.name}")
            for row in session.scalars(select(Partner).order_by(Partner.name))
        ]
        materials = [
            ChoiceOption(value=row.id, label=f"{row.code} - {row.name}")
            for row in session.scalars(select(Material).order_by(Material.name))
        ]
        config = cls._select_config(session)
        zero_band = None if config is None else _as_decimal(config.zero_band_kg)
        return partners, materials, zero_band, cls._threshold_from_config(config)

    @staticmethod
    def _select_config(session: Session) -> ScaleConfig | None:
        """Return the single ``scale_configs`` row, when configured."""
        return session.scalars(
            select(ScaleConfig).order_by(ScaleConfig.id).limit(1)
        ).first()

    @staticmethod
    def _threshold_from_config(config: ScaleConfig | None) -> WeightThreshold | None:
        """Build the two layer tolerance of ``config`` (``None`` when unset)."""
        if config is None:
            return None
        return build_threshold(
            config.min_net_weight_kg,
            config.loadcell_count,
            config.loadcell_capacity_kg,
            config.loadcell_error_percent,
        )

    def refresh_open_tickets(self) -> None:
        """Reload the ``OPEN`` queue shown in the Timbang 2 stage."""
        state = self._require_state()
        rows = self._read(self._select_open_tickets)
        state.set_open_tickets(rows)

    @classmethod
    def _select_open_tickets(cls, session: Session) -> list[OpenTicketRow]:
        """Read the oldest ``OPEN`` tickets waiting for Timbang 2."""
        statement = (
            select(WeighingTicket)
            .where(WeighingTicket.status == TicketStatus.OPEN)
            .order_by(WeighingTicket.id)
            .limit(OPEN_TICKET_LIMIT)
        )
        return [cls._open_ticket_row(ticket) for ticket in session.scalars(statement)]

    @staticmethod
    def _open_ticket_row(ticket: WeighingTicket) -> OpenTicketRow:
        """Build the queue projection of one ``OPEN`` ticket."""
        partner = ticket.partner
        material = ticket.material
        return OpenTicketRow(
            ticket_id=ticket.id,
            ticket_no=ticket.ticket_no,
            plate_number=ticket.plate_number,
            weight_1_kg=_as_decimal(ticket.weight_1),
            time_1_display=format_ticket_time(ticket.time_1),
            partner_name=partner.name if partner is not None else "",
            material_name=material.name if material is not None else "",
            do_number=ticket.do_number or "",
            supplier_weight_kg=_as_decimal(ticket.supplier_weight),
        )

    # ------------------------------------------------------------------
    # Surat Jalan photo (``20-1-app-blueprint.md``)
    # ------------------------------------------------------------------
    def store_photo(
        self,
        source_path: str | Path | None,
        *,
        storage_root: str | Path | None = None,
    ) -> str | None:
        """Copy a picked Surat Jalan photo into the shared image folder.

        Only the relative path (``2026/12/SJ-20261208-091500-B1234XY.jpg``) is
        kept in the database, never the binary content, so the PostgreSQL server
        stays lean. ``storage_root`` defaults to ``scale_configs.base_image_url``
        and exists so the tests can use a temporary directory.
        """
        state = self._require_state()
        self._clear_messages()
        try:
            source = self._photo_source(source_path)
            root = self._photo_root(storage_root)
            relative_path, file_name = self._copy_photo(source, root, state)
        except ValueError as exc:
            self._set_error(str(exc))
            return None
        state.set_photo(relative_path, file_name)
        self._set_success(
            SUCCESS_PHOTO_STORED.format(name=file_name, path=relative_path)
        )
        return relative_path

    @staticmethod
    def _photo_source(source_path: str | Path | None) -> Path:
        """Validate the picked file and return it as a :class:`Path`."""
        raw = str(source_path or "").strip()
        if not raw:
            raise ValueError(ERROR_PHOTO_SOURCE_MISSING.format(name="(kosong)"))
        source = Path(raw)
        if not source.is_file():
            raise ValueError(ERROR_PHOTO_SOURCE_MISSING.format(name=source.name))
        if source.suffix.lower() not in ALLOWED_PHOTO_EXTENSIONS:
            raise ValueError(
                ERROR_PHOTO_EXTENSION.format(
                    name=source.name,
                    extensions=", ".join(ALLOWED_PHOTO_EXTENSIONS),
                )
            )
        size = source.stat().st_size
        if size <= 0:
            raise ValueError(ERROR_PHOTO_EMPTY.format(name=source.name))
        if size > MAX_PHOTO_BYTES:
            raise ValueError(
                ERROR_PHOTO_TOO_LARGE.format(
                    name=source.name,
                    megabytes=MAX_PHOTO_BYTES // MEGABYTE,
                )
            )
        return source

    def _photo_root(self, storage_root: str | Path | None) -> Path:
        """Return the configured image folder, or explain why it is unusable."""
        if storage_root is None:
            storage_root = self._read(self._select_base_image_url)
        raw = str(storage_root or "").strip()
        if not raw:
            raise ValueError(ERROR_STORAGE_NOT_CONFIGURED)
        return Path(raw)

    @staticmethod
    def _select_base_image_url(session: Session) -> str | None:
        """Read ``scale_configs.base_image_url`` of the single configuration."""
        config = session.scalars(
            select(ScaleConfig).order_by(ScaleConfig.id).limit(1)
        ).first()
        return None if config is None else config.base_image_url

    def _copy_photo(
        self,
        source: Path,
        root: Path,
        state: WeighingState,
    ) -> tuple[str, str]:
        """Copy ``source`` into ``root/YYYY/MM`` and return ``(relative, name)``."""
        moment = self.now()
        directory = root / moment.strftime("%Y") / moment.strftime("%m")
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("Folder foto tidak dapat dibuat: %s", exc.__class__.__name__)
            raise ValueError(ERROR_PHOTO_STORAGE) from exc
        file_name = self._unique_file_name(
            directory,
            build_photo_file_name(moment, state.plate_number, source.suffix),
        )
        try:
            shutil.copy2(source, directory / file_name)
        except OSError as exc:
            logger.warning("Foto gagal disalin: %s", exc.__class__.__name__)
            raise ValueError(ERROR_PHOTO_STORAGE) from exc
        relative_path = "/".join((moment.strftime("%Y"), moment.strftime("%m")))
        return f"{relative_path}/{file_name}", file_name

    @staticmethod
    def _unique_file_name(directory: Path, base_name: str) -> str:
        """Append ``-2``, ``-3``, ... so an existing photo is never overwritten."""
        candidate = directory / base_name
        if not candidate.exists():
            return base_name
        stem, suffix = candidate.stem, candidate.suffix
        index = 2
        while True:
            candidate = directory / f"{stem}-{index}{suffix}"
            if not candidate.exists():
                return candidate.name
            index += 1

    # ------------------------------------------------------------------
    # Timbang 1 -> OPEN
    # ------------------------------------------------------------------
    @staticmethod
    def _payload_from_state(state: WeighingState) -> dict[str, str]:
        """Return the draft stored in ``state`` as a text form payload."""
        return {
            FIELD_PLATE_NUMBER: state.plate_number,
            FIELD_DRIVER_NAME: state.driver_name,
            FIELD_PARTNER_ID: (
                "" if state.partner_id is None else str(state.partner_id)
            ),
            FIELD_MATERIAL_ID: (
                "" if state.material_id is None else str(state.material_id)
            ),
            FIELD_DO_NUMBER: state.do_number,
            FIELD_SUPPLIER_WEIGHT: state.supplier_weight_text,
        }

    def _require_reading(self, state: WeighingState) -> Decimal:
        """Return the stable indicator weight, or explain why it is unusable."""
        if not state.is_connected:
            raise ValueError(ERROR_SCALE_DISCONNECTED)
        if state.weight_kg is None:
            raise ValueError(ERROR_WEIGHT_EMPTY)
        if not state.weight_stable:
            raise ValueError(ERROR_WEIGHT_UNSTABLE)
        weight = quantize_weight(Decimal(state.weight_kg))
        if weight <= ZERO_WEIGHT:
            raise ValueError(ERROR_WEIGHT_ZERO)
        return weight

    @staticmethod
    def _relative_photo_path(state: WeighingState) -> str | None:
        """Validate the relative Surat Jalan photo path of the draft."""
        path = (state.photo_path or "").strip()
        if not path:
            return None
        if len(path) > MAX_RELATIVE_PATH_LENGTH:
            raise ValueError(
                ERROR_PHOTO_TOO_LONG.format(length=MAX_RELATIVE_PATH_LENGTH)
            )
        return path

    def register_stage_1(
        self,
        payload: Mapping[str, str] | None = None,
    ) -> str | None:
        """Store Timbang 1 and issue the ``OPEN`` ticket.

        ``payload`` defaults to the draft held by the state, so the coordinator
        only forwards the button click. A rejected rule fills
        ``state.error_message`` with an Indonesian message and returns ``None``.
        """
        state = self._require_state()
        self._clear_messages()
        try:
            values = build_stage_1_values(
                payload
                if payload is not None
                else self._payload_from_state(state)
            )
            if state.needs_zero_return:
                raise ValueError(state.zero_band_hint or ERROR_ZERO_RETURN)
            weight_1 = self._require_reading(state)
            photo_path = self._relative_photo_path(state)
        except ValueError as exc:
            self._set_error(str(exc))
            return None
        ticket_no = self._mutate(
            lambda session: self._persist_stage_1(
                session, values, weight_1, photo_path
            )
        )
        if ticket_no is None:
            return None
        state.apply_stage_1_saved(ticket_no)
        self._set_success(
            SUCCESS_STAGE_1.format(
                ticket_no=ticket_no,
                weight=format_weight(weight_1),
            )
        )
        self.refresh_open_tickets()
        return ticket_no

    def _persist_stage_1(
        self,
        session: Session,
        values: Mapping[str, Any],
        weight_1: Decimal,
        photo_path: str | None,
    ) -> str:
        """Insert the ``OPEN`` ticket of the current draft."""
        plate_number = str(values["plate_number"])
        self._ensure_references(session, values)
        self._ensure_no_open_ticket(session, plate_number)
        moment = self.now()
        sequence = self._next_daily_sequence(session, moment.date())
        ticket_no = build_ticket_no(moment.date(), sequence)
        ticket = WeighingTicket(
            ticket_no=ticket_no,
            plate_number=plate_number,
            driver_name=values["driver_name"],
            partner_id=values["partner_id"],
            material_id=values["material_id"],
            do_number=values["do_number"],
            supplier_weight=values["supplier_weight"],
            weight_1=weight_1,
            time_1=moment,
            status=TicketStatus.OPEN,
            operator_in_id=self.user_id,
        )
        session.add(ticket)
        session.flush()
        if photo_path:
            # The uploaded Surat Jalan is a document (``UPLOAD``), so a later
            # camera snapshot of the ``DO`` role never overwrites it.
            self._upsert_photo(
                session,
                ticket,
                role=PhotoRole.DO,
                stage=PhotoStage.IN,
                source=PhotoSource.UPLOAD,
                path=photo_path,
                moment=moment,
            )
        _insert_audit(
            session,
            user_id=self.user_id,
            action=ACTION_CREATE_TICKET,
            details=(
                f"Tiket {ticket_no} dibuat (OPEN) untuk {plate_number} "
                f"dengan berat Timbang 1 {weight_1} kg."
            ),
            target_id=ticket.id,
        )
        logger.info(
            "Tiket %s dibuat (OPEN) untuk %s seberat %s kg",
            ticket_no,
            plate_number,
            weight_1,
        )
        return ticket_no

    # ------------------------------------------------------------------
    # Write helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _ensure_references(session: Session, values: Mapping[str, Any]) -> None:
        """Reject a dropdown value whose row disappeared meanwhile."""
        partner_id = values.get("partner_id")
        if partner_id is not None and session.get(Partner, partner_id) is None:
            raise ValueError(ERROR_PARTNER_MISSING)
        material_id = values.get("material_id")
        if (
            material_id is not None
            and session.get(Material, material_id) is None
        ):
            raise ValueError(ERROR_MATERIAL_MISSING)

    @staticmethod
    def _ensure_no_open_ticket(session: Session, plate_number: str) -> None:
        """Refuse a second ``OPEN`` ticket for the same plate number."""
        existing = session.scalars(
            select(WeighingTicket.ticket_no).where(
                WeighingTicket.plate_number == plate_number,
                WeighingTicket.status == TicketStatus.OPEN,
            )
        ).first()
        if existing is not None:
            raise ValueError(
                ERROR_DUPLICATE_OPEN.format(
                    plate=plate_number,
                    ticket_no=existing,
                )
            )

    @staticmethod
    def _next_daily_sequence(session: Session, day: date) -> int:
        """Return the next sequence of ``WB-YYYYMMDD-XXXX`` for ``day``."""
        prefix = f"{TICKET_NO_PREFIX}-{day:%Y%m%d}-"
        last = session.scalars(
            select(WeighingTicket.ticket_no)
            .where(WeighingTicket.ticket_no.like(f"{prefix}%"))
            .order_by(WeighingTicket.ticket_no.desc())
            .limit(1)
        ).first()
        if last is None:
            return 1
        try:
            sequence = int(str(last)[-4:]) + 1
        except ValueError as exc:  # pragma: no cover - corrupted ticket number
            raise ValueError(
                ERROR_DAILY_LIMIT.format(limit=MAX_DAILY_TICKET_SEQUENCE)
            ) from exc
        if sequence > MAX_DAILY_TICKET_SEQUENCE:
            raise ValueError(
                ERROR_DAILY_LIMIT.format(limit=MAX_DAILY_TICKET_SEQUENCE)
            )
        return sequence

    # ------------------------------------------------------------------
    # Timbang 2 -> CLOSED
    # ------------------------------------------------------------------
    def update_live_preview(
        self,
        weight_2_kg: Decimal | None = None,
    ) -> WeightPreview | None:
        """Recompute the Bruto/Tara/Netto card while Timbang 2 is running."""
        state = self._require_state()
        ticket = state.selected_ticket
        if ticket is None or ticket.weight_1_kg is None:
            state.preview = None
            return None
        raw_weight = weight_2_kg if weight_2_kg is not None else state.weight_kg
        if raw_weight is None:
            state.preview = None
            return None
        preview = compute_preview(
            ticket.weight_1_kg,
            Decimal(str(raw_weight)),
            ticket.supplier_weight_kg,
        )
        state.preview = preview
        return preview

    def close_stage_2(
        self,
        ticket_id: int | None = None,
        *,
        zero_net: bool = False,
        supervisor_pin: str | None = None,
    ) -> WeightPreview | None:
        """Close the selected ``OPEN`` ticket with the Timbang 2 weight.

        ``20-2-weighbridge-domain.md``: a Netto that does not exceed
        ``min_net_weight_kg + margin_error`` is not a normal transaction. The
        normal close is then blocked, ``state.close_request`` receives the
        pending :class:`CloseRequest`, and the caller resolves it with either
        ``zero_net=True`` (Batal Muat) or a ``supervisor_pin`` (override).
        """
        state = self._require_state()
        self._clear_messages()
        try:
            weight_2 = self._require_reading(state)
            target_id = (
                ticket_id if ticket_id is not None else state.selected_ticket_id
            )
            if target_id is None:
                raise ValueError(ERROR_TICKET_REQUIRED)
            ticket_no, plate_number, preview, threshold = self._read(
                lambda session: self._select_close_facts(
                    session,
                    target_id,
                    weight_2,
                )
            )
            self._ensure_threshold_pass(
                state,
                ticket_id=target_id,
                ticket_no=ticket_no,
                plate_number=plate_number,
                weight_2=weight_2,
                preview=preview,
                threshold=threshold,
                zero_net=zero_net,
                supervisor_pin=supervisor_pin,
            )
        except ValueError as exc:
            self._set_error(str(exc))
            if state.needs_close_decision:
                state.set_dialog_error(str(exc))
            return None
        outcome = self._mutate(
            lambda session: self._persist_stage_2(
                session,
                target_id,
                weight_2,
                zero_net=zero_net,
                supervisor_pin=supervisor_pin,
            )
        )
        if outcome is None:
            state.set_dialog_error(state.error_message)
            return None
        closed_no, closed_preview, tare_warning, supervisor_label = outcome
        state.apply_ticket_closed(
            closed_no,
            closed_preview,
            tare_warning=tare_warning,
        )
        self._set_success(
            self._close_success_message(
                closed_no,
                closed_preview,
                supervisor_label,
                zero_net=zero_net,
            )
        )
        self.refresh_open_tickets()
        return closed_preview

    @classmethod
    def _select_close_facts(
        cls,
        session: Session,
        ticket_id: int,
        weight_2: Decimal,
    ) -> tuple[str, str, WeightPreview, WeightThreshold | None]:
        """Read the ticket plus the tolerance needed by the anti-fraud guard."""
        ticket = cls._open_ticket(session, ticket_id)
        weight_1 = _as_decimal(ticket.weight_1)
        if weight_1 is None:
            raise ValueError(ERROR_TICKET_WITHOUT_WEIGHT)
        preview = compute_preview(
            weight_1,
            weight_2,
            _as_decimal(ticket.supplier_weight),
        )
        threshold = cls._threshold_from_config(cls._select_config(session))
        return ticket.ticket_no, ticket.plate_number, preview, threshold

    @staticmethod
    def _open_ticket(session: Session, ticket_id: int) -> WeighingTicket:
        """Return the ``OPEN`` ticket or reject ``CLOSED``/``VOID`` rows."""
        ticket = session.get(WeighingTicket, ticket_id)
        if ticket is None:
            raise ValueError(ERROR_ROW_NOT_FOUND)
        if ticket.status == TicketStatus.VOID:
            raise ValueError(ERROR_TICKET_VOID)
        if ticket.status == TicketStatus.CLOSED:
            raise ValueError(ERROR_TICKET_IMMUTABLE)
        if ticket.status != TicketStatus.OPEN:
            raise ValueError(ERROR_TICKET_NOT_OPEN)
        return ticket

    def _ensure_threshold_pass(
        self,
        state: WeighingState,
        *,
        ticket_id: int,
        ticket_no: str,
        plate_number: str,
        weight_2: Decimal,
        preview: WeightPreview,
        threshold: WeightThreshold | None,
        zero_net: bool,
        supervisor_pin: str | None,
    ) -> None:
        """Apply the two layer tolerance before the ticket is closed."""
        if supervisor_pin is not None:
            return
        needs_decision = (
            preview.net_kg <= ZERO_WEIGHT
            if threshold is None
            else threshold.requires_decision(preview.net_kg)
        )
        state.apply_threshold(threshold)
        if not needs_decision:
            if zero_net:
                raise ValueError(
                    ERROR_ZERO_NET_NOT_REQUIRED.format(
                        netto=preview.net_display,
                        threshold=(
                            EMPTY_THRESHOLD_TEXT
                            if threshold is None
                            else threshold.threshold_display
                        ),
                    )
                )
            return
        if zero_net:
            return
        request = CloseRequest(
            ticket_id=ticket_id,
            ticket_no=ticket_no,
            plate_number=plate_number,
            weight_2_kg=weight_2,
            preview=preview,
            threshold=threshold if threshold is not None else WeightThreshold(),
        )
        state.preview = preview
        state.begin_close_decision(request)
        if threshold is None:
            raise ValueError(
                ERROR_THRESHOLD_NOT_CONFIGURED.format(netto=preview.net_display)
            )
        raise ValueError(build_threshold_message(preview, request.threshold))

    def _persist_stage_2(
        self,
        session: Session,
        ticket_id: int,
        weight_2: Decimal,
        *,
        zero_net: bool = False,
        supervisor_pin: str | None = None,
    ) -> tuple[str, WeightPreview, str, str]:
        """Store Timbang 2, derive Bruto/Tara/Netto and close the ticket."""
        ticket = self._open_ticket(session, ticket_id)
        weight_1 = _as_decimal(ticket.weight_1)
        if weight_1 is None:
            raise ValueError(ERROR_TICKET_WITHOUT_WEIGHT)
        computed = compute_preview(
            weight_1,
            weight_2,
            _as_decimal(ticket.supplier_weight),
        )
        supervisor = (
            None
            if supervisor_pin is None
            else self._authorize_supervisor(session, supervisor_pin)
        )
        preview = self._zero_net_preview(computed) if zero_net else computed
        tare_warning = (
            "" if zero_net else self._tare_warning(session, ticket, preview)
        )
        ticket.weight_2 = weight_2
        ticket.time_2 = self.now()
        ticket.gross_weight = preview.gross_kg
        ticket.tare_weight = preview.tare_kg
        ticket.net_weight = preview.net_kg
        ticket.weight_variance = preview.weight_variance_kg
        ticket.flow_type = FlowType(preview.flow_type)
        ticket.status = TicketStatus.CLOSED
        ticket.is_zero_net = zero_net
        ticket.operator_out_id = self.user_id
        if supervisor is not None:
            ticket.override_by = supervisor.id
        session.flush()
        _insert_audit(
            session,
            user_id=self.user_id,
            action=ACTION_ZERO_NET_TICKET if zero_net else ACTION_CLOSE_TICKET,
            details=(
                f"Tiket {ticket.ticket_no} ditutup (CLOSED) bruto "
                f"{preview.gross_kg} kg, tara {preview.tare_kg} kg, netto "
                f"{preview.net_kg} kg, arah {preview.flow_type}."
            ),
            target_id=ticket.id,
        )
        if supervisor is not None:
            _insert_audit(
                session,
                user_id=supervisor.id,
                action=ACTION_OVERRIDE_TICKET,
                details=(
                    f"Override oleh {supervisor.full_name} "
                    f"({supervisor.role.value}) untuk tiket "
                    f"{ticket.ticket_no} ({ticket.plate_number}): netto "
                    f"{computed.net_kg} kg tidak melewati ambang batas "
                    f"{self._threshold_text(session)}."
                ),
                target_id=ticket.id,
            )
        logger.info(
            "Tiket %s ditutup (CLOSED) bruto=%s tara=%s netto=%s arah=%s "
            "zero_net=%s override=%s",
            ticket.ticket_no,
            preview.gross_kg,
            preview.tare_kg,
            preview.net_kg,
            preview.flow_type,
            zero_net,
            "" if supervisor is None else supervisor.username,
        )
        return (
            ticket.ticket_no,
            preview,
            tare_warning,
            self._supervisor_label(supervisor),
        )

    @staticmethod
    def _zero_net_preview(computed: WeightPreview) -> WeightPreview:
        """Return the ``ZERO_NET`` recap: no tonnage and no DO variance."""
        return replace(
            computed,
            gross_kg=ZERO_WEIGHT,
            tare_kg=ZERO_WEIGHT,
            net_kg=ZERO_WEIGHT,
            flow_type=FLOW_ZERO_NET,
            weight_variance_kg=None,
        )

    @classmethod
    def _threshold_text(cls, session: Session) -> str:
        """Return the configured threshold in kg, or an Indonesian placeholder."""
        threshold = cls._threshold_from_config(cls._select_config(session))
        if threshold is None:
            return EMPTY_THRESHOLD_TEXT
        return threshold.threshold_display

    @staticmethod
    def _close_success_message(
        ticket_no: str,
        preview: WeightPreview,
        supervisor_label: str,
        *,
        zero_net: bool,
    ) -> str:
        """Render the Indonesian success message of a closed ticket."""
        if zero_net:
            return SUCCESS_ZERO_NET.format(ticket_no=ticket_no)
        if supervisor_label:
            return SUCCESS_OVERRIDE.format(
                ticket_no=ticket_no,
                supervisor=supervisor_label,
                netto=preview.net_display,
                flow=preview.flow_display,
            )
        return SUCCESS_STAGE_2.format(
            ticket_no=ticket_no,
            netto=preview.net_display,
            flow=preview.flow_display,
        )

    @staticmethod
    def _supervisor_label(supervisor: User | None) -> str:
        """Return ``Nama (PERAN)`` of the authorising user, or an empty string."""
        if supervisor is None:
            return ""
        return f"{supervisor.full_name} ({supervisor.role.value})"

    def _operator_label(self) -> str:
        """Return the display name of the signed in operator."""
        name = "" if self.state is None else str(self.state.operator_name or "")
        if name:
            return name
        return "operator layar" if self.user_id is None else f"user #{self.user_id}"

    @staticmethod
    def _authorize_supervisor(session: Session, raw_pin: str | None) -> User:
        """Return the Supervisor/Admin owning ``raw_pin`` or reject the action."""
        pin = (raw_pin or "").strip()
        if not pin:
            raise ValueError(ERROR_PIN_REQUIRED)
        if not pin.isdigit() or len(pin) != security.PIN_LENGTH:
            raise ValueError(ERROR_PIN_FORMAT.format(length=security.PIN_LENGTH))
        candidates = session.scalars(
            select(User)
            .where(
                User.is_active.is_(True),
                User.role.in_((UserRole.SUPERVISOR, UserRole.ADMIN)),
            )
            .order_by(User.id)
        ).all()
        for candidate in candidates:
            if candidate.verify_pin(pin):
                return candidate
        raise ValueError(ERROR_PIN_INVALID)

    @staticmethod
    def _tare_warning(
        session: Session,
        ticket: WeighingTicket,
        preview: WeightPreview,
    ) -> str:
        """Return the soft ``standard_tare_kg`` warning of the closed ticket."""
        standard_tare = session.scalars(
            select(Vehicle.standard_tare_kg).where(
                Vehicle.plate_number == ticket.plate_number
            )
        ).first()
        return build_tare_warning(
            preview.tare_kg,
            _as_decimal(standard_tare),
            ticket.plate_number,
        )

    # ------------------------------------------------------------------
    # VOID (pembatalan tiket + PIN Supervisor)
    # ------------------------------------------------------------------
    def void_ticket(
        self,
        ticket_id: int | None = None,
        *,
        reason: str | None = None,
        supervisor_pin: str | None = None,
    ) -> str | None:
        """Cancel a ticket (``VOID``) after a reason and a Supervisor PIN.

        ``20-2-weighbridge-domain.md``: a ``CLOSED`` ticket is immutable, so the
        only correction path is ``VOID`` with a mandatory reason, an authorised
        PIN, and a complete ``AuditLog`` entry. ``reason``/``supervisor_pin``
        default to the entries held by the state so the coordinator only
        forwards the dialog submission.
        """
        state = self._require_state()
        self._clear_messages()
        try:
            target_id = (
                ticket_id if ticket_id is not None else state.selected_ticket_id
            )
            if target_id is None:
                raise ValueError(ERROR_TICKET_REQUIRED)
            void_reason = normalize_void_reason(
                reason if reason is not None else state.void_reason
            )
            pin = supervisor_pin if supervisor_pin is not None else state.pin_input
        except ValueError as exc:
            self._set_error(str(exc))
            state.set_dialog_error(str(exc))
            return None
        outcome = self._mutate(
            lambda session: self._persist_void(
                session,
                target_id,
                void_reason,
                pin,
            )
        )
        if outcome is None:
            state.set_dialog_error(state.error_message)
            return None
        ticket_no, supervisor_name = outcome
        state.apply_ticket_voided(ticket_no)
        self._set_success(
            SUCCESS_VOID.format(ticket_no=ticket_no, reason=void_reason)
        )
        self.refresh_open_tickets()
        logger.info(
            "Tiket %s dibatalkan (VOID) oleh %s. Alasan: %s",
            ticket_no,
            supervisor_name,
            void_reason,
        )
        return ticket_no

    def _persist_void(
        self,
        session: Session,
        ticket_id: int,
        reason: str,
        supervisor_pin: str | None,
    ) -> tuple[str, str]:
        """Mark the ticket ``VOID`` and record the authorisation."""
        ticket = session.get(WeighingTicket, ticket_id)
        if ticket is None:
            raise ValueError(ERROR_ROW_NOT_FOUND)
        if ticket.status == TicketStatus.VOID:
            raise ValueError(ERROR_TICKET_VOID)
        supervisor = self._authorize_supervisor(session, supervisor_pin)
        previous = ticket.status.value
        operator = self._operator_label()
        ticket.status = TicketStatus.VOID
        ticket.void_reason = reason
        ticket.override_by = supervisor.id
        session.flush()
        _insert_audit(
            session,
            user_id=supervisor.id,
            action=ACTION_VOID_TICKET,
            details=(
                f"Tiket {ticket.ticket_no} ({ticket.plate_number}) dibatalkan "
                f"(VOID) dari status {previous}. Alasan: {reason}. Otorisasi: "
                f"{self._supervisor_label(supervisor)}; operator layar: "
                f"{operator}."
            ),
            target_id=ticket.id,
        )
        return ticket.ticket_no, supervisor.full_name

    # ------------------------------------------------------------------
    # Optional hardware plugins: config + CCTV snapshot (Task T4.1.1)
    # ------------------------------------------------------------------
    def read_plugin_config(self) -> dict[str, object]:
        """Return the ``scale_configs`` columns read by the hardware plugins.

        ``hardware.plugins.HardwarePluginManager.apply_config`` accepts a plain
        mapping, so the plugin layer never imports SQLAlchemy
        (``20-3-weighbridge-hardware.md``). A station without a configuration row
        reports every device disabled with an empty endpoint.
        """
        return self._read(self._select_plugin_config)

    @staticmethod
    def _select_plugin_config(session: Session) -> dict[str, object]:
        """Build the plugin settings mapping from the configuration row."""
        config = WeighingLogic._select_config(session)
        values: dict[str, object] = {}
        for column in PLUGIN_CONFIG_COLUMNS:
            raw = None if config is None else getattr(config, column, None)
            if column in PLUGIN_FLAG_COLUMNS:
                values[column] = bool(raw)
            else:
                values[column] = "" if raw is None else str(raw).strip()
        return values

    def read_camera_specs(self) -> tuple[CameraSpec, ...]:
        """Return the ``cameras`` rows as immutable plugin specs.

        The hardware layer never touches SQLAlchemy (``02-architecture-mvvc.md``),
        so the logic maps each row onto a
        :class:`~hardware.plugins.camera_spec.CameraSpec` ordered by
        ``cameras.sort_order``. An empty table simply returns ``()``: the
        weighing screen then hides the preview cards.
        """
        return self._read(self._select_camera_specs)

    @staticmethod
    def _select_camera_specs(session: Session) -> tuple[CameraSpec, ...]:
        """Select every camera of the station as a plugin spec."""
        rows = session.scalars(
            select(Camera).order_by(Camera.sort_order, Camera.id)
        ).all()
        return camera_specs(rows)

    def attach_snapshots(
        self,
        ticket_no: str | None,
        paths: Mapping[str, str],
        *,
        stage: str = STAGE_IN,
    ) -> dict[str, str]:
        """Store one relative snapshot path per camera role of ``stage``.

        ``paths`` comes from :meth:`hardware.plugins.base.
        HardwarePluginManager.capture_snapshots` (``{role: relative_path}``);
        every entry becomes a ``weighing_ticket_photos`` row with source
        ``CAMERA``. Only the relative path reaches the database, the JPEG itself
        stays in ``BASE_IMAGE_URL`` (``20-1-app-blueprint.md``). A ``ValueError``
        is raised for an invalid argument so the coordinator can turn it into a
        soft plugin notice.
        """
        ticket_key = (ticket_no or "").strip()
        if not ticket_key:
            raise ValueError(ERROR_SNAPSHOT_TICKET_REQUIRED)
        if stage not in (STAGE_IN, STAGE_OUT):
            raise ValueError(ERROR_SNAPSHOT_STAGE.format(stage=stage))
        cleaned = {
            role: self._snapshot_path(role, path)
            for role, path in (paths or {}).items()
        }
        if not cleaned:
            raise ValueError(ERROR_SNAPSHOT_PATH_REQUIRED)
        stored = self._mutate(
            partial(
                self._persist_snapshot_paths,
                ticket_no=ticket_key,
                paths=cleaned,
                stage=stage,
            )
        )
        if not stored:
            return {}
        logger.info(
            "Path snapshot CCTV tiket %s (%s) tersimpan: %s",
            ticket_key,
            stage,
            ", ".join(sorted(stored)),
        )
        return stored

    @staticmethod
    def _snapshot_path(role: str, relative_path: str) -> str:
        """Validate one ``{role: relative_path}`` entry of a snapshot batch."""
        key = (role or "").strip().upper()
        if key not in CAMERA_ROLES:
            raise ValueError(ERROR_SNAPSHOT_ROLE.format(role=role))
        path = (relative_path or "").strip()
        if not path:
            raise ValueError(ERROR_SNAPSHOT_PATH_REQUIRED)
        if len(path) > MAX_RELATIVE_PATH_LENGTH:
            raise ValueError(
                ERROR_SNAPSHOT_PATH_TOO_LONG.format(
                    length=MAX_RELATIVE_PATH_LENGTH
                )
            )
        return path

    @classmethod
    def _persist_snapshot_paths(
        cls,
        session: Session,
        *,
        ticket_no: str,
        paths: Mapping[str, str],
        stage: str,
    ) -> dict[str, str]:
        """Upsert one camera photo row per role of the snapshot batch."""
        ticket = session.scalars(
            select(WeighingTicket).where(WeighingTicket.ticket_no == ticket_no)
        ).first()
        if ticket is None:
            raise ValueError(ERROR_ROW_NOT_FOUND)
        moment = datetime.now(UTC)
        for role, path in paths.items():
            cls._upsert_photo(
                session,
                ticket,
                role=PhotoRole(role),
                stage=PhotoStage(stage),
                source=PhotoSource.CAMERA,
                path=path,
                moment=moment,
            )
        session.flush()
        return {role: path for role, path in paths.items()}

    @staticmethod
    def _upsert_photo(
        session: Session,
        ticket: WeighingTicket,
        *,
        role: PhotoRole,
        stage: PhotoStage,
        source: PhotoSource,
        path: str,
        moment: datetime | None = None,
    ) -> TicketPhoto:
        """Insert or refresh the photo row of one ``(role, stage, source)`` slot.

        ``uq_weighing_ticket_photos_photo_slot`` allows a single file per slot,
        so retaking a snapshot overwrites the stored row instead of piling up
        duplicates.
        """
        photo = session.scalars(
            select(TicketPhoto).where(
                TicketPhoto.ticket_id == ticket.id,
                TicketPhoto.role == role,
                TicketPhoto.stage == stage,
                TicketPhoto.source == source,
            )
        ).first()
        if photo is None:
            photo = TicketPhoto(
                ticket_id=ticket.id,
                role=role,
                stage=stage,
                source=source,
                path=path,
                captured_at=moment or datetime.now(UTC),
            )
            session.add(photo)
            session.flush()
            return photo
        photo.path = path
        photo.captured_at = moment or datetime.now(UTC)
        session.flush()
        return photo





