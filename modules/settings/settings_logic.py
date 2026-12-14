"""Business rules of the Settings module.

The Logic layer is 100% headless: it imports ``sqlalchemy`` and the ``models`` but
never ``flet``, so every rule below is unit tested with ``pytest`` without a GUI
window (``.cline/rules/02-architecture-mvvc.md``).

Scope (``20-1-app-blueprint.md``, Task T1.2.1):

* validate and persist the ``scale_configs`` row: indicator port + baudrate, the
  shared image directory and the four load cell parameters,
* validate and persist the optional hardware plugin block (Task T4.1.1): the
  CCTV / barrier gate / RFID-ANPR enable flags plus the ``http(s)`` endpoint
  URLs, so the weighing coordinator can drive those devices,
* manage the role based cameras (Task 5.5.2): ``PLATE``, ``LOAD``, and ``DO``
  rows of the ``cameras`` table, each with its own source, trigger stage, and
  timeout, plus a headless ``Uji Koneksi`` snapshot test,
* manage the accounts of the ``users`` table (Task 5.6.1): create/update,
  activate/deactivate (soft delete), password and PIN resets, a unique
  lowercase login name, and the guards that keep the signed in account and the
  last active Administrator usable,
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

import asyncio
import base64
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core import security
from core.base_logic import BaseLogic
from core.config import PROJECT_ROOT, Settings, get_settings
from core.exceptions import BackupError, PluginError
from hardware.plugins.base import STAGE_IN
from hardware.plugins.camera_source import CameraGrabber, MultiSourceGrabber
from hardware.plugins.camera_spec import CameraSpec
from hardware.plugins.cctv_plugin import CctvPlugin
from models.auth import User, UserRole
from models.base import Base
from models.master import (
    DEFAULT_BAUDRATE,
    DEFAULT_CAMERA_TIMEOUT_S,
    DEFAULT_COM_PORT,
    DEFAULT_DATA_BITS,
    DEFAULT_FLOW_CONTROL,
    DEFAULT_LOADCELL_CAPACITY_KG,
    DEFAULT_LOADCELL_COUNT,
    DEFAULT_LOADCELL_ERROR_PERCENT,
    DEFAULT_MIN_NET_WEIGHT_KG,
    DEFAULT_PARITY,
    DEFAULT_STOP_BITS,
    MAX_CAMERA_NAME_LENGTH,
    MAX_CAMERA_SOURCE_LENGTH,
    MAX_CODE_LENGTH,
    Camera,
    CameraRole,
    CameraTrigger,
    ScaleConfig,
    SerialFlowControl,
    SerialParity,
    SerialStopBits,
)
from models.transaction import AuditLog
from modules.settings.settings_state import (
    BAUDRATE_OPTIONS,
    CAMERA_ROLE_LABELS,
    CAMERA_ROLES,
    CAMERA_TRIGGERS,
    DEFAULT_CAMERA_TIMEOUT_TEXT,
    FIELD_BASE_IMAGE_URL,
    FIELD_BAUDRATE,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_ROLE,
    FIELD_CAMERA_SOURCE,
    FIELD_CAMERA_TIMEOUT,
    FIELD_CAMERA_TRIGGER,
    FIELD_COM_PORT,
    FIELD_DATA_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_GATE_ENDPOINT_URL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    FIELD_PARITY,
    FIELD_RFID_ANPR_ENDPOINT,
    FIELD_STOP_BITS,
    FIELD_USER_CONFIRM,
    FIELD_USER_FULL_NAME,
    FIELD_USER_PASSWORD,
    FIELD_USER_PIN,
    FIELD_USER_ROLE,
    FIELD_USER_USERNAME,
    PLUGIN_TOGGLES,
    ROLE_ADMIN,
    ROLE_LABELS,
    ROLE_SUPERVISOR,
    TOGGLE_CCTV_ENABLED,
    TOGGLE_GATE_ENABLED,
    TOGGLE_RFID_ANPR_ENABLED,
    CameraRow,
    SettingsState,
    UserRow,
)


logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_CHANGE_PASSWORD",
    "ACTION_CREATE_USER",
    "ACTION_DELETE_CAMERA",
    "ACTION_DISABLE_USER",
    "ACTION_ENABLE_USER",
    "ACTION_EXPORT_BACKUP",
    "ACTION_SAVE_CAMERA",
    "ACTION_UPDATE_SETTINGS",
    "ACTION_UPDATE_USER",
    "ALLOWED_BAUDRATES",
    "ALLOWED_DATA_BITS",
    "ALLOWED_FLOW_CONTROLS",
    "ALLOWED_PARITIES",
    "ALLOWED_STOP_BITS",
    "BACKUP_SCHEMA_VERSION",
    "BackupResult",
    "CAMERA_DEVICE_PREFIXES",
    "CAMERA_SOURCE_PREFIXES",
    "MAX_CAMERA_DEVICE_INDEX",
    "ScaleConnection",
    "SettingsLogic",
    "calculate_margin_error_kg",
    "calculate_valid_threshold_kg",
    "default_form_values",
    "format_decimal_text",
    "normalise_base_image_url",
    "normalise_camera_code",
    "normalise_camera_name",
    "normalise_camera_source",
    "normalise_com_port",
    "normalise_endpoint_url",
    "normalise_user_full_name",
    "normalise_username",
    "parse_amount",
    "parse_baudrate",
    "parse_camera_timeout_s",
    "parse_count",
    "parse_data_bits",
    "parse_flow_control",
    "parse_parity",
    "parse_stop_bits",
    "slugify",
    "validate_frame",
    "validate_user_password",
    "validate_user_pin",
]

# --- Audit trail -------------------------------------------------------------
ACTION_UPDATE_SETTINGS: Final = "UPDATE_SETTINGS"
ACTION_EXPORT_BACKUP: Final = "EXPORT_BACKUP"
ACTION_CHANGE_PASSWORD: Final = "CHANGE_PASSWORD"
ACTION_SAVE_CAMERA: Final = "SAVE_CAMERA"
ACTION_DELETE_CAMERA: Final = "DELETE_CAMERA"
ACTION_CREATE_USER: Final = "CREATE_USER"
ACTION_UPDATE_USER: Final = "UPDATE_USER"
ACTION_DISABLE_USER: Final = "DISABLE_USER"
ACTION_ENABLE_USER: Final = "ENABLE_USER"
AUDIT_TARGET_TABLE: Final = "scale_configs"
AUDIT_TARGET_USER: Final = "users"
AUDIT_TARGET_CAMERA: Final = "cameras"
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
ALLOWED_DATA_BITS: Final[tuple[int, ...]] = (5, 6, 7, 8)
ALLOWED_PARITIES: Final[tuple[str, ...]] = tuple(item.value for item in SerialParity)
ALLOWED_STOP_BITS: Final[tuple[str, ...]] = tuple(
    item.value for item in SerialStopBits
)
ALLOWED_FLOW_CONTROLS: Final[tuple[str, ...]] = tuple(
    item.value for item in SerialFlowControl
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
# The CCTV fields accept more than plain HTTP: a DVR channel is served over
# RTSP/RTMP and a commissioning station may use the laptop camera.
CAMERA_SOURCE_PREFIXES: Final[tuple[str, ...]] = (
    "http://",
    "https://",
    "rtsp://",
    "rtsps://",
    "rtmp://",
)
CAMERA_DEVICE_PREFIXES: Final[tuple[str, ...]] = ("webcam:", "device:")
MAX_CAMERA_DEVICE_INDEX: Final = 16
MAX_ENDPOINT_LENGTH: Final = 255
MAX_CAMERA_TIMEOUT_S: Final = Decimal("60")
TIMEOUT_QUANTUM: Final = Decimal("0.01")
_CAMERA_CODE_PATTERN: Final = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")
# The username is stored lowercase so ``F2`` auto-suggest and login stay unique
# regardless of the caps lock key; dots and underscores are the only symbols.
_USERNAME_PATTERN: Final = re.compile(r"^[a-z0-9][a-z0-9._]{2,49}$")
USERNAME_MIN_LENGTH: Final = 3
USERNAME_MAX_LENGTH: Final = 50
MAX_FULL_NAME_LENGTH: Final = 120

# --- Indonesian messages -----------------------------------------------------
ERROR_COM_PORT_EMPTY: Final = "Port COM wajib diisi, contoh COM3."
ERROR_COM_PORT_INVALID: Final = (
    "Format Port COM tidak valid. Gunakan COM1 sampai COM256 (contoh COM3)."
)
ERROR_BAUDRATE_INVALID: Final = (
    "Baudrate harus salah satu dari 1200, 2400, 4800, 9600, 19200, 38400, "
    "57600, atau 115200."
)
ERROR_DATA_BITS_INVALID: Final = (
    "Data bits harus 5, 6, 7, atau 8 (indikator lama biasanya memakai 7)."
)
ERROR_PARITY_INVALID: Final = (
    "Parity harus N (none), E (even), O (odd), M (mark), atau S (space). "
    "Indikator 7-E-1 memakai E."
)
ERROR_STOP_BITS_INVALID: Final = "Stop bits harus 1, 1.5, atau 2."
ERROR_STOP_BITS_COMBINATION: Final = (
    "Stop bits 1.5 hanya dapat dipakai bersama data bits 5."
)
ERROR_FLOW_CONTROL_INVALID: Final = (
    "Flow control harus NONE, XONXOFF, RTSCTS, atau DSRDTR."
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
ERROR_CAMERA_SOURCE_INVALID: Final = (
    "{label} harus berupa URL http(s)://, rtsp://, rtmp://, atau kamera lokal "
    "webcam:0."
)
ERROR_WEBCAM_INDEX_INVALID: Final = (
    "{label} memakai nomor kamera yang tidak valid. Gunakan webcam:0 sampai "
    "webcam:{maximum}."
)
ERROR_CCTV_URL_REQUIRED: Final = (
    "Aktifkan CCTV memerlukan minimal satu kamera aktif yang sudah memiliki "
    "sumber gambar pada daftar kamera di bawah."
)
ERROR_GATE_ENDPOINT_REQUIRED: Final = (
    "Aktifkan barrier gate memerlukan endpoint HTTP palang otomatis."
)
ERROR_RFID_ANPR_ENDPOINT_REQUIRED: Final = (
    "Aktifkan RFID/ANPR memerlukan endpoint HTTP layanan pembaca."
)
ERROR_CAMERA_CODE_REQUIRED: Final = "Kode kamera wajib diisi, contoh CAM-PLAT."
ERROR_CAMERA_CODE_INVALID: Final = (
    "Kode kamera hanya boleh berisi huruf kapital, angka, dan tanda hubung "
    "(maksimal 20 karakter, contoh CAM-PLAT)."
)
ERROR_CAMERA_NAME_REQUIRED: Final = "Nama kamera wajib diisi."
ERROR_CAMERA_NAME_TOO_LONG: Final = (
    "Nama kamera terlalu panjang (maksimal 120 karakter)."
)
ERROR_CAMERA_ROLE_INVALID: Final = (
    "Peran kamera harus PLATE, LOAD, atau DO."
)
ERROR_CAMERA_TRIGGER_INVALID: Final = (
    "Pemicu kamera harus IN, OUT, atau BOTH."
)
ERROR_CAMERA_TIMEOUT_INVALID: Final = (
    "Batas waktu potret harus berupa angka lebih besar dari 0 detik."
)
ERROR_CAMERA_TIMEOUT_RANGE: Final = (
    "Batas waktu potret maksimal 60 detik."
)
ERROR_CAMERA_NOT_FOUND: Final = (
    "Kamera yang dipilih tidak ditemukan. Muat ulang daftar kamera."
)
ERROR_CAMERA_SOURCE_REQUIRED: Final = (
    "Sumber gambar kamera {code} wajib diisi bila kamera diaktifkan."
)
ERROR_CAMERA_CODE_TAKEN: Final = "Kode kamera {code} sudah dipakai kamera lain."
ERROR_CAMERA_ROLE_TAKEN: Final = (
    "Peran {label} sudah dipakai kamera {code}. Satu peran hanya boleh memiliki "
    "satu kamera."
)
SUCCESS_CAMERA_SAVED: Final = "Kamera {code} berhasil disimpan."
SUCCESS_CAMERA_DELETED: Final = "Kamera {code} berhasil dihapus."
SUCCESS_CAMERA_TEST: Final = (
    "Koneksi kamera {code} berhasil. Gambar diterima ({size} KB, {elapsed:.1f} s)."
)
ERROR_CAMERA_TEST: Final = "Koneksi kamera {code} gagal: {reason}"

# --- User management messages (Task 5.6.1) ----------------------------------
ERROR_USERNAME_REQUIRED: Final = "Username wajib diisi."
ERROR_USERNAME_INVALID: Final = (
    "Username minimal 3 karakter dan hanya boleh berisi huruf kecil, angka, "
    "titik, atau garis bawah (contoh: operator1)."
)
ERROR_USERNAME_TAKEN: Final = "Username {username} sudah dipakai akun lain."
ERROR_USER_FULL_NAME_REQUIRED: Final = "Nama lengkap wajib diisi."
ERROR_USER_FULL_NAME_TOO_LONG: Final = (
    "Nama lengkap terlalu panjang (maksimal 120 karakter)."
)
ERROR_USER_ROLE_INVALID: Final = (
    "Peran pengguna harus ADMIN, SUPERVISOR, atau OPERATOR."
)
ERROR_USER_PASSWORD_REQUIRED: Final = (
    "Password wajib diisi untuk akun baru (minimal 8 karakter)."
)
ERROR_USER_PIN_REQUIRED: Final = (
    "PIN otorisasi wajib diisi untuk akun baru (tepat 6 digit angka)."
)
ERROR_USER_NOT_FOUND: Final = (
    "Pengguna yang dipilih tidak ditemukan. Muat ulang daftar pengguna."
)
ERROR_USER_SELF_DISABLE: Final = (
    "Anda tidak dapat menonaktifkan akun yang sedang dipakai."
)
ERROR_USER_LAST_ADMIN: Final = (
    "Minimal satu akun Administrator harus tetap aktif. Ubah peran akun lain "
    "terlebih dahulu."
)
ERROR_USER_ADMIN_FORBIDDEN: Final = (
    "Supervisor tidak boleh menambah atau mengubah akun Administrator."
)
SUCCESS_USER_CREATED: Final = "Pengguna {username} berhasil disimpan."
SUCCESS_USER_UPDATED: Final = "Pengguna {username} berhasil diperbarui."
SUCCESS_USER_DISABLED: Final = "Akun {username} dinonaktifkan."
SUCCESS_USER_ENABLED: Final = "Akun {username} diaktifkan."

# --- Hardware plugin endpoint labels (Task T4.1.1) ---------------------------
PLUGIN_URL_LABELS: Final[dict[str, str]] = {
    FIELD_GATE_ENDPOINT_URL: "Endpoint barrier gate",
    FIELD_RFID_ANPR_ENDPOINT: "Endpoint RFID/ANPR",
}

SUCCESS_SETTINGS_SAVED: Final = (
    "Pengaturan timbangan berhasil disimpan. Pembaca indikator langsung memakai "
    "Port COM, Baudrate, dan format frame terbaru tanpa menutup aplikasi."
)
SUCCESS_PASSWORD_CHANGED: Final = "Password berhasil diganti."


@dataclass(frozen=True, slots=True)
class ScaleConnection:
    """Detached copy of the indicator connection stored in ``scale_configs``.

    The View/Coordinator layers must never hold a live ORM instance, so the Logic
    projects the row onto this plain dataclass. ``hardware.serial_reader`` reads
    the ``com_port``/``baudrate``/frame attributes through duck typing, which
    keeps the dependency direction ``modules -> hardware`` only
    (``.cline/rules/02-architecture-mvvc.md``). Empty framing fields mean "not
    configured yet" so the reader falls back to the ``.env`` values.
    """

    com_port: str = ""
    baudrate: int = 0
    data_bits: int = 0
    parity: str = ""
    stop_bits: str = ""
    flow_control: str = ""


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


def parse_data_bits(raw: str | None) -> int:
    """Validate the UART data bits (``5``, ``6``, ``7``, or ``8``)."""
    text = (raw or "").strip()
    if not text or not text.isdigit():
        raise ValueError(ERROR_DATA_BITS_INVALID)
    value = int(text)
    if value not in ALLOWED_DATA_BITS:
        raise ValueError(ERROR_DATA_BITS_INVALID)
    return value


def parse_parity(raw: str | None) -> str:
    """Validate the UART parity code (``N``, ``E``, ``O``, ``M``, or ``S``)."""
    text = (raw or "").strip().upper()
    if text not in ALLOWED_PARITIES:
        raise ValueError(ERROR_PARITY_INVALID)
    return text


def parse_stop_bits(raw: str | None) -> str:
    """Validate the UART stop bits (``1``, ``1.5``, or ``2``)."""
    text = (raw or "").strip()
    if text not in ALLOWED_STOP_BITS:
        raise ValueError(ERROR_STOP_BITS_INVALID)
    return text


def parse_flow_control(raw: str | None) -> str:
    """Validate the serial handshake mode (``NONE``/``XONXOFF``/``RTSCTS``/...)."""
    text = (raw or "").strip().upper()
    if text not in ALLOWED_FLOW_CONTROLS:
        raise ValueError(ERROR_FLOW_CONTROL_INVALID)
    return text


def validate_frame(data_bits: int, stop_bits: str) -> None:
    """Reject the ``stop bits 1.5`` + non five data bits combination."""
    if stop_bits == SerialStopBits.ONE_POINT_FIVE.value and data_bits != 5:
        raise ValueError(ERROR_STOP_BITS_COMBINATION)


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


def _normalise_webcam_source(text: str, prefix: str, label: str) -> str:
    """Return ``webcam:<n>`` for ``text``, rejecting an invalid index."""
    raw_index = text[len(prefix) :].strip()
    try:
        index = int(raw_index, 10)
    except ValueError:
        index = -1
    if index < 0 or index > MAX_CAMERA_DEVICE_INDEX:
        raise ValueError(
            ERROR_WEBCAM_INDEX_INVALID.format(
                label=label,
                maximum=MAX_CAMERA_DEVICE_INDEX,
            )
        )
    return f"webcam:{index}"


def normalise_camera_source(raw: str | None, label: str) -> str | None:
    """Return a trimmed camera source accepted by the CCTV plugin.

    Unlike :func:`normalise_endpoint_url` this also accepts the RTSP/RTMP
    stream of a DVR/NVR and the local ``webcam:<n>`` device, mirroring
    :func:`hardware.plugins.camera_source.parse_camera_source`.
    """
    text = (raw or "").strip()
    if not text:
        return None
    if len(text) > MAX_ENDPOINT_LENGTH:
        raise ValueError(ERROR_ENDPOINT_TOO_LONG.format(label=label))
    lowered = text.lower()
    for prefix in CAMERA_DEVICE_PREFIXES:
        if lowered.startswith(prefix):
            return _normalise_webcam_source(text, prefix, label)
    if lowered.startswith(CAMERA_SOURCE_PREFIXES):
        host = text.split("://", 1)[1] if "://" in text else ""
        if host.strip("/"):
            return text
    raise ValueError(ERROR_CAMERA_SOURCE_INVALID.format(label=label))


def parse_camera_timeout_s(raw: str | None) -> Decimal:
    """Return the snapshot timeout of one camera as ``Decimal`` seconds.

    Accepts ``5``, ``5.5``, and the Indonesian ``5,5`` notation; the value is
    rounded to 0.01 s because ``cameras.timeout_s`` is ``Numeric(5, 2)``.
    """
    text = (raw or "").strip().replace(",", ".")
    if not text:
        raise ValueError(ERROR_CAMERA_TIMEOUT_INVALID)
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(ERROR_CAMERA_TIMEOUT_INVALID) from exc
    if not value.is_finite() or value <= 0:
        raise ValueError(ERROR_CAMERA_TIMEOUT_INVALID)
    if value > MAX_CAMERA_TIMEOUT_S:
        raise ValueError(ERROR_CAMERA_TIMEOUT_RANGE)
    return value.quantize(TIMEOUT_QUANTUM, rounding=ROUND_HALF_UP)


def normalise_camera_code(raw: str | None) -> str:
    """Return the camera code in ``CAM-PLAT`` form (uppercase, dashed)."""
    text = "-".join((raw or "").split()).upper()
    if not text:
        raise ValueError(ERROR_CAMERA_CODE_REQUIRED)
    if len(text) > MAX_CODE_LENGTH or not _CAMERA_CODE_PATTERN.match(text):
        raise ValueError(ERROR_CAMERA_CODE_INVALID)
    return text


def normalise_camera_name(raw: str | None) -> str:
    """Return the camera name with collapsed whitespace."""
    text = " ".join((raw or "").split())
    if not text:
        raise ValueError(ERROR_CAMERA_NAME_REQUIRED)
    if len(text) > MAX_CAMERA_NAME_LENGTH:
        raise ValueError(ERROR_CAMERA_NAME_TOO_LONG)
    return text


def normalise_user_full_name(raw: str | None) -> str:
    """Return the full name with collapsed whitespace."""
    text = " ".join((raw or "").split())
    if not text:
        raise ValueError(ERROR_USER_FULL_NAME_REQUIRED)
    if len(text) > MAX_FULL_NAME_LENGTH:
        raise ValueError(ERROR_USER_FULL_NAME_TOO_LONG)
    return text


def normalise_username(raw: str | None) -> str:
    """Return the lowercase login name, or raise ``ValueError`` when invalid."""
    text = (raw or "").strip().lower()
    if not text:
        raise ValueError(ERROR_USERNAME_REQUIRED)
    if (
        len(text) < USERNAME_MIN_LENGTH
        or len(text) > USERNAME_MAX_LENGTH
        or not _USERNAME_PATTERN.match(text)
    ):
        raise ValueError(ERROR_USERNAME_INVALID)
    return text


def validate_user_password(raw: str | None) -> str:
    """Return the password to hash, or raise ``ValueError`` per policy."""
    password = (raw or "").strip()
    if not password:
        raise ValueError(ERROR_USER_PASSWORD_REQUIRED)
    security.validate_password(password)
    return password


def validate_user_pin(raw: str | None) -> str:
    """Return the six digit PIN, or raise ``ValueError`` when invalid."""
    pin = (raw or "").strip()
    if not pin:
        raise ValueError(ERROR_USER_PIN_REQUIRED)
    return security.normalise_pin(pin)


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
        FIELD_DATA_BITS: str(resolved.scale_data_bits or DEFAULT_DATA_BITS),
        FIELD_PARITY: (resolved.scale_parity or DEFAULT_PARITY).strip().upper(),
        FIELD_STOP_BITS: (resolved.scale_stop_bits or DEFAULT_STOP_BITS).strip(),
        FIELD_FLOW_CONTROL: (
            resolved.scale_flow_control or DEFAULT_FLOW_CONTROL
        ).strip().upper(),
        FIELD_BASE_IMAGE_URL: (resolved.base_image_url or "").strip(),
        FIELD_LOADCELL_COUNT: str(DEFAULT_LOADCELL_COUNT),
        FIELD_LOADCELL_CAPACITY_KG: format_decimal_text(
            DEFAULT_LOADCELL_CAPACITY_KG
        ),
        FIELD_LOADCELL_ERROR_PERCENT: format_decimal_text(
            DEFAULT_LOADCELL_ERROR_PERCENT
        ),
        FIELD_MIN_NET_WEIGHT_KG: format_decimal_text(DEFAULT_MIN_NET_WEIGHT_KG),
        FIELD_GATE_ENDPOINT_URL: "",
        FIELD_RFID_ANPR_ENDPOINT: "",
    }


def _enum_text(value: Any) -> str:
    """Return the plain database value of an enum column (``"PLATE"``)."""
    if isinstance(value, Enum):
        return str(value.value).strip().upper()
    return str(value or "").strip().upper()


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
        *,
        grabber_factory: Callable[[], CameraGrabber] | None = None,
    ) -> None:
        super().__init__(state, session)
        # ``Uji Koneksi`` captures one frame; tests inject a fake grabber so the
        # camera check never touches a real device (``06-testing-pytest.md``).
        self._grabber_factory: Callable[[], CameraGrabber] = (
            grabber_factory or MultiSourceGrabber
        )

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

    def read_connection(self) -> ScaleConnection | None:
        """Return the saved indicator port used to (re)start the scale reader.

        ``None`` means "``scale_configs`` is still empty", so the caller keeps the
        ``SCALE_*`` values of the ``.env`` file as the bootstrap fallback. The row
        is projected onto a detached dataclass so no ORM instance escapes the
        Logic layer (``.cline/rules/02-architecture-mvvc.md``).
        """
        return self._read(self._select_connection)

    @staticmethod
    def _select_connection(session: Session) -> ScaleConnection | None:
        """Project ``scale_configs`` onto :class:`ScaleConnection`."""
        config = SettingsLogic._select_config(session)
        if config is None:
            return None
        return ScaleConnection(
            com_port=(config.com_port or "").strip(),
            baudrate=int(config.baudrate or 0),
            data_bits=int(config.data_bits or DEFAULT_DATA_BITS),
            parity=(config.parity or DEFAULT_PARITY).strip().upper(),
            stop_bits=(config.stop_bits or DEFAULT_STOP_BITS).strip(),
            flow_control=(
                config.flow_control or DEFAULT_FLOW_CONTROL
            ).strip().upper(),
        )

    @staticmethod
    def _form_values_from(config: ScaleConfig) -> dict[str, str]:
        """Map a stored configuration onto the text form of the state."""
        return {
            FIELD_COM_PORT: config.com_port,
            FIELD_BAUDRATE: str(config.baudrate),
            FIELD_DATA_BITS: str(config.data_bits),
            FIELD_PARITY: (config.parity or DEFAULT_PARITY).strip().upper(),
            FIELD_STOP_BITS: (config.stop_bits or DEFAULT_STOP_BITS).strip(),
            FIELD_FLOW_CONTROL: (
                config.flow_control or DEFAULT_FLOW_CONTROL
            ).strip().upper(),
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
        values["data_bits"] = parse_data_bits(state.input_value(FIELD_DATA_BITS))
        values["parity"] = parse_parity(state.input_value(FIELD_PARITY))
        values["stop_bits"] = parse_stop_bits(state.input_value(FIELD_STOP_BITS))
        values["flow_control"] = parse_flow_control(
            state.input_value(FIELD_FLOW_CONTROL)
        )
        validate_frame(values["data_bits"], values["stop_bits"])
        values["base_image_url"] = normalise_base_image_url(
            state.input_value(FIELD_BASE_IMAGE_URL)
        )
        for field, label in PLUGIN_URL_LABELS.items():
            values[field] = normalise_endpoint_url(
                state.input_value(field), label
            )
        toggles = state.toggle_values()
        self._validate_plugin_toggles(toggles, values)
        values.update(toggles)
        return values

    def _validate_plugin_toggles(
        self,
        toggles: dict[str, bool],
        values: dict[str, Any],
    ) -> None:
        """Reject an enabled plugin that has no device or endpoint to talk to."""
        if toggles[TOGGLE_CCTV_ENABLED] and not self._usable_camera_count():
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
        config.data_bits = payload["data_bits"]
        config.parity = payload["parity"]
        config.stop_bits = payload["stop_bits"]
        config.flow_control = payload["flow_control"]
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
                f"Konfigurasi timbangan {config.com_port}@{config.baudrate} "
                f"{config.data_bits}{config.parity}{config.stop_bits}, "
                f"flow control {config.flow_control}, "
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
    # Role based cameras (Task 5.5.2)
    # ------------------------------------------------------------------
    def load_cameras(self) -> list[CameraRow]:
        """Read the ``cameras`` table and fill the camera list of the state."""
        state = self._require_state()
        rows = self._read(self._select_cameras)
        state.load_cameras(rows)
        return rows

    def open_camera(self, camera_id: int | None) -> CameraRow | None:
        """Open one stored camera in the editor form of the state."""
        state = self._require_state()
        state.select_camera(camera_id)
        return state.selected_camera

    def new_camera(self) -> None:
        """Reset the camera editor to a blank ``Kamera Baru`` form."""
        self._require_state().start_new_camera()

    def _camera_payload(self) -> dict[str, Any]:
        """Validate the camera form and return the persistable payload."""
        state = self._require_state()
        values = state.camera_values()
        code = normalise_camera_code(values[FIELD_CAMERA_CODE])
        name = normalise_camera_name(values[FIELD_CAMERA_NAME])
        role = (values[FIELD_CAMERA_ROLE] or "").strip().upper()
        if role not in CAMERA_ROLES:
            raise ValueError(ERROR_CAMERA_ROLE_INVALID)
        trigger = (values[FIELD_CAMERA_TRIGGER] or "").strip().upper()
        if trigger not in CAMERA_TRIGGERS:
            raise ValueError(ERROR_CAMERA_TRIGGER_INVALID)
        source = normalise_camera_source(
            values[FIELD_CAMERA_SOURCE],
            f"Sumber gambar kamera {code}",
        )
        is_enabled = state.camera_flag("enabled")
        if is_enabled and not source:
            raise ValueError(ERROR_CAMERA_SOURCE_REQUIRED.format(code=code))
        return {
            "code": code,
            "name": name,
            "role": role,
            "trigger": trigger,
            "source": source,
            "timeout_s": parse_camera_timeout_s(values[FIELD_CAMERA_TIMEOUT]),
            "is_enabled": is_enabled,
            "show_preview": state.camera_flag("preview"),
        }

    def _usable_camera_count(self) -> int:
        """Return how many stored cameras are enabled with a filled source."""
        return self._read(self._count_usable_cameras)

    @staticmethod
    def _count_usable_cameras(session: Session) -> int:
        """Count the ``cameras`` rows the CCTV plugin can actually grab."""
        statement = select(Camera.id).where(
            Camera.is_enabled.is_(True),
            Camera.source.is_not(None),
            Camera.source != "",
        )
        return len(list(session.scalars(statement)))

    @staticmethod
    def _select_cameras(session: Session) -> list[CameraRow]:
        """Read every ``cameras`` row ordered like the weighing screen."""
        statement = select(Camera).order_by(
            Camera.sort_order.asc(), Camera.code.asc()
        )
        return [
            SettingsLogic._camera_row(camera)
            for camera in session.scalars(statement)
        ]

    @staticmethod
    def _camera_row(camera: Camera) -> CameraRow:
        """Project one ORM camera onto the immutable :class:`CameraRow`."""
        return CameraRow(
            id=camera.id,
            code=(camera.code or "").strip(),
            name=(camera.name or "").strip(),
            role=_enum_text(camera.role),
            trigger=_enum_text(camera.trigger_stage),
            source=(camera.source or "").strip(),
            timeout_s=format_decimal_text(camera.timeout_s)
            or DEFAULT_CAMERA_TIMEOUT_TEXT,
            is_enabled=bool(camera.is_enabled),
            show_preview=bool(camera.show_preview),
        )

    def save_camera(self, user_id: int | None = None) -> bool:
        """Persist the camera form; return ``False`` when it is rejected."""
        state = self._require_state()
        self._clear_messages()
        state.clear_camera_messages()
        try:
            payload = self._camera_payload()
        except ValueError as exc:
            self._set_error(str(exc))
            return False
        camera_id = state.selected_camera_id
        saved_id = self._mutate(
            lambda session: self._persist_camera(
                session, payload, camera_id, user_id
            )
        )
        if saved_id is None:
            return False
        self.load_cameras()
        try:
            state.select_camera(saved_id)
        except ValueError:
            state.start_new_camera()
        self._set_success(SUCCESS_CAMERA_SAVED.format(code=payload["code"]))
        logger.info("Kamera %s disimpan oleh user_id=%s", payload["code"], user_id)
        return True

    def _persist_camera(
        self,
        session: Session,
        payload: dict[str, Any],
        camera_id: int | None,
        user_id: int | None,
    ) -> int:
        """Create or update one ``cameras`` row plus its audit entry."""
        camera: Camera | None = None
        if camera_id is not None:
            camera = session.get(Camera, camera_id)
            if camera is None:
                raise ValueError(ERROR_CAMERA_NOT_FOUND)
        excluded = camera.id if camera is not None else 0
        duplicate = session.scalars(
            select(Camera).where(
                Camera.code == payload["code"], Camera.id != excluded
            )
        ).first()
        if duplicate is not None:
            raise ValueError(
                ERROR_CAMERA_CODE_TAKEN.format(code=payload["code"])
            )
        conflict = session.scalars(
            select(Camera).where(
                Camera.role == payload["role"], Camera.id != excluded
            )
        ).first()
        if conflict is not None:
            raise ValueError(
                ERROR_CAMERA_ROLE_TAKEN.format(
                    label=CAMERA_ROLE_LABELS.get(
                        payload["role"], payload["role"]
                    ),
                    code=conflict.code,
                )
            )
        if camera is None:
            camera = Camera()
            camera.sort_order = self._next_sort_order(session)
            session.add(camera)
        camera.code = payload["code"]
        camera.name = payload["name"]
        camera.role = CameraRole(payload["role"])
        camera.trigger_stage = CameraTrigger(payload["trigger"])
        camera.source = payload["source"]
        camera.timeout_s = payload["timeout_s"]
        camera.is_enabled = bool(payload["is_enabled"])
        camera.show_preview = bool(payload["show_preview"])
        session.flush()
        _insert_audit(
            session,
            user_id=user_id,
            action=ACTION_SAVE_CAMERA,
            details=(
                f"Kamera {camera.code} ({_enum_text(camera.role)}) disimpan: "
                f"sumber {camera.source or '-'}, pemicu "
                f"{_enum_text(camera.trigger_stage)}, batas waktu "
                f"{format_decimal_text(camera.timeout_s)} s, aktif "
                f"{'ya' if camera.is_enabled else 'tidak'}."
            ),
            target_table=AUDIT_TARGET_CAMERA,
            target_id=camera.id,
        )
        return camera.id

    @staticmethod
    def _next_sort_order(session: Session) -> int:
        """Return ``max(sort_order) + 1`` so a new camera lands at the end."""
        highest = session.scalars(
            select(Camera.sort_order)
            .order_by(Camera.sort_order.desc())
            .limit(1)
        ).first()
        return int(highest or 0) + 1

    def delete_camera(self, user_id: int | None = None) -> bool:
        """Delete the selected camera; return ``False`` when it is rejected."""
        state = self._require_state()
        self._clear_messages()
        state.clear_camera_messages()
        camera_id = state.selected_camera_id
        if camera_id is None:
            self._set_error(ERROR_CAMERA_NOT_FOUND)
            return False
        removed = self._mutate(
            lambda session: self._delete_camera_row(session, camera_id, user_id)
        )
        if removed is None:
            return False
        self.load_cameras()
        state.start_new_camera()
        self._set_success(SUCCESS_CAMERA_DELETED.format(code=removed))
        logger.info("Kamera %s dihapus oleh user_id=%s", removed, user_id)
        return True

    @staticmethod
    def _delete_camera_row(
        session: Session, camera_id: int, user_id: int | None
    ) -> str:
        """Delete one ``cameras`` row and record the audit entry."""
        camera = session.get(Camera, camera_id)
        if camera is None:
            raise ValueError(ERROR_CAMERA_NOT_FOUND)
        code = camera.code
        _insert_audit(
            session,
            user_id=user_id,
            action=ACTION_DELETE_CAMERA,
            details=(
                f"Kamera {code} ({_enum_text(camera.role)}) dihapus dari "
                f"konfigurasi stasiun timbang."
            ),
            target_table=AUDIT_TARGET_CAMERA,
            target_id=camera.id,
        )
        session.delete(camera)
        session.flush()
        return code

    async def test_camera_connection(self) -> bool:
        """Grab one frame from the camera in the form (``Uji Koneksi``).

        The check uses the **unsaved** form values, so an administrator can
        verify a source before storing it. The frame goes through
        :class:`~hardware.plugins.cctv_plugin.CctvPlugin`, which already wraps
        the blocking grab into ``asyncio.to_thread`` and applies the per camera
        timeout; a dead camera therefore only fills ``camera_test_message`` and
        never blocks the Flet event loop (``03-flet-ui.md``).
        """
        state = self._require_state()
        self._clear_messages()
        state.clear_camera_messages()
        try:
            payload = self._camera_payload()
            if not payload["source"]:
                raise ValueError(
                    ERROR_CAMERA_SOURCE_REQUIRED.format(code=payload["code"])
                )
        except ValueError as exc:
            self._set_error(str(exc))
            return False
        timeout_s = float(payload["timeout_s"])
        spec = CameraSpec(
            code=payload["code"],
            role=payload["role"],
            name=payload["name"],
            source=payload["source"] or "",
            trigger_stage=payload["trigger"],
            is_enabled=True,
            timeout_s=timeout_s,
        )
        plugin = CctvPlugin(
            enabled=True,
            cameras=[spec],
            timeout_s=timeout_s,
            grabber=self._grabber_factory(),
        )
        state.is_camera_busy = True
        started = time.monotonic()
        try:
            payload_bytes = await plugin.snapshot_bytes(STAGE_IN, spec.role)
        except (PluginError, OSError) as exc:
            message = ERROR_CAMERA_TEST.format(
                code=spec.code, reason=str(exc).strip()
            )
            logger.warning("Uji koneksi kamera %s gagal: %s", spec.code, exc)
            state.set_camera_test(False, message)
            self._set_error(message)
            return False
        finally:
            plugin.stop()
            state.is_camera_busy = False
        message = SUCCESS_CAMERA_TEST.format(
            code=spec.code,
            size=len(payload_bytes) / 1024,
            elapsed=time.monotonic() - started,
        )
        state.set_camera_test(True, message)
        self._set_success(message)
        logger.info("Uji koneksi kamera %s berhasil", spec.code)
        return True

    # ------------------------------------------------------------------
    # User management (Task 5.6.1)
    # ------------------------------------------------------------------
    def load_users(self) -> list[UserRow]:
        """Read the ``users`` table and fill the account list of the state."""
        state = self._require_state()
        rows = self._read(self._select_users)
        state.load_users(rows)
        return rows

    def open_user(self, user_id: int | None) -> UserRow | None:
        """Open one stored account in the editor form of the state."""
        state = self._require_state()
        state.select_user(user_id)
        return state.selected_user

    def new_user(self) -> None:
        """Reset the user editor to a blank ``Pengguna Baru`` form."""
        self._require_state().start_new_user()

    @staticmethod
    def _select_users(session: Session) -> list[UserRow]:
        """Read every ``users`` row, active accounts first."""
        statement = select(User).order_by(
            User.is_active.desc(), User.username.asc()
        )
        return [
            SettingsLogic._user_row(account)
            for account in session.scalars(statement)
        ]

    @staticmethod
    def _user_row(account: User) -> UserRow:
        """Project one ORM account onto the immutable :class:`UserRow`."""
        return UserRow(
            id=account.id,
            username=(account.username or "").strip(),
            full_name=(account.full_name or "").strip(),
            role=_enum_text(account.role),
            is_active=bool(account.is_active),
        )

    def _user_payload(self) -> dict[str, Any]:
        """Validate the user form and return the persistable payload."""
        state = self._require_state()
        values = state.user_values()
        username = normalise_username(values[FIELD_USER_USERNAME])
        full_name = normalise_user_full_name(values[FIELD_USER_FULL_NAME])
        role = (values[FIELD_USER_ROLE] or "").strip().upper()
        if role not in ROLE_LABELS:
            raise ValueError(ERROR_USER_ROLE_INVALID)
        password = (values[FIELD_USER_PASSWORD] or "").strip()
        confirm = (values[FIELD_USER_CONFIRM] or "").strip()
        pin = (values[FIELD_USER_PIN] or "").strip()
        editing = state.selected_user_id is not None
        if password or confirm:
            password = validate_user_password(password)
            if password != confirm:
                raise ValueError(ERROR_PASSWORD_MISMATCH)
        elif editing:
            password = ""
        else:
            raise ValueError(ERROR_USER_PASSWORD_REQUIRED)
        # A blank PIN on edit keeps the stored digest; a new account needs one.
        pin = validate_user_pin(pin) if pin or not editing else ""
        return {
            "username": username,
            "full_name": full_name,
            "role": role,
            "password": password,
            "pin": pin,
            "is_active": bool(state.user_active),
        }

    def save_user(
        self,
        actor_id: int | None = None,
        *,
        actor_role: str | None = None,
    ) -> bool:
        """Persist the user form; return ``False`` when it is rejected."""
        state = self._require_state()
        self._clear_messages()
        try:
            payload = self._user_payload()
        except ValueError as exc:
            self._set_error(str(exc))
            return False
        user_id = state.selected_user_id
        saved_id = self._mutate(
            lambda session: self._persist_user(
                session, payload, user_id, actor_id, actor_role
            )
        )
        if saved_id is None:
            return False
        self.load_users()
        try:
            state.select_user(saved_id)
        except ValueError:  # pragma: no cover - the row was just committed
            state.start_new_user()
        message = (
            SUCCESS_USER_UPDATED if user_id is not None else SUCCESS_USER_CREATED
        )
        self._set_success(message.format(username=payload["username"]))
        logger.info(
            "Akun %s disimpan oleh user_id=%s", payload["username"], actor_id
        )
        return True

    def _persist_user(
        self,
        session: Session,
        payload: dict[str, Any],
        user_id: int | None,
        actor_id: int | None,
        actor_role: str | None,
    ) -> int:
        """Create or update one ``users`` row plus its audit entry."""
        account: User | None = None
        if user_id is not None:
            account = session.get(User, user_id)
            if account is None:
                raise ValueError(ERROR_USER_NOT_FOUND)
        self._ensure_can_manage_account(account, payload["role"], actor_role)
        self._ensure_username_is_free(session, payload["username"], account)
        if account is None:
            action = ACTION_CREATE_USER
            account = User()
            session.add(account)
            account.set_password(payload["password"])
            account.set_pin(payload["pin"])
        else:
            action = ACTION_UPDATE_USER
            self._ensure_admin_remains_active(
                session, account, payload, actor_id
            )
            if payload["password"]:
                account.set_password(payload["password"])
            if payload["pin"]:
                account.set_pin(payload["pin"])
        account.username = payload["username"]
        account.full_name = payload["full_name"]
        account.role = UserRole(payload["role"])
        account.is_active = bool(payload["is_active"])
        session.flush()
        _insert_audit(
            session,
            user_id=actor_id,
            action=action,
            details=(
                f"Akun {account.username} ({_enum_text(account.role)}) "
                f"{'dibuat' if action == ACTION_CREATE_USER else 'diperbarui'} "
                f"melalui menu Settings > Manajemen User; status "
                f"{'aktif' if account.is_active else 'nonaktif'}."
            ),
            target_table=AUDIT_TARGET_USER,
            target_id=account.id,
        )
        return account.id

    @staticmethod
    def _ensure_can_manage_account(
        account: User | None,
        role: str,
        actor_role: str | None,
    ) -> None:
        """Reject a Supervisor who tries to create or touch an Administrator."""
        if actor_role != ROLE_SUPERVISOR:
            return
        if role == ROLE_ADMIN:
            raise ValueError(ERROR_USER_ADMIN_FORBIDDEN)
        if account is not None and _enum_text(account.role) == ROLE_ADMIN:
            raise ValueError(ERROR_USER_ADMIN_FORBIDDEN)

    @staticmethod
    def _ensure_username_is_free(
        session: Session,
        username: str,
        account: User | None,
    ) -> None:
        """Reject a login name already used by another account (any case)."""
        statement = select(User).where(func.lower(User.username) == username)
        if account is not None:
            statement = statement.where(User.id != account.id)
        if session.scalars(statement).first() is not None:
            raise ValueError(ERROR_USERNAME_TAKEN.format(username=username))

    @classmethod
    def _ensure_admin_remains_active(
        cls,
        session: Session,
        account: User,
        payload: dict[str, Any],
        actor_id: int | None,
    ) -> None:
        """Keep the signed in account and the last active Administrator."""
        if account.id == actor_id and not payload["is_active"]:
            raise ValueError(ERROR_USER_SELF_DISABLE)
        active_admin = (
            _enum_text(account.role) == ROLE_ADMIN and bool(account.is_active)
        )
        loses_admin = active_admin and (
            payload["role"] != ROLE_ADMIN or not payload["is_active"]
        )
        if not loses_admin:
            return
        if cls._count_other_active_admins(session, account.id) == 0:
            raise ValueError(ERROR_USER_LAST_ADMIN)

    @staticmethod
    def _count_other_active_admins(session: Session, user_id: int) -> int:
        """Count the active Administrator accounts other than ``user_id``."""
        statement = select(func.count(User.id)).where(
            User.role == UserRole.ADMIN,
            User.is_active.is_(True),
            User.id != user_id,
        )
        return int(session.scalar(statement) or 0)

    def toggle_user_active(
        self,
        user_id: int | None = None,
        *,
        actor_id: int | None = None,
        actor_role: str | None = None,
    ) -> bool:
        """Activate/deactivate one account; ``False`` when it is rejected."""
        state = self._require_state()
        self._clear_messages()
        target_id = user_id if user_id is not None else state.selected_user_id
        if target_id is None:
            self._set_error(ERROR_USER_NOT_FOUND)
            return False
        result = self._mutate(
            lambda session: self._toggle_user_row(
                session, target_id, actor_id, actor_role
            )
        )
        if result is None:
            return False
        username, is_active = result
        self.load_users()
        try:
            state.select_user(target_id)
        except ValueError:  # pragma: no cover - the row was just committed
            state.start_new_user()
        message = SUCCESS_USER_ENABLED if is_active else SUCCESS_USER_DISABLED
        self._set_success(message.format(username=username))
        logger.info(
            "Akun %s %s oleh user_id=%s",
            username,
            "diaktifkan" if is_active else "dinonaktifkan",
            actor_id,
        )
        return True

    @classmethod
    def _toggle_user_row(
        cls,
        session: Session,
        user_id: int,
        actor_id: int | None,
        actor_role: str | None,
    ) -> tuple[str, bool]:
        """Flip ``is_active`` of one account and record the audit entry."""
        account = session.get(User, user_id)
        if account is None:
            raise ValueError(ERROR_USER_NOT_FOUND)
        if (
            actor_role == ROLE_SUPERVISOR
            and _enum_text(account.role) == ROLE_ADMIN
        ):
            raise ValueError(ERROR_USER_ADMIN_FORBIDDEN)
        if account.is_active:
            if account.id == actor_id:
                raise ValueError(ERROR_USER_SELF_DISABLE)
            if (
                _enum_text(account.role) == ROLE_ADMIN
                and cls._count_other_active_admins(session, account.id) == 0
            ):
                raise ValueError(ERROR_USER_LAST_ADMIN)
        was_active = bool(account.is_active)
        account.is_active = not was_active
        session.flush()
        _insert_audit(
            session,
            user_id=actor_id,
            action=ACTION_DISABLE_USER if was_active else ACTION_ENABLE_USER,
            details=(
                f"Akun {account.username} "
                f"{'dinonaktifkan' if was_active else 'diaktifkan'} melalui "
                f"menu Settings > Manajemen User."
            ),
            target_table=AUDIT_TARGET_USER,
            target_id=account.id,
        )
        return (account.username or "").strip(), bool(account.is_active)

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






