"""Reactive state of the two stage weighing screen (Task T3.2.1).

``WeighingState`` is a plain dataclass: it imports neither ``flet`` nor
``sqlalchemy`` so ``modules/weighing/weighing_logic.py`` can be tested headless
and ``modules/weighing/weighing_view.py`` can render it inside the Flet single
thread (``.cline/rules/02-architecture-mvvc.md``).

The module also owns the value objects and pure helpers shared by the logic and
view layers:

* :class:`ChoiceOption` - one entry of the ``Relasi`` / ``Material`` dropdown,
* :class:`OpenTicketRow` - the ``OPEN`` ticket projection of the queue list,
* :class:`WeightPreview` - live Bruto/Tara/Netto plus the Surat Jalan variance,
* :class:`WeightThreshold` - the two layer tolerance of Timbang 2
  (``min_net_weight_kg + load cell margin error``),
* :class:`CloseRequest` / :class:`VoidRequest` - the payloads of the Zero-Net /
  Supervisor PIN and the ``VOID`` dialogs (Task T3.3.1),
* :func:`parse_weight_text` - Indonesian tolerant kilogram parser.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Final

from core.shell_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    SCALE_STATUS_SIMULATOR,
    format_weight_kg,
)
from hardware.plugins.camera_spec import (
    CAMERA_ROLE_DO,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_ROLES,
    role_label,
)

__all__ = [
    "CAMERA_AUTO_LABEL",
    "CAMERA_ERROR_TEXT",
    "CAMERA_PREVIEW_INTERVAL_S",
    "CAMERA_PREVIEW_LABEL",
    "CAMERA_PREVIEW_MIN_INTERVAL_S",
    "CAMERA_ROLE_DO",
    "CAMERA_ROLE_EMPTY_TEXT",
    "CAMERA_ROLE_LABELS",
    "CAMERA_ROLE_LOAD",
    "CAMERA_ROLE_ORDER",
    "CAMERA_ROLE_PLATE",
    "CAMERA_ROLE_UNAVAILABLE_TEXT",
    "CAMERA_ROLES",
    "CAMERA_SECTION_SUBTITLE",
    "CAMERA_SECTION_TITLE",
    "CAMERA_STAGE_LABELS",
    "CAMERA_STATUS_LABEL",
    "CAMERA_TIME_FORMAT",
    "CHOICE_NONE_LABEL",
    "EMPTY_VALUE_DISPLAY",
    "FIELD_DO_NUMBER",
    "FIELD_DRIVER_NAME",
    "FIELD_MATERIAL_ID",
    "FIELD_PARTNER_ID",
    "FIELD_PLATE_NUMBER",
    "FIELD_SUPPLIER_WEIGHT",
    "FORM_FIELDS",
    "PHOTO_EMPTY_DISPLAY",
    "PHOTO_EXTENSIONS",
    "STAGE_IN",
    "STAGE_LABELS",
    "STAGE_OUT",
    "STABILITY_STABLE_TEXT",
    "STABILITY_UNKNOWN_TEXT",
    "STABILITY_UNSTABLE_TEXT",
    "TICKET_STATUS_CLOSED",
    "TICKET_STATUS_OPEN",
    "WEIGHT_QUANTUM",
    "ChoiceOption",
    "CloseRequest",
    "OpenTicketRow",
    "VoidRequest",
    "WeighingState",
    "WeightPreview",
    "WeightThreshold",
    "parse_weight_text",
]

# --- Stage (``20-2-weighbridge-domain.md``) ---------------------------------
STAGE_IN: Final = "IN"
STAGE_OUT: Final = "OUT"
STAGE_LABELS: Final[dict[str, str]] = {
    STAGE_IN: "Timbang 1 — Kendaraan Masuk",
    STAGE_OUT: "Timbang 2 — Kendaraan Keluar",
}

# --- Flow direction ----------------------------------------------------------
FLOW_IN: Final = "IN"
FLOW_OUT: Final = "OUT"
FLOW_ZERO_NET: Final = "ZERO_NET"
FLOW_LABELS: Final[dict[str, str]] = {
    FLOW_IN: "Penerimaan (Bongkar)",
    FLOW_OUT: "Pengiriman (Muat)",
    FLOW_ZERO_NET: "Batal Muat (Zero-Net)",
}

# --- Display tokens ----------------------------------------------------------
EMPTY_VALUE_DISPLAY: Final = "-"
CHOICE_NONE_LABEL: Final = "— Belum dipilih —"
PHOTO_EMPTY_DISPLAY: Final = "Belum ada foto Surat Jalan."
STABILITY_STABLE_TEXT: Final = "Stabil"
STABILITY_UNSTABLE_TEXT: Final = "Tidak stabil"
STABILITY_UNKNOWN_TEXT: Final = EMPTY_VALUE_DISPLAY
SUPPLIER_WEIGHT_EMPTY_TEXT: Final = "Belum diisi"

# --- Surat Jalan photo (``20-1-app-blueprint.md``) ---------------------------
# The extension list lives here so the View can hand it to ``ft.PickFiles``
# without importing the Logic layer (which owns ``sqlalchemy``).
PHOTO_EXTENSIONS: Final = (".jpg", ".jpeg", ".png", ".webp", ".bmp")

# --- On screen CCTV preview (Task 5.4.2 + Task J.2) --------------------------
# Flet 1.x cannot play RTSP/RTMP or MJPEG, so the weighing screen paints the
# newest JPEG frame of every role based camera that fires at the active stage
# instead of a video stream (``20-1-app-blueprint.md``).
CAMERA_SECTION_TITLE: Final = "Pratinjau Kamera"
CAMERA_SECTION_SUBTITLE: Final = (
    "Gambar diambil dari kamera sesuai peran (nomor polisi, muatan, surat "
    "jalan). Flet belum mendukung video langsung, jadi pratinjau diperbarui "
    "saat tombol ditekan atau otomatis tiap satu detik."
)
CAMERA_PREVIEW_LABEL: Final = "Ambil Gambar"
CAMERA_AUTO_LABEL: Final = "Auto (1 detik)"
CAMERA_ROLE_EMPTY_TEXT: Final = "Belum ada gambar."
CAMERA_ROLE_UNAVAILABLE_TEXT: Final = "Kamera ini tidak menangkap tahap aktif."
CAMERA_STATUS_LABEL: Final = "Diperbarui {time} · {camera}"
CAMERA_ERROR_TEXT: Final = "Pratinjau kamera gagal diambil."
CAMERA_TIME_FORMAT: Final = "%H:%M:%S"
CAMERA_STAGE_LABELS: Final[dict[str, str]] = {
    STAGE_IN: "Kamera Masuk",
    STAGE_OUT: "Kamera Keluar",
}
# Role based cameras (mirrors ``models.master.CameraRole``); the labels are
# reused by the View cards so the Indonesian names live in one place.
CAMERA_ROLE_ORDER: Final[tuple[str, ...]] = CAMERA_ROLES
CAMERA_ROLE_LABELS: Final[dict[str, str]] = {
    role: role_label(role) for role in CAMERA_ROLES
}
CAMERA_PREVIEW_INTERVAL_S: Final = 1.0
CAMERA_PREVIEW_MIN_INTERVAL_S: Final = 0.3

# --- Form field names --------------------------------------------------------
FIELD_PLATE_NUMBER: Final = "plate_number"
FIELD_DRIVER_NAME: Final = "driver_name"
FIELD_PARTNER_ID: Final = "partner_id"
FIELD_MATERIAL_ID: Final = "material_id"
FIELD_DO_NUMBER: Final = "do_number"
FIELD_SUPPLIER_WEIGHT: Final = "supplier_weight"
FORM_FIELDS: Final[tuple[str, ...]] = (
    FIELD_PLATE_NUMBER,
    FIELD_DRIVER_NAME,
    FIELD_PARTNER_ID,
    FIELD_MATERIAL_ID,
    FIELD_DO_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
)

# --- Numeric policy (``04-sqlalchemy-core.md``: ``Decimal`` only) ------------
WEIGHT_QUANTUM: Final = Decimal("0.01")
ZERO_WEIGHT: Final = Decimal("0.00")
DEFAULT_ZERO_BAND_KG: Final = Decimal("10.00")
MAX_WEIGHT_KG: Final = Decimal("1000000.00")

# --- Ticket status tokens (``models/transaction.py``) ------------------------
TICKET_STATUS_OPEN: Final = "OPEN"
TICKET_STATUS_CLOSED: Final = "CLOSED"

# --- Two layer tolerance hint (``20-2-weighbridge-domain.md``) ---------------
THRESHOLD_HINT: Final = (
    "Ambang batas valid {threshold} = minimal muatan {min_net} + margin error "
    "load cell {margin}."
)

_THOUSANDS_PATTERN: Final = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_KILOGRAM_SUFFIX: Final = re.compile(r"(?i)\s*kg$")


# -----------------------------------------------------------------------------
# Pure helpers
# -----------------------------------------------------------------------------
def parse_weight_text(raw_value: str | None, label: str) -> Decimal:
    """Parse an Indonesian kilogram entry such as ``12.340,50``.

    Accepts ``12340,5``, ``12.340,50``, ``12340.50`` and ``12.340 kg``. Blank
    input, negative numbers and values above :data:`MAX_WEIGHT_KG` raise a
    :class:`ValueError` carrying an Indonesian message.
    """
    text = (raw_value or "").strip()
    if not text:
        raise ValueError(f"{label} wajib diisi.")
    text = _KILOGRAM_SUFFIX.sub("", text).replace(" ", "")
    if "." in text and "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    elif _THOUSANDS_PATTERN.match(text):
        text = text.replace(".", "")
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(
            f"{label} harus berupa angka, contoh 12.340,50."
        ) from exc
    if not value.is_finite():
        raise ValueError(f"{label} harus berupa angka yang valid.")
    if value < ZERO_WEIGHT:
        raise ValueError(f"{label} tidak boleh negatif.")
    if value > MAX_WEIGHT_KG:
        raise ValueError(f"{label} melebihi batas wajar 1.000.000 kg.")
    return value.quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)


def format_weight(value_kg: Decimal | None) -> str:
    """Render a kilogram value with the ``kg`` suffix, or the empty placeholder."""
    if value_kg is None:
        return EMPTY_VALUE_DISPLAY
    return f"{format_weight_kg(value_kg)} kg"


# -----------------------------------------------------------------------------
# Value objects
# -----------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ChoiceOption:
    """One selectable entry of the ``Relasi`` / ``Material`` dropdown."""

    value: int
    label: str


@dataclass(frozen=True, slots=True)
class OpenTicketRow:
    """Slim projection of an ``OPEN`` ticket rendered in the queue list."""

    ticket_id: int
    ticket_no: str
    plate_number: str
    weight_1_kg: Decimal | None = None
    time_1_display: str = EMPTY_VALUE_DISPLAY
    partner_name: str = ""
    material_name: str = ""
    do_number: str = ""
    supplier_weight_kg: Decimal | None = None

    @property
    def weight_1_display(self) -> str:
        """Formatted Timbang 1 weight (``-`` when it was never captured)."""
        return format_weight(self.weight_1_kg)

    @property
    def label(self) -> str:
        """Single line label used inside the ticket dropdown."""
        return f"{self.ticket_no} · {self.plate_number} · {self.weight_1_display}"

    @property
    def detail(self) -> str:
        """Secondary line: Timbang 1 clock, Surat Jalan and master data names."""
        parts = [self.time_1_display]
        if self.do_number:
            parts.append(f"DO {self.do_number}")
        if self.partner_name:
            parts.append(self.partner_name)
        if self.material_name:
            parts.append(self.material_name)
        return " · ".join(part for part in parts if part)


@dataclass(frozen=True, slots=True)
class WeightPreview:
    """Result of the second weighing: Bruto, Tara, Netto and the DO variance."""

    gross_kg: Decimal = ZERO_WEIGHT
    tare_kg: Decimal = ZERO_WEIGHT
    net_kg: Decimal = ZERO_WEIGHT
    flow_type: str = FLOW_IN
    supplier_weight_kg: Decimal | None = None
    weight_variance_kg: Decimal | None = None

    @property
    def gross_display(self) -> str:
        """Formatted Bruto."""
        return format_weight(self.gross_kg)

    @property
    def tare_display(self) -> str:
        """Formatted Tara."""
        return format_weight(self.tare_kg)

    @property
    def net_display(self) -> str:
        """Formatted Netto."""
        return format_weight(self.net_kg)

    @property
    def flow_display(self) -> str:
        """Indonesian label of the detected flow direction."""
        return FLOW_LABELS.get(self.flow_type, EMPTY_VALUE_DISPLAY)

    @property
    def supplier_weight_display(self) -> str:
        """Formatted Surat Jalan weight (or the empty placeholder)."""
        if self.supplier_weight_kg is None:
            return SUPPLIER_WEIGHT_EMPTY_TEXT
        return format_weight(self.supplier_weight_kg)

    @property
    def variance_display(self) -> str:
        """Signed Netto minus Surat Jalan difference (``-25,00 kg``)."""
        if self.weight_variance_kg is None:
            return EMPTY_VALUE_DISPLAY
        rendered = format_weight_kg(abs(self.weight_variance_kg))
        sign = "-" if self.weight_variance_kg < ZERO_WEIGHT else "+"
        return f"{sign}{rendered} kg"

    @property
    def variance_note(self) -> str:
        """Indonesian explanation of the variance direction."""
        if self.weight_variance_kg is None:
            return ""
        if self.weight_variance_kg < ZERO_WEIGHT:
            return "Netto lebih ringan dari Surat Jalan (susut)."
        if self.weight_variance_kg > ZERO_WEIGHT:
            return "Netto lebih berat dari Surat Jalan (lebih)."
        return "Netto sama dengan Surat Jalan."

    @property
    def is_inbound(self) -> bool:
        """``True`` when Timbang 1 was heavier than Timbang 2 (bongkar)."""
        return self.flow_type == FLOW_IN


@dataclass(frozen=True, slots=True)
class WeightThreshold:
    """Two layer tolerance of Timbang 2 (``20-2-weighbridge-domain.md``).

    ``threshold_kg = min_net_weight_kg + margin_error_kg`` where the margin is
    ``loadcell_count * loadcell_capacity_kg * (loadcell_error_percent / 100)``.
    A netto ``<= threshold_kg`` is not a normal transaction and needs the
    Zero-Net / Supervisor PIN decision of Task T3.3.1.
    """

    min_net_weight_kg: Decimal = ZERO_WEIGHT
    margin_error_kg: Decimal = ZERO_WEIGHT
    threshold_kg: Decimal = ZERO_WEIGHT

    @property
    def min_net_display(self) -> str:
        """Formatted minimal load (first tolerance layer)."""
        return format_weight(self.min_net_weight_kg)

    @property
    def margin_display(self) -> str:
        """Formatted load cell margin error (second tolerance layer)."""
        return format_weight(self.margin_error_kg)

    @property
    def threshold_display(self) -> str:
        """Formatted smallest Netto accepted as a normal transaction."""
        return format_weight(self.threshold_kg)

    def requires_decision(self, net_kg: Decimal) -> bool:
        """``True`` when ``net_kg`` does not exceed the valid threshold."""
        return Decimal(net_kg) <= self.threshold_kg

    def hint(self) -> str:
        """Indonesian caption explaining both tolerance layers."""
        return THRESHOLD_HINT.format(
            threshold=self.threshold_display,
            min_net=self.min_net_display,
            margin=self.margin_display,
        )


@dataclass(frozen=True, slots=True)
class CloseRequest:
    """Timbang 2 that stayed under the tolerance and needs a decision."""

    ticket_id: int
    ticket_no: str
    plate_number: str
    weight_2_kg: Decimal
    preview: WeightPreview
    threshold: WeightThreshold

    @property
    def net_display(self) -> str:
        """Formatted Netto of the blocked Timbang 2."""
        return self.preview.net_display

    @property
    def weight_2_display(self) -> str:
        """Formatted Timbang 2 weight of the blocked attempt."""
        return format_weight(self.weight_2_kg)

    @property
    def detail(self) -> str:
        """Ticket identification line shown above the PIN entry."""
        return f"{self.ticket_no} · {self.plate_number} · Netto {self.net_display}"


@dataclass(frozen=True, slots=True)
class VoidRequest:
    """Ticket selected for cancellation (``VOID``) with reason and PIN."""

    ticket_id: int
    ticket_no: str
    plate_number: str
    status: str = TICKET_STATUS_OPEN

    @property
    def detail(self) -> str:
        """Ticket identification line shown inside the VOID dialog."""
        return f"{self.ticket_no} · {self.plate_number} · {self.status}"


# -----------------------------------------------------------------------------
# Screen state
# -----------------------------------------------------------------------------
@dataclass(slots=True)
class WeighingState:
    """Everything the two stage weighing screen needs to paint itself."""

    operator_id: int | None = None
    operator_name: str = ""
    role_label: str = ""
    stage: str = STAGE_IN
    scale_status: str = SCALE_STATUS_DISCONNECTED
    weight_kg: Decimal | None = None
    weight_stable: bool = False
    zero_band_kg: Decimal = DEFAULT_ZERO_BAND_KG
    plate_number: str = ""
    driver_name: str = ""
    partner_id: int | None = None
    material_id: int | None = None
    do_number: str = ""
    supplier_weight_text: str = ""
    photo_path: str = ""
    photo_name: str = ""
    partner_options: list[ChoiceOption] = field(default_factory=list)
    material_options: list[ChoiceOption] = field(default_factory=list)
    open_tickets: list[OpenTicketRow] = field(default_factory=list)
    selected_ticket_id: int | None = None
    last_ticket_no: str = ""
    last_voided_ticket_no: str = ""
    preview: WeightPreview | None = None
    tare_warning: str = ""
    threshold: WeightThreshold | None = None
    close_request: CloseRequest | None = None
    void_request: VoidRequest | None = None
    pin_input: str = ""
    void_reason: str = ""
    dialog_error: str = ""
    pending_zero_return: bool = False
    is_busy: bool = False
    error_message: str = ""
    success_message: str = ""
    plugin_notice: str = ""
    camera_available: bool = False
    camera_stage: str = STAGE_IN
    camera_roles: tuple[str, ...] = ()
    camera_frames: dict[str, bytes] = field(default_factory=dict)
    camera_statuses: dict[str, str] = field(default_factory=dict)
    camera_errors: dict[str, str] = field(default_factory=dict)
    camera_auto: bool = False
    camera_busy: bool = False

    # ------------------------------------------------------------------
    # Stage
    # ------------------------------------------------------------------
    @property
    def is_stage_in(self) -> bool:
        """``True`` while the screen captures Timbang 1."""
        return self.stage == STAGE_IN

    @property
    def is_stage_out(self) -> bool:
        """``True`` while the screen captures Timbang 2."""
        return self.stage == STAGE_OUT

    @property
    def stage_label(self) -> str:
        """Indonesian headline of the active stage."""
        return STAGE_LABELS.get(self.stage, EMPTY_VALUE_DISPLAY)

    # ------------------------------------------------------------------
    # Scale indicator
    # ------------------------------------------------------------------
    @property
    def weight_display(self) -> str:
        """Formatted live weight (``----`` while disconnected)."""
        return format_weight_kg(self.weight_kg)

    @property
    def is_connected(self) -> bool:
        """``True`` while the indicator (or the simulator) feeds readings."""
        return self.scale_status in (
            SCALE_STATUS_CONNECTED,
            SCALE_STATUS_SIMULATOR,
        )

    @property
    def stability_display(self) -> str:
        """Indonesian stability label of the last reading."""
        if not self.is_connected or self.weight_kg is None:
            return STABILITY_UNKNOWN_TEXT
        return STABILITY_STABLE_TEXT if self.weight_stable else (
            STABILITY_UNSTABLE_TEXT
        )

    @property
    def has_positive_reading(self) -> bool:
        """``True`` when the platform reports a stable weight above zero."""
        return (
            self.is_connected
            and self.weight_stable
            and self.weight_kg is not None
            and self.weight_kg > ZERO_WEIGHT
        )

    @property
    def needs_zero_return(self) -> bool:
        """``True`` while the platform still holds the previous truck."""
        if not self.pending_zero_return or self.weight_kg is None:
            return False
        return self.weight_kg > self.zero_band_kg

    @property
    def zero_band_hint(self) -> str:
        """Indonesian warning shown until the platform returned to zero."""
        if not self.needs_zero_return:
            return ""
        return (
            "Platform belum kembali nol. Turunkan kendaraan hingga indikator "
            f"di bawah {format_weight(self.zero_band_kg)} sebelum memulai "
            "tiket baru."
        )

    # ------------------------------------------------------------------
    # Form
    # ------------------------------------------------------------------
    @property
    def photo_display(self) -> str:
        """File name of the selected Surat Jalan photo (or a placeholder)."""
        return self.photo_name or PHOTO_EMPTY_DISPLAY

    @property
    def has_photo(self) -> bool:
        """``True`` when a Surat Jalan photo has already been copied."""
        return bool(self.photo_path)

    # ------------------------------------------------------------------
    # On screen CCTV preview (Task 5.4.2 + Task J.2)
    # ------------------------------------------------------------------
    @property
    def has_camera_frame(self) -> bool:
        """``True`` while at least one role still holds a preview frame."""
        return any(self.camera_frames.values())

    @property
    def camera_stage_label(self) -> str:
        """Short Indonesian name of the weighing stage of the preview."""
        return CAMERA_STAGE_LABELS.get(self.camera_stage, self.camera_stage)

    def is_camera_role_visible(self, role: str) -> bool:
        """``True`` when ``role`` must show a card for the active stage."""
        return (role or "").strip().upper() in self.camera_roles

    def camera_frame_for(self, role: str) -> bytes:
        """Newest preview frame of ``role`` (``b""`` before the first capture)."""
        return self.camera_frames.get(self._camera_role_key(role), b"")

    def camera_status_for(self, role: str) -> str:
        """Clock/camera line of ``role`` (``""`` before the first capture)."""
        return self.camera_statuses.get(self._camera_role_key(role), "")

    def camera_error_for(self, role: str) -> str:
        """Soft preview failure of ``role`` (``""`` while the camera works)."""
        return self.camera_errors.get(self._camera_role_key(role), "")

    def camera_summary_for(self, role: str) -> str:
        """One line status of ``role``'s card (error, clock, or placeholder)."""
        error = self.camera_error_for(role)
        if error:
            return error
        if not self.is_camera_role_visible(role):
            return CAMERA_ROLE_UNAVAILABLE_TEXT
        return self.camera_status_for(role) or CAMERA_ROLE_EMPTY_TEXT

    def camera_role_label(self, role: str) -> str:
        """Indonesian label of ``role`` (``"Nomor Polisi"``, ``"Muatan"``, ...)."""
        return CAMERA_ROLE_LABELS.get(self._camera_role_key(role), role)

    @staticmethod
    def _camera_role_key(role: str) -> str:
        """Normalise ``role`` to its upper case code."""
        return (role or "").strip().upper()

    @property
    def selected_ticket(self) -> OpenTicketRow | None:
        """The ``OPEN`` ticket chosen for Timbang 2, if any."""
        for row in self.open_tickets:
            if row.ticket_id == self.selected_ticket_id:
                return row
        return None

    @property
    def open_ticket_count(self) -> int:
        """Number of tickets currently waiting for Timbang 2."""
        return len(self.open_tickets)

    @property
    def can_start(self) -> bool:
        """``True`` when Timbang 1 may be saved."""
        return (
            self.is_stage_in
            and not self.is_busy
            and self.has_positive_reading
            and bool(self.plate_number)
            and not self.needs_zero_return
        )

    @property
    def can_close(self) -> bool:
        """``True`` when Timbang 2 may be saved."""
        return (
            self.is_stage_out
            and not self.is_busy
            and self.has_positive_reading
            and self.selected_ticket is not None
        )

    @property
    def can_void_selected(self) -> bool:
        """``True`` when the selected ``OPEN`` ticket may be cancelled."""
        return not self.is_busy and self.selected_ticket is not None

    # ------------------------------------------------------------------
    # Two layer tolerance and the supervisor dialog (Task T3.3.1)
    # ------------------------------------------------------------------
    @property
    def threshold_hint(self) -> str:
        """Indonesian caption of the two layer tolerance (empty when unknown)."""
        if self.threshold is None:
            return ""
        return self.threshold.hint()

    @property
    def needs_close_decision(self) -> bool:
        """``True`` while the Zero-Net / Supervisor dialog must be shown."""
        return self.close_request is not None

    @property
    def needs_void_decision(self) -> bool:
        """``True`` while the ``VOID`` reason + PIN dialog must be shown."""
        return self.void_request is not None

    # ------------------------------------------------------------------
    # Mutations driven by the coordinator
    # ------------------------------------------------------------------
    def apply_scale(
        self,
        weight_kg: Decimal | None,
        *,
        stable: bool | None = None,
        status: str | None = None,
    ) -> None:
        """Store the latest scale snapshot coming from the application shell."""
        if status is not None:
            self.scale_status = status
        self.weight_kg = weight_kg
        if stable is not None:
            self.weight_stable = stable
        if self.pending_zero_return and not self.needs_zero_return:
            self.pending_zero_return = False

    def sync_session(
        self,
        operator_id: int | None,
        full_name: str,
        role_label: str,
    ) -> None:
        """Copy the signed in operator from the application shell."""
        self.operator_id = operator_id
        self.operator_name = (full_name or "").strip()
        self.role_label = (role_label or "").strip()

    def apply_scale_config(self, zero_band_kg: Decimal | None) -> None:
        """Adopt the ``zero_band_kg`` of ``scale_configs`` when configured."""
        if zero_band_kg is None:
            return
        self.zero_band_kg = Decimal(zero_band_kg)

    def set_options(
        self,
        partners: list[ChoiceOption],
        materials: list[ChoiceOption],
    ) -> None:
        """Replace the ``Relasi`` and ``Material`` dropdown entries."""
        self.partner_options = list(partners)
        self.material_options = list(materials)
        if self.partner_id is not None and not any(
            option.value == self.partner_id for option in self.partner_options
        ):
            self.partner_id = None
        if self.material_id is not None and not any(
            option.value == self.material_id for option in self.material_options
        ):
            self.material_id = None

    def set_open_tickets(self, rows: list[OpenTicketRow]) -> None:
        """Replace the queue of ``OPEN`` tickets and keep a valid selection."""
        self.open_tickets = list(rows)
        if self.selected_ticket is None:
            self.selected_ticket_id = None

    def select_ticket(self, ticket_id: int | None) -> None:
        """Select the ``OPEN`` ticket handled in the Timbang 2 stage."""
        self.selected_ticket_id = ticket_id

    def switch_stage(self, stage: str) -> None:
        """Move to :data:`STAGE_IN` or :data:`STAGE_OUT`."""
        if stage not in (STAGE_IN, STAGE_OUT):
            raise ValueError(f"Tahap penimbangan '{stage}' tidak dikenal.")
        self.stage = stage

    def set_field(self, name: str, value: str | None) -> None:
        """Store one form entry by its :data:`FORM_FIELDS` name."""
        text = (value or "").strip()
        if name == FIELD_PLATE_NUMBER:
            self.plate_number = text.upper()
        elif name == FIELD_DRIVER_NAME:
            self.driver_name = text
        elif name == FIELD_DO_NUMBER:
            self.do_number = text
        elif name == FIELD_SUPPLIER_WEIGHT:
            self.supplier_weight_text = text
        elif name == FIELD_PARTNER_ID:
            self.partner_id = self._choice_id(text, "Relasi")
        elif name == FIELD_MATERIAL_ID:
            self.material_id = self._choice_id(text, "Material")
        else:
            raise ValueError(f"Field formulir '{name}' tidak dikenal.")

    def set_photo(self, relative_path: str, file_name: str) -> None:
        """Remember the copied Surat Jalan photo of the current draft."""
        self.photo_path = (relative_path or "").strip()
        self.photo_name = (file_name or "").strip()

    def reset_form(self) -> None:
        """Clear the draft fields (the last preview stays visible)."""
        self.plate_number = ""
        self.driver_name = ""
        self.partner_id = None
        self.material_id = None
        self.do_number = ""
        self.supplier_weight_text = ""
        self.photo_path = ""
        self.photo_name = ""

    def apply_stage_1_saved(self, ticket_no: str) -> None:
        """Reflect a successful Timbang 1: new ticket, cleaned form."""
        self.last_ticket_no = ticket_no
        self.reset_form()

    def apply_ticket_closed(
        self,
        ticket_no: str,
        preview: WeightPreview,
        *,
        tare_warning: str = "",
    ) -> None:
        """Reflect a successful Timbang 2 and request a zero return."""
        self.last_ticket_no = ticket_no
        self.preview = preview
        self.tare_warning = tare_warning
        self.selected_ticket_id = None
        self.pending_zero_return = True
        self.stage = STAGE_IN
        self.clear_close_decision()
        self.reset_form()

    # ------------------------------------------------------------------
    # Two layer tolerance, Zero-Net/Override, and VOID dialogs
    # ------------------------------------------------------------------
    def apply_threshold(self, threshold: WeightThreshold | None) -> None:
        """Adopt the two layer tolerance read from ``scale_configs``."""
        self.threshold = threshold

    def begin_close_decision(self, request: CloseRequest) -> None:
        """Open the Zero-Net / Supervisor PIN decision for ``request``."""
        self.close_request = request
        self.pin_input = ""
        self.dialog_error = ""

    def clear_close_decision(self) -> None:
        """Dismiss the Zero-Net / Supervisor PIN decision."""
        self.close_request = None
        self.pin_input = ""
        self.dialog_error = ""

    def begin_void(self, request: VoidRequest) -> None:
        """Open the ``VOID`` reason + Supervisor PIN dialog for ``request``."""
        self.void_request = request
        self.pin_input = ""
        self.void_reason = ""
        self.dialog_error = ""

    def clear_void(self) -> None:
        """Dismiss the ``VOID`` dialog and forget its entries."""
        self.void_request = None
        self.void_reason = ""
        self.pin_input = ""
        self.dialog_error = ""

    def set_pin_input(self, value: str | None) -> None:
        """Store the Supervisor PIN typed in the active dialog."""
        self.pin_input = (value or "").strip()

    def set_void_reason(self, value: str | None) -> None:
        """Store the collapsed ``VOID`` reason typed in the dialog."""
        self.void_reason = " ".join((value or "").split())

    def set_dialog_error(self, message: str) -> None:
        """Store the inline validation message of the active dialog."""
        self.dialog_error = (message or "").strip()

    def apply_ticket_voided(self, ticket_no: str) -> None:
        """Reflect a successful ``VOID`` and clear the selection."""
        self.last_voided_ticket_no = ticket_no
        selected = self.selected_ticket_id
        if selected is not None and (
            self.void_request is not None
            and self.void_request.ticket_id == selected
        ):
            self.selected_ticket_id = None
            self.pending_zero_return = True
        self.clear_void()

    def clear_messages(self) -> None:
        """Clear both the error and the success message."""
        self.error_message = ""
        self.success_message = ""
        self.plugin_notice = ""

    def set_plugin_notice(self, message: str) -> None:
        """Publish the soft warning of the optional hardware plugins.

        A dead camera or an unreachable barrier gate must never fail a ticket,
        so the plugin feedback uses this dedicated attribute instead of
        ``error_message`` (``20-3-weighbridge-hardware.md``).
        """
        self.plugin_notice = (message or "").strip()

    # ------------------------------------------------------------------
    # On screen CCTV preview (Task 5.4.2 + Task J.2)
    # ------------------------------------------------------------------
    def set_camera_available(self, available: bool) -> None:
        """Show or hide the preview cards of the weighing panel.

        Turning the preview off also stops the automatic refresh and drops every
        stored frame, so a station without a CCTV plugin never keeps a stale
        picture on screen (``20-3-weighbridge-hardware.md``).
        """
        self.camera_available = bool(available)
        if self.camera_available:
            return
        self.clear_camera_frames()
        self.camera_roles = ()
        self.camera_auto = False

    def set_camera_roles(self, roles: Iterable[str]) -> None:
        """Publish the camera roles that fire at the active weighing stage.

        Roles outside :data:`CAMERA_ROLES` are ignored and the frames of a role
        that no longer fires (the ``DO`` camera at Timbang 2, for example) are
        dropped so the panel never shows an outdated picture.
        """
        keys = tuple(
            dict.fromkeys(
                key
                for key in (self._camera_role_key(role) for role in roles or ())
                if key in CAMERA_ROLES
            )
        )
        if keys == self.camera_roles:
            return
        self.camera_roles = keys
        for role in tuple(self.camera_frames):
            if role in keys:
                continue
            self.camera_frames.pop(role, None)
            self.camera_statuses.pop(role, None)
            self.camera_errors.pop(role, None)

    def set_camera_stage(self, stage: str) -> None:
        """Point the preview at the cameras of ``stage`` and drop old frames."""
        if stage not in (STAGE_IN, STAGE_OUT):
            raise ValueError(f"Tahap penimbangan '{stage}' tidak dikenal.")
        if stage == self.camera_stage:
            return
        self.camera_stage = stage
        self.clear_camera_frames()

    def apply_camera_frame(self, role: str, payload: bytes, moment: datetime) -> None:
        """Store one preview frame of ``role`` with the clock of its capture."""
        key = self._camera_role_key(role)
        if key not in CAMERA_ROLES:
            raise ValueError(f"Peran kamera '{role}' tidak dikenal.")
        frame = bytes(payload or b"")
        if not frame:
            self.set_camera_error(key, CAMERA_ERROR_TEXT)
            return
        self.camera_frames[key] = frame
        self.camera_errors.pop(key, None)
        self.camera_statuses[key] = CAMERA_STATUS_LABEL.format(
            time=f"{moment:{CAMERA_TIME_FORMAT}}",
            camera=self.camera_role_label(key),
        )

    def set_camera_error(self, role: str, message: str) -> None:
        """Publish a soft preview failure of ``role`` (never ``error_message``).

        A dead camera must not look like a failed ticket, so the preview keeps
        the last good frame and only reports the problem below the picture. An
        empty ``role`` applies the message to every visible card.
        """
        text = (message or "").strip() or CAMERA_ERROR_TEXT
        key = self._camera_role_key(role)
        for target in (key,) if key else self.camera_roles:
            self.camera_errors[target] = text

    def set_camera_auto(self, enabled: bool) -> None:
        """Turn the automatic one second preview refresh on or off."""
        self.camera_auto = bool(enabled) and self.camera_available

    def clear_camera_frames(self) -> None:
        """Forget every preview frame, its clock, and the preview errors."""
        self.camera_frames.clear()
        self.camera_statuses.clear()
        self.camera_errors.clear()

    def signature(self) -> tuple[object, ...]:
        """Hashable snapshot used to repaint only when something changed.

        The dialog text entries (``pin_input``, ``void_reason``,
        ``dialog_error``) are intentionally excluded: they never change the
        main panel, so a keystroke must not repaint the whole screen. The CCTV
        preview fields are included so the one second refresh loop only
        repaints when a new frame really arrived.
        """
        return (
            self.operator_name,
            self.role_label,
            self.stage,
            self.scale_status,
            self.weight_kg,
            self.weight_stable,
            self.zero_band_kg,
            self.plate_number,
            self.driver_name,
            self.partner_id,
            self.material_id,
            self.do_number,
            self.supplier_weight_text,
            self.photo_path,
            tuple(self.partner_options),
            tuple(self.material_options),
            tuple(self.open_tickets),
            self.selected_ticket_id,
            self.last_ticket_no,
            self.last_voided_ticket_no,
            self.preview,
            self.tare_warning,
            self.threshold,
            self.close_request,
            self.void_request,
            self.pending_zero_return,
            self.is_busy,
            self.error_message,
            self.success_message,
            self.plugin_notice,
            self.camera_available,
            self.camera_stage,
            self.camera_roles,
            tuple(sorted(self.camera_errors.items())),
            tuple(
                (role, len(frame), self.camera_statuses.get(role, ""))
                for role, frame in sorted(self.camera_frames.items())
            ),
            self.camera_auto,
        )

    @staticmethod
    def _choice_id(raw_value: str, label: str) -> int | None:
        """Convert a dropdown key into a primary key (or ``None``)."""
        if not raw_value:
            return None
        try:
            return int(raw_value)
        except ValueError as exc:
            raise ValueError(f"Pilihan {label} tidak valid.") from exc


