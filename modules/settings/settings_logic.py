"""Business rules of the Settings module.

The Logic layer is 100% headless: it imports ``sqlalchemy`` and the ``models`` but
never ``flet``, so every rule below is unit tested with ``pytest`` without a GUI
window (``.cline/rules/02-architecture-mvvc.md``).

Scope (``20-1-app-blueprint.md``, Task T1.2.1):

* validate and persist the ``scale_configs`` row: indicator port + baudrate, the
  shared image directory and the four load cell parameters,
* validate and persist the optional hardware plugin block (Task T4.1.1): the
  CCTV / barrier gate / RFID-ANPR enable flags plus their ``http(s)`` endpoint
  URLs, so the weighing coordinator can drive those devices,
* compute the two layer tolerance figures with ``Decimal`` only::

      margin_error  = loadcell_count * loadcell_capacity_kg * error_percent / 100
      valid_threshold = min_net_weight_kg + margin_error

* export a portable JSON backup (``File > Export Backup Data``) - the active
  database variant is PostgreSQL (``05-2``), so a single ``.db`` file copy is not
  possible; the dump is backend agnostic and keeps ``Decimal``/``datetime`` safe,
* change the password of the signed in account (``File > Ganti Password``).

Every validation failure raises ``ValueError`` with an Indonesian message; the
``_mutate()`` wrapper of :class:`core.base_logic.BaseLogic` rolls the transaction
back and publishes the message on ``state.error_message``.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from core import security
from core.base_logic import BaseLogic
from core.config import PROJECT_ROOT, Settings, get_settings
from core.exceptions import BackupError
from models.auth import User
from models.base import Base
from models.master import (
    DEFAULT_BAUDRATE,
    DEFAULT_COM_PORT,
    DEFAULT_LOADCELL_CAPACITY_KG,
    DEFAULT_LOADCELL_COUNT,
    DEFAULT_LOADCELL_ERROR_PERCENT,
    DEFAULT_MIN_NET_WEIGHT_KG,
    ScaleConfig,
)
from models.transaction import AuditLog
from modules.settings.settings_state import (
    BAUDRATE_OPTIONS,
    FIELD_BASE_IMAGE_URL,
    FIELD_BAUDRATE,
    FIELD_CCTV_IN_URL,
    FIELD_CCTV_OUT_URL,
    FIELD_COM_PORT,
    FIELD_GATE_ENDPOINT_URL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    FIELD_RFID_ANPR_ENDPOINT,
    PLUGIN_TOGGLES,
    TOGGLE_CCTV_ENABLED,
    TOGGLE_GATE_ENABLED,
    TOGGLE_RFID_ANPR_ENABLED,
    SettingsState,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_CHANGE_PASSWORD",
    "ACTION_EXPORT_BACKUP",
    "ACTION_UPDATE_SETTINGS",
    "ALLOWED_BAUDRATES",
    "BACKUP_SCHEMA_VERSION",
    "BackupResult",
    "SettingsLogic",
    "calculate_margin_error_kg",
    "calculate_valid_threshold_kg",
    "default_form_values",
    "format_decimal_text",
    "normalise_base_image_url",
    "normalise_com_port",
    "normalise_endpoint_url",
    "parse_amount",
    "parse_baudrate",
    "parse_count",
    "slugify",
]

# --- Audit trail -------------------------------------------------------------
ACTION_UPDATE_SETTINGS: Final = "UPDATE_SETTINGS"
ACTION_EXPORT_BACKUP: Final = "EXPORT_BACKUP"
ACTION_CHANGE_PASSWORD: Final = "CHANGE_PASSWORD"
AUDIT_TARGET_TABLE: Final = "scale_configs"
AUDIT_TARGET_USER: Final = "users"
AUDIT_TARGET_DATABASE: Final = "database"

# --- Backup ------------------------------------------------------------------
BACKUP_SCHEMA_VERSION: Final = 1
BACKUP_DIRECTORY_NAME: Final = "backups"
BACKUP_FILE_PREFIX: Final = "backup"
BACKUP_FILE_SUFFIX: Final = ".json"

# --- Numeric policy ----------------------------------------------------------
AMOUNT_QUANTUM: Final = Decimal("0.01")
PERCENT_QUANTUM: Final = Decimal("0.0001")
PERCENT_DIVISOR: Final = Decimal("100")
ALLOWED_BAUDRATES: Final[tuple[int, ...]] = tuple(
    int(option) for option in BAUDRATE_OPTIONS
)
MIN_LOADCELL_COUNT: Final = 1
MAX_LOADCELL_COUNT: Final = 32
MAX_LOADCELL_CAPACITY_KG: Final = Decimal("1000000.00")
MAX_LOADCELL_ERROR_PERCENT: Final = Decimal("100")

_COM_PORT_PATTERN: Final = re.compile(r"^COM(?P<number>\d{1,3})$")
_POSIX_TTY_PATTERN: Final = re.compile(r"^/dev/tty[A-Za-z0-9._-]+$")
_WINDOWS_ABSOLUTE_PATTERN: Final = re.compile(r"^[A-Za-z]:[\\/]")
_SLUG_PATTERN: Final = re.compile(r"[^a-z0-9]+")
_HTTP_URL_PREFIXES: Final = ("http://", "https://")
MAX_ENDPOINT_LENGTH: Final = 255

# --- Indonesian messages -----------------------------------------------------
ERROR_COM_PORT_EMPTY: Final = "Port COM wajib diisi, contoh COM3."
ERROR_COM_PORT_INVALID: Final = (
    "Format Port COM tidak valid. Gunakan COM1 sampai COM256 (contoh COM3)."
)
ERROR_BAUDRATE_INVALID: Final = (
    "Baudrate harus salah satu dari 1200, 2400, 4800, 9600, 19200, 38400, "
    "57600, atau 115200."
)
ERROR_BASE_IMAGE_URL: Final = (
    "Folder penyimpanan foto harus berupa path absolut (contoh D:/timbang/images "
    "atau //server/share) atau URL http."
)
ERROR_CAPACITY_POSITIVE: Final = (
    "Kapasitas per load cell harus lebih besar dari nol."
)
ERROR_CAPACITY_TOO_LARGE: Final = (
    "Kapasitas per load cell tidak wajar (maksimal 1.000.000 kg)."
)
ERROR_PERCENT_RANGE: Final = (
    "Persentase error load cell harus bernilai antara 0 dan 100 %."
)
ERROR_MIN_NET_NEGATIVE: Final = "Minimal muatan diterima tidak boleh negatif."
ERROR_NOT_LOGGED_IN: Final = (
    "Silakan login terlebih dahulu untuk mengganti password."
)
ERROR_CURRENT_PASSWORD_REQUIRED: Final = "Password lama wajib diisi."
ERROR_NEW_PASSWORD_REQUIRED: Final = "Password baru wajib diisi."
ERROR_PASSWORD_MISMATCH: Final = "Konfirmasi password baru tidak sama."
ERROR_PASSWORD_UNCHANGED: Final = (
    "Password baru harus berbeda dari password lama."
)
ERROR_CURRENT_PASSWORD_WRONG: Final = "Password lama salah."
ERROR_UNKNOWN_ACCOUNT: Final = "Akun pengguna tidak ditemukan."
ERROR_INACTIVE_ACCOUNT: Final = (
    "Akun pengguna tidak aktif. Hubungi Admin atau Supervisor."
)
ERROR_PASSWORD_CHANGE_FAILED: Final = "Password gagal diganti. Silakan coba lagi."
ERROR_ENDPOINT_INVALID: Final = (
    "{label} harus berupa URL http:// atau https:// yang valid."
)
ERROR_ENDPOINT_TOO_LONG: Final = (
    "{label} terlalu panjang (maksimal 255 karakter)."
)
ERROR_CCTV_URL_REQUIRED: Final = (
    "Aktifkan CCTV memerlukan minimal satu URL snapshot kamera masuk atau keluar."
)
ERROR_GATE_ENDPOINT_REQUIRED: Final = (
    "Aktifkan barrier gate memerlukan endpoint HTTP palang otomatis."
)
ERROR_RFID_ANPR_ENDPOINT_REQUIRED: Final = (
    "Aktifkan RFID/ANPR memerlukan endpoint HTTP layanan pembaca."
)

# --- Hardware plugin endpoint labels (Task T4.1.1) ---------------------------
PLUGIN_URL_LABELS: Final[dict[str, str]] = {
    FIELD_CCTV_IN_URL: "URL snapshot kamera masuk",
    FIELD_CCTV_OUT_URL: "URL snapshot kamera keluar",
    FIELD_GATE_ENDPOINT_URL: "Endpoint barrier gate",
    FIELD_RFID_ANPR_ENDPOINT: "Endpoint RFID/ANPR",
}

SUCCESS_SETTINGS_SAVED: Final = (
    "Pengaturan timbangan berhasil disimpan. Port serial baru berlaku setelah "
    "aplikasi dijalankan ulang."
)
SUCCESS_PASSWORD_CHANGED: Final = "Password berhasil diganti."


@dataclass(frozen=True, slots=True)
class BackupResult:
    """Outcome of one ``File > Export Backup Data`` run."""

    path: Path
    table_counts: dict[str, int]
    created_at: datetime

    @property
    def file_name(self) -> str:
        """Name of the written backup file."""
        return self.path.name

    @property
    def total_rows(self) -> int:
        """Total number of exported rows across every table."""
        return sum(self.table_counts.values())


def parse_amount(raw: str | None, label: str) -> Decimal:
    """Parse ``raw`` into a ``Decimal`` (``50.000,50`` and ``50000.50`` work).

    The comma is always treated as the decimal separator, so ``50.000`` means
    fifty kilograms while ``50.000,00`` means fifty thousand kilograms.
    """
    text = (raw or "").strip().replace(" ", "").replace("\u00a0", "")
    if not text:
        raise ValueError(f"{label} wajib diisi.")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"{label} harus berupa angka yang valid.") from exc
    if not value.is_finite():
        raise ValueError(f"{label} harus berupa angka yang valid.")
    return value


def parse_count(
    raw: str | None,
    label: str,
    *,
    minimum: int,
    maximum: int,
) -> int:
    """Parse ``raw`` into an ``int`` inside ``[minimum, maximum]``."""
    text = (raw or "").strip()
    if not text:
        raise ValueError(f"{label} wajib diisi.")
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(f"{label} harus berupa bilangan bulat.") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{label} harus bernilai antara {minimum} dan {maximum}.")
    return value


def normalise_com_port(raw: str | None) -> str:
    """Validate and normalise the indicator serial port name."""
    text = (raw or "").strip()
    if not text:
        raise ValueError(ERROR_COM_PORT_EMPTY)
    upper = text.upper()
    match = _COM_PORT_PATTERN.match(upper)
    if match is not None:
        if 1 <= int(match.group("number")) <= 256:
            return upper
        raise ValueError(ERROR_COM_PORT_INVALID)
    if _POSIX_TTY_PATTERN.match(text):
        return text
    raise ValueError(ERROR_COM_PORT_INVALID)


def parse_baudrate(raw: str | None) -> int:
    """Validate the baudrate against the supported serial speeds."""
    text = (raw or "").strip()
    if not text or not text.isdigit():
        raise ValueError(ERROR_BAUDRATE_INVALID)
    value = int(text)
    if value not in ALLOWED_BAUDRATES:
        raise ValueError(ERROR_BAUDRATE_INVALID)
    return value


def normalise_base_image_url(raw: str | None) -> str | None:
    """Return a trimmed absolute path/URL, or ``None`` when left empty."""
    text = (raw or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if (
        lowered.startswith(("http://", "https://", "//", "\\\\"))
        or text.startswith("/")
        or _WINDOWS_ABSOLUTE_PATTERN.match(text)
    ):
        return text
    raise ValueError(ERROR_BASE_IMAGE_URL)


def normalise_endpoint_url(raw: str | None, label: str) -> str | None:
    """Return a trimmed ``http(s)`` endpoint, or ``None`` when left empty.

    Optional hardware plugins are reached over HTTP (``20-3``), so anything
    else is rejected with an Indonesian message that names the field.
    """
    text = (raw or "").strip()
    if not text:
        return None
    if len(text) > MAX_ENDPOINT_LENGTH:
        raise ValueError(ERROR_ENDPOINT_TOO_LONG.format(label=label))
    if not text.lower().startswith(_HTTP_URL_PREFIXES):
        raise ValueError(ERROR_ENDPOINT_INVALID.format(label=label))
    return text


def calculate_margin_error_kg(
    loadcell_count: int,
    capacity_kg: Decimal,
    error_percent: Decimal,
) -> Decimal:
    """Return ``count * capacity * percent / 100`` rounded to 0.01 kg."""
    count = int(loadcell_count)
    if count < 0:
        raise ValueError("Jumlah load cell tidak boleh negatif.")
    margin = (
        Decimal(count)
        * Decimal(capacity_kg)
        * (Decimal(error_percent) / PERCENT_DIVISOR)
    )
    return margin.quantize(AMOUNT_QUANTUM, rounding=ROUND_HALF_UP)


def calculate_valid_threshold_kg(
    min_net_weight_kg: Decimal,
    margin_error_kg: Decimal,
) -> Decimal:
    """Return ``min_net_weight + margin_error`` rounded to 0.01 kg."""
    threshold = Decimal(min_net_weight_kg) + Decimal(margin_error_kg)
    return threshold.quantize(AMOUNT_QUANTUM, rounding=ROUND_HALF_UP)


def format_decimal_text(value: Decimal | int | None) -> str:
    """Render a stored amount as plain text for the form (``50000.00``)."""
    if value is None:
        return ""
    return f"{Decimal(str(value)):f}"


def slugify(text: str | None) -> str:
    """Return a lowercase file name safe slug (``Jembatan Timbang``)."""
    cleaned = _SLUG_PATTERN.sub("-", (text or "").lower()).strip("-")
    return cleaned or "data"


def default_form_values(settings: Settings | None = None) -> dict[str, str]:
    """Return the factory defaults of the Settings form."""
    resolved = settings if settings is not None else get_settings()
    return {
        FIELD_COM_PORT: resolved.scale_com_port.strip() or DEFAULT_COM_PORT,
        FIELD_BAUDRATE: str(resolved.scale_baudrate or DEFAULT_BAUDRATE),
        FIELD_BASE_IMAGE_URL: (resolved.base_image_url or "").strip(),
        FIELD_LOADCELL_COUNT: str(DEFAULT_LOADCELL_COUNT),
        FIELD_LOADCELL_CAPACITY_KG: format_decimal_text(
            DEFAULT_LOADCELL_CAPACITY_KG
        ),
        FIELD_LOADCELL_ERROR_PERCENT: format_decimal_text(
            DEFAULT_LOADCELL_ERROR_PERCENT
        ),
        FIELD_MIN_NET_WEIGHT_KG: format_decimal_text(DEFAULT_MIN_NET_WEIGHT_KG),
        FIELD_CCTV_IN_URL: "",
        FIELD_CCTV_OUT_URL: "",
        FIELD_GATE_ENDPOINT_URL: "",
        FIELD_RFID_ANPR_ENDPOINT: "",
    }


def _to_jsonable(value: Any) -> Any:
    """Convert a database value into something :mod:`json` can serialise."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    return value


def _insert_audit(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    details: str,
    target_table: str | None = None,
    target_id: int | None = None,
) -> bool:
    """Insert one ``AuditLog`` row and flush it in the active transaction."""
    session.add(
        AuditLog(
            user_id=user_id,
            action=action,
            target_table=target_table,
            target_id=target_id,
            details=details,
        )
    )
    session.flush()
    return True


class SettingsLogic(BaseLogic):
    """Validates, persists, and reports the weighbridge configuration."""

    def __init__(
        self,
        state: SettingsState | None = None,
        session: Session | None = None,
    ) -> None:
        super().__init__(state, session)

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------
    def _require_state(self) -> SettingsState:
        """Return the typed state or explain why nothing can be computed."""
        if not isinstance(self.state, SettingsState):
            raise ValueError("State modul Settings belum siap.")
        return self.state

    # ------------------------------------------------------------------
    # Reading the stored configuration
    # ------------------------------------------------------------------
    def load_config(self) -> ScaleConfig | None:
        """Load the active ``scale_configs`` row into the form."""
        state = self._require_state()
        row = self._read(self._select_config)
        if row is None:
            state.load_values(default_form_values(), config_id=None)
            state.load_toggles({})
            logger.info("Tabel scale_configs masih kosong; form memakai default")
        else:
            state.load_values(self._form_values_from(row), config_id=row.id)
            state.load_toggles(self._toggle_values_from(row))
        self.preview_thresholds()
        return row

    @staticmethod
    def _select_config(session: Session) -> ScaleConfig | None:
        """Return the lowest id ``ScaleConfig`` row, or ``None`` when empty."""
        statement = select(ScaleConfig).order_by(ScaleConfig.id.asc()).limit(1)
        return session.scalars(statement).first()

    @staticmethod
    def _form_values_from(config: ScaleConfig) -> dict[str, str]:
        """Map a stored configuration onto the text form of the state."""
        return {
            FIELD_COM_PORT: config.com_port,
            FIELD_BAUDRATE: str(config.baudrate),
            FIELD_BASE_IMAGE_URL: config.base_image_url or "",
            FIELD_LOADCELL_COUNT: str(config.loadcell_count),
            FIELD_LOADCELL_CAPACITY_KG: format_decimal_text(
                config.loadcell_capacity_kg
            ),
            FIELD_LOADCELL_ERROR_PERCENT: format_decimal_text(
                config.loadcell_error_percent
            ),
            FIELD_MIN_NET_WEIGHT_KG: format_decimal_text(
                config.min_net_weight_kg
            ),
            FIELD_CCTV_IN_URL: config.cctv_in_url or "",
            FIELD_CCTV_OUT_URL: config.cctv_out_url or "",
            FIELD_GATE_ENDPOINT_URL: config.gate_endpoint_url or "",
            FIELD_RFID_ANPR_ENDPOINT: config.rfid_anpr_endpoint or "",
        }

    @staticmethod
    def _toggle_values_from(config: ScaleConfig) -> dict[str, bool]:
        """Map the stored plugin flags onto the state switches."""
        return {
            TOGGLE_CCTV_ENABLED: bool(config.cctv_enabled),
            TOGGLE_GATE_ENABLED: bool(config.gate_enabled),
            TOGGLE_RFID_ANPR_ENABLED: bool(config.rfid_anpr_enabled),
        }

    # ------------------------------------------------------------------
    # Two layer tolerance calculation
    # ------------------------------------------------------------------
    def _threshold_values(self) -> dict[str, Any]:
        """Parse the four calculation inputs and compute both thresholds."""
        state = self._require_state()
        count = parse_count(
            state.input_value(FIELD_LOADCELL_COUNT),
            "Jumlah load cell",
            minimum=MIN_LOADCELL_COUNT,
            maximum=MAX_LOADCELL_COUNT,
        )
        capacity = parse_amount(
            state.input_value(FIELD_LOADCELL_CAPACITY_KG),
            "Kapasitas per load cell",
        )
        if capacity <= 0:
            raise ValueError(ERROR_CAPACITY_POSITIVE)
        if capacity > MAX_LOADCELL_CAPACITY_KG:
            raise ValueError(ERROR_CAPACITY_TOO_LARGE)
        percent = parse_amount(
            state.input_value(FIELD_LOADCELL_ERROR_PERCENT),
            "Persentase error load cell",
        )
        if percent < 0 or percent > MAX_LOADCELL_ERROR_PERCENT:
            raise ValueError(ERROR_PERCENT_RANGE)
        min_net = parse_amount(
            state.input_value(FIELD_MIN_NET_WEIGHT_KG),
            "Minimal muatan diterima",
        )
        if min_net < 0:
            raise ValueError(ERROR_MIN_NET_NEGATIVE)

        margin = calculate_margin_error_kg(count, capacity, percent)
        return {
            "loadcell_count": count,
            "loadcell_capacity_kg": capacity.quantize(AMOUNT_QUANTUM),
            "loadcell_error_percent": percent.quantize(PERCENT_QUANTUM),
            "min_net_weight_kg": min_net.quantize(AMOUNT_QUANTUM),
            "margin_error_kg": margin,
            "valid_threshold_kg": calculate_valid_threshold_kg(min_net, margin),
        }

    def preview_thresholds(self) -> tuple[Decimal, Decimal] | None:
        """Recompute the read-only summary from the current form values."""
        state = self._require_state()
        try:
            values = self._threshold_values()
        except ValueError as exc:
            state.clear_thresholds(str(exc))
            return None
        margin = Decimal(values["margin_error_kg"])
        threshold = Decimal(values["valid_threshold_kg"])
        state.set_thresholds(margin, threshold)
        return margin, threshold

    # ------------------------------------------------------------------
    # Saving the configuration
    # ------------------------------------------------------------------
    def _validated_payload(self) -> dict[str, Any]:
        """Validate every form field and return the persistable payload."""
        state = self._require_state()
        values = self._threshold_values()
        values["com_port"] = normalise_com_port(
            state.input_value(FIELD_COM_PORT)
        )
        values["baudrate"] = parse_baudrate(state.input_value(FIELD_BAUDRATE))
        values["base_image_url"] = normalise_base_image_url(
            state.input_value(FIELD_BASE_IMAGE_URL)
        )
        for field, label in PLUGIN_URL_LABELS.items():
            values[field] = normalise_endpoint_url(state.input_value(field), label)
        toggles = state.toggle_values()
        self._validate_plugin_toggles(toggles, values)
        values.update(toggles)
        return values

    @staticmethod
    def _validate_plugin_toggles(
        toggles: dict[str, bool],
        values: dict[str, Any],
    ) -> None:
        """Reject an enabled plugin that has no endpoint to talk to."""
        if toggles[TOGGLE_CCTV_ENABLED] and not (
            values[FIELD_CCTV_IN_URL] or values[FIELD_CCTV_OUT_URL]
        ):
            raise ValueError(ERROR_CCTV_URL_REQUIRED)
        if toggles[TOGGLE_GATE_ENABLED] and not values[FIELD_GATE_ENDPOINT_URL]:
            raise ValueError(ERROR_GATE_ENDPOINT_REQUIRED)
        if (
            toggles[TOGGLE_RFID_ANPR_ENABLED]
            and not values[FIELD_RFID_ANPR_ENDPOINT]
        ):
            raise ValueError(ERROR_RFID_ANPR_ENDPOINT_REQUIRED)

    def save_settings(self, user_id: int | None = None) -> bool:
        """Persist the validated form; return ``False`` when it is rejected."""
        state = self._require_state()
        self._clear_messages()
        try:
            payload = self._validated_payload()
        except ValueError as exc:
            state.clear_thresholds(str(exc))
            self._set_error(str(exc))
            return False
        state.set_thresholds(
            Decimal(payload["margin_error_kg"]),
            Decimal(payload["valid_threshold_kg"]),
        )
        saved_id = self._mutate(
            lambda session: self._persist_config(session, payload, user_id)
        )
        if saved_id is None:
            return False
        state.scale_config_id = saved_id
        self._set_success(SUCCESS_SETTINGS_SAVED)
        logger.info("Pengaturan timbangan disimpan oleh user_id=%s", user_id)
        return True

    def _persist_config(
        self,
        session: Session,
        payload: dict[str, Any],
        user_id: int | None,
    ) -> int:
        """Create or update the ``scale_configs`` row plus its audit entry."""
        config = self._select_config(session)
        if config is None:
            config = ScaleConfig()
            session.add(config)
        config.com_port = payload["com_port"]
        config.baudrate = payload["baudrate"]
        config.base_image_url = payload["base_image_url"]
        config.loadcell_count = payload["loadcell_count"]
        config.loadcell_capacity_kg = payload["loadcell_capacity_kg"]
        config.loadcell_error_percent = payload["loadcell_error_percent"]
        config.min_net_weight_kg = payload["min_net_weight_kg"]
        for field in PLUGIN_URL_LABELS:
            setattr(config, field, payload[field])
        for toggle in PLUGIN_TOGGLES:
            setattr(config, toggle, bool(payload[toggle]))
        session.flush()
        _insert_audit(
            session,
            user_id=user_id,
            action=ACTION_UPDATE_SETTINGS,
            details=(
                f"Konfigurasi timbangan {config.com_port}@{config.baudrate}, "
                f"ambang batas valid {payload['valid_threshold_kg']} kg, "
                f"plugin aktif: {self._active_plugin_label(payload) or '-'}."
            ),
            target_table=AUDIT_TARGET_TABLE,
            target_id=config.id,
        )
        return config.id

    @staticmethod
    def _active_plugin_label(payload: dict[str, Any]) -> str:
        """Return the comma separated names of the enabled plugins."""
        labels = {
            TOGGLE_CCTV_ENABLED: "CCTV",
            TOGGLE_GATE_ENABLED: "Barrier Gate",
            TOGGLE_RFID_ANPR_ENABLED: "RFID/ANPR",
        }
        return ", ".join(
            label for toggle, label in labels.items() if payload.get(toggle)
        )

    # ------------------------------------------------------------------
    # File > Export Backup Data
    # ------------------------------------------------------------------
    def export_backup(
        self,
        destination_dir: str | Path | None = None,
        *,
        user_id: int | None = None,
    ) -> BackupResult:
        """Write a portable JSON snapshot of every table to ``destination_dir``.

        The dump is backend agnostic (``05-2-db-postgresql.md``): a PostgreSQL
        server cannot be copied into a single ``.db`` file, so the rows are
        exported as JSON with ``Decimal`` -> string and ``datetime`` -> ISO 8601.
        ``OSError`` while writing is raised as :class:`core.exceptions.BackupError`
        after publishing an Indonesian ``state.error_message``.
        """
        state = self._require_state()
        settings = get_settings()
        created_at = datetime.now().astimezone()
        tables = self._read(self._dump_tables)
        target_dir = self._resolve_backup_dir(destination_dir, settings)
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            path = self._unique_path(target_dir, created_at)
            payload = {
                "application": settings.app_name,
                "schema_version": BACKUP_SCHEMA_VERSION,
                "generated_at": created_at.isoformat(timespec="seconds"),
                "tables": tables,
            }
            path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.error(
                "Berkas cadangan gagal ditulis: %s", exc.__class__.__name__
            )
            self._set_error(
                "Gagal membuat berkas cadangan data. Periksa folder tujuan "
                "backup dan izin aksesnya."
            )
            raise BackupError(
                "Gagal membuat berkas cadangan data.", details=str(exc)
            ) from exc

        counts = {name: len(rows) for name, rows in tables.items()}
        result = BackupResult(
            path=path, table_counts=counts, created_at=created_at
        )
        state.last_backup_name = result.file_name
        self._record_audit(
            user_id,
            ACTION_EXPORT_BACKUP,
            f"Backup {result.total_rows} baris data ke {result.file_name}.",
            target_table=AUDIT_TARGET_DATABASE,
        )
        self._set_success(f"Backup data berhasil dibuat: {result.file_name}.")
        logger.info("Backup data dibuat di %s", path)
        return result

    @staticmethod
    def _dump_tables(session: Session) -> dict[str, list[dict[str, Any]]]:
        """Return every table of :class:`models.base.Base` as JSON ready rows."""
        dump: dict[str, list[dict[str, Any]]] = {}
        for table in Base.metadata.sorted_tables:
            rows = session.execute(select(table)).mappings().all()
            dump[table.name] = [
                {key: _to_jsonable(value) for key, value in row.items()}
                for row in rows
            ]
        return dump

    @staticmethod
    def _resolve_backup_dir(
        destination_dir: str | Path | None,
        settings: Settings,
    ) -> Path:
        """Return the explicit target directory or the configured default."""
        if destination_dir is not None:
            return Path(destination_dir)
        configured = (settings.backup_dir or "").strip()
        if configured:
            return Path(configured)
        return PROJECT_ROOT / BACKUP_DIRECTORY_NAME

    @staticmethod
    def _unique_path(target_dir: Path, created_at: datetime) -> Path:
        """Return a not yet existing ``backup-<app>-<timestamp>.json`` path."""
        slug = slugify(get_settings().app_name)
        stem = f"{BACKUP_FILE_PREFIX}-{slug}-{created_at:%Y%m%d-%H%M%S}"
        candidate = target_dir / f"{stem}{BACKUP_FILE_SUFFIX}"
        counter = 1
        while candidate.exists():
            counter += 1
            candidate = target_dir / f"{stem}-{counter}{BACKUP_FILE_SUFFIX}"
        return candidate

    # ------------------------------------------------------------------
    # File > Ganti Password
    # ------------------------------------------------------------------
    def change_password(
        self,
        user_id: int | None,
        current_password: str | None,
        new_password: str | None,
        confirm_password: str | None,
    ) -> bool:
        """Change the password of ``user_id``; ``False`` when rejected.

        Validation order mirrors the operator experience: session, empty
        fields, password policy, confirmation, then the stored digest check.
        """
        state = self._require_state()
        state.clear_password_messages()
        if user_id is None:
            state.password_error_message = ERROR_NOT_LOGGED_IN
            return False
        try:
            current = (current_password or "").strip()
            new = (new_password or "").strip()
            confirm = (confirm_password or "").strip()
            if not current:
                raise ValueError(ERROR_CURRENT_PASSWORD_REQUIRED)
            if not new:
                raise ValueError(ERROR_NEW_PASSWORD_REQUIRED)
            security.validate_password(new)
            if new != confirm:
                raise ValueError(ERROR_PASSWORD_MISMATCH)
            if new == current:
                raise ValueError(ERROR_PASSWORD_UNCHANGED)
        except ValueError as exc:
            state.password_error_message = str(exc)
            return False

        changed = self._mutate(
            lambda session: self._persist_password(session, user_id, current, new)
        )
        if changed is None:
            state.password_error_message = (
                state.error_message or ERROR_PASSWORD_CHANGE_FAILED
            )
            state.error_message = ""
            return False
        state.clear_password_secrets()
        state.password_success_message = SUCCESS_PASSWORD_CHANGED
        logger.info("Password user_id=%s berhasil diganti", user_id)
        return True

    def _persist_password(
        self,
        session: Session,
        user_id: int,
        current_password: str,
        new_password: str,
    ) -> bool:
        """Verify the old digest, store the new one, and audit the change."""
        user = session.get(User, user_id)
        if user is None:
            raise ValueError(ERROR_UNKNOWN_ACCOUNT)
        if not user.is_active:
            raise ValueError(ERROR_INACTIVE_ACCOUNT)
        if not user.verify_password(current_password):
            raise ValueError(ERROR_CURRENT_PASSWORD_WRONG)
        user.set_password(new_password)
        session.flush()
        _insert_audit(
            session,
            user_id=user_id,
            action=ACTION_CHANGE_PASSWORD,
            details="Password diubah melalui menu File > Ganti Password.",
            target_table=AUDIT_TARGET_USER,
            target_id=user_id,
        )
        return True

    # ------------------------------------------------------------------
    # Audit helper
    # ------------------------------------------------------------------
    def _record_audit(
        self,
        user_id: int | None,
        action: str,
        details: str,
        *,
        target_table: str | None = None,
        target_id: int | None = None,
    ) -> None:
        """Write an audit row; a failure never blocks the user action."""
        result = self._mutate(
            lambda session: _insert_audit(
                session,
                user_id=user_id,
                action=action,
                details=details,
                target_table=target_table,
                target_id=target_id,
            )
        )
        if result is None:
            logger.warning(
                "Audit '%s' gagal disimpan (user_id=%s).", action, user_id
            )
            self._clear_messages()






