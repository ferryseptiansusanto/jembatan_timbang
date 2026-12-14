"""Reactive state of the Settings module (ViewModel layer).

``SettingsState`` is a plain ``@dataclass`` and therefore imports neither ``flet``
nor ``sqlalchemy`` (``.cline/rules/02-architecture-mvvc.md``). It stores:

* the editable indicator/calibration form as **text** (exactly what the operator
  typed, so an invalid entry is never silently coerced),
* the read-only ``Ambang Batas Valid`` summary, filled by the Logic layer through
  :meth:`SettingsState.set_thresholds` - the state never runs the formula,
* the ``File > Ganti Password`` dialog state (the plain text secrets live here
  only while the dialog is open and are wiped on close, like ``AuthState``),
* the loading/saving flags plus the Indonesian ``error_message`` /
  ``success_message`` pair,
* the three optional hardware plugin switches (CCTV, barrier gate, RFID/ANPR)
  and the endpoint URLs of the barrier gate / RFID reader (Task T4.1.1); the
  endpoints are typed as text like every other field so the Logic layer owns the
  URL validation,
* the role based camera editor (Task 5.5.2): the ``cameras`` rows projected onto
  :class:`CameraRow` plus the edit form of the selected camera (``PLATE``,
  ``LOAD``, or ``DO``). The camera sources replace the fixed
  ``cctv_in_url``/``cctv_out_url`` pair of Task 4.1.1,
* the user management editor (Task 5.6.1): the ``users`` rows projected onto
  :class:`UserRow` plus the add/edit form. Deactivating an account replaces a
  hard delete so the tickets and the audit trail keep their owner.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

from core.shell_state import PLACEHOLDER_WEIGHT, format_weight_kg

__all__ = [
    "BAUDRATE_OPTIONS",
    "CAMERA_CHOICE_FIELDS",
    "CAMERA_FLAG_FIELDS",
    "CAMERA_FORM_FIELDS",
    "CAMERA_ROLE_DO",
    "CAMERA_ROLE_LABELS",
    "CAMERA_ROLE_LOAD",
    "CAMERA_ROLE_PLATE",
    "CAMERA_ROLES",
    "CAMERA_TEXT_FIELDS",
    "CAMERA_TRIGGER_BOTH",
    "CAMERA_TRIGGER_IN",
    "CAMERA_TRIGGER_LABELS",
    "CAMERA_TRIGGER_OUT",
    "CAMERA_TRIGGERS",
    "CameraRow",
    "DATA_BITS_OPTIONS",
    "DEFAULT_CAMERA_TIMEOUT_TEXT",
    "DEFAULT_USER_ROLE",
    "EMPTY_VALUE_DISPLAY",
    "FIELD_BASE_IMAGE_URL",
    "FIELD_BAUDRATE",
    "FIELD_CAMERA_CODE",
    "FIELD_CAMERA_ENABLED",
    "FIELD_CAMERA_NAME",
    "FIELD_CAMERA_PREVIEW",
    "FIELD_CAMERA_ROLE",
    "FIELD_CAMERA_SOURCE",
    "FIELD_CAMERA_TIMEOUT",
    "FIELD_CAMERA_TRIGGER",
    "FIELD_COM_PORT",
    "FIELD_DATA_BITS",
    "FIELD_FLOW_CONTROL",
    "FIELD_GATE_ENDPOINT_URL",
    "FIELD_LOADCELL_CAPACITY_KG",
    "FIELD_LOADCELL_COUNT",
    "FIELD_LOADCELL_ERROR_PERCENT",
    "FIELD_MIN_NET_WEIGHT_KG",
    "FIELD_PARITY",
    "FIELD_RFID_ANPR_ENDPOINT",
    "FIELD_STOP_BITS",
    "FIELD_USER_ACTIVE",
    "FIELD_USER_CONFIRM",
    "FIELD_USER_FULL_NAME",
    "FIELD_USER_PASSWORD",
    "FIELD_USER_PIN",
    "FIELD_USER_ROLE",
    "FIELD_USER_USERNAME",
    "FLOW_CONTROL_OPTIONS",
    "FORM_FIELDS",
    "PARITY_OPTIONS",
    "PASSWORD_FIELDS",
    "PASSWORD_FIELD_CONFIRM",
    "PASSWORD_FIELD_CURRENT",
    "PASSWORD_FIELD_NEW",
    "PLUGIN_TOGGLES",
    "PLUGIN_URL_FIELDS",
    "ROLE_ADMIN",
    "ROLE_LABELS",
    "ROLE_OPERATOR",
    "ROLE_OPTIONS",
    "ROLE_SUPERVISOR",
    "STOP_BITS_OPTIONS",
    "SettingsState",
    "TOGGLE_CCTV_ENABLED",
    "TOGGLE_GATE_ENABLED",
    "TOGGLE_RFID_ANPR_ENABLED",
    "UNCONFIGURED_CAMERA_SOURCE",
    "USER_ACTIVE_LABEL",
    "USER_FORM_FIELDS",
    "USER_INACTIVE_LABEL",
    "USER_SECRET_FIELDS",
    "USER_TEXT_FIELDS",
    "UserRow",
]

# --- Editable form fields ----------------------------------------------------
FIELD_COM_PORT: Final = "com_port"
FIELD_BAUDRATE: Final = "baudrate"
FIELD_DATA_BITS: Final = "data_bits"
FIELD_PARITY: Final = "parity"
FIELD_STOP_BITS: Final = "stop_bits"
FIELD_FLOW_CONTROL: Final = "flow_control"
FIELD_BASE_IMAGE_URL: Final = "base_image_url"
FIELD_LOADCELL_COUNT: Final = "loadcell_count"
FIELD_LOADCELL_CAPACITY_KG: Final = "loadcell_capacity_kg"
FIELD_LOADCELL_ERROR_PERCENT: Final = "loadcell_error_percent"
FIELD_MIN_NET_WEIGHT_KG: Final = "min_net_weight_kg"

# --- Optional hardware plugin endpoints (Task T4.1.1) -----------------------
FIELD_GATE_ENDPOINT_URL: Final = "gate_endpoint_url"
FIELD_RFID_ANPR_ENDPOINT: Final = "rfid_anpr_endpoint"

PLUGIN_URL_FIELDS: Final[tuple[str, ...]] = (
    FIELD_GATE_ENDPOINT_URL,
    FIELD_RFID_ANPR_ENDPOINT,
)

# --- Role based camera editor (Task 5.5.2) ----------------------------------
# Names match the ``cameras`` columns one to one; the sources now live in the
# ``cameras`` table instead of ``scale_configs.cctv_in_url``/``cctv_out_url``.
FIELD_CAMERA_CODE: Final = "code"
FIELD_CAMERA_NAME: Final = "name"
FIELD_CAMERA_ROLE: Final = "role"
FIELD_CAMERA_TRIGGER: Final = "trigger"
FIELD_CAMERA_SOURCE: Final = "source"
FIELD_CAMERA_TIMEOUT: Final = "timeout_s"
FIELD_CAMERA_ENABLED: Final = "enabled"
FIELD_CAMERA_PREVIEW: Final = "preview"

CAMERA_TEXT_FIELDS: Final[tuple[str, ...]] = (
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_SOURCE,
    FIELD_CAMERA_TIMEOUT,
)
CAMERA_CHOICE_FIELDS: Final[tuple[str, ...]] = (
    FIELD_CAMERA_ROLE,
    FIELD_CAMERA_TRIGGER,
)
CAMERA_FORM_FIELDS: Final[tuple[str, ...]] = (
    *CAMERA_TEXT_FIELDS,
    *CAMERA_CHOICE_FIELDS,
)
CAMERA_FLAG_FIELDS: Final[tuple[str, ...]] = (
    FIELD_CAMERA_ENABLED,
    FIELD_CAMERA_PREVIEW,
)

CAMERA_ROLE_PLATE: Final = "PLATE"
CAMERA_ROLE_LOAD: Final = "LOAD"
CAMERA_ROLE_DO: Final = "DO"
CAMERA_ROLES: Final[tuple[str, ...]] = (
    CAMERA_ROLE_PLATE,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_DO,
)
CAMERA_ROLE_LABELS: Final[dict[str, str]] = {
    CAMERA_ROLE_PLATE: "Nomor Polisi",
    CAMERA_ROLE_LOAD: "Muatan",
    CAMERA_ROLE_DO: "Surat Jalan",
}

CAMERA_TRIGGER_IN: Final = "IN"
CAMERA_TRIGGER_OUT: Final = "OUT"
CAMERA_TRIGGER_BOTH: Final = "BOTH"
CAMERA_TRIGGERS: Final[tuple[str, ...]] = (
    CAMERA_TRIGGER_IN,
    CAMERA_TRIGGER_OUT,
    CAMERA_TRIGGER_BOTH,
)
CAMERA_TRIGGER_LABELS: Final[dict[str, str]] = {
    CAMERA_TRIGGER_IN: "Timbang 1 (Masuk)",
    CAMERA_TRIGGER_OUT: "Timbang 2 (Keluar)",
    CAMERA_TRIGGER_BOTH: "Timbang 1 & 2",
}

DEFAULT_CAMERA_TIMEOUT_TEXT: Final = "5.00"
UNCONFIGURED_CAMERA_SOURCE: Final = "Belum dikonfigurasi"

# --- User management editor (Task 5.6.1) ------------------------------------
# Names match the ``users`` columns one to one. The password, confirmation, and
# PIN fields are write only: leaving them blank on edit keeps the stored digest.
FIELD_USER_USERNAME: Final = "username"
FIELD_USER_FULL_NAME: Final = "full_name"
FIELD_USER_ROLE: Final = "role"
FIELD_USER_PASSWORD: Final = "password"
FIELD_USER_CONFIRM: Final = "confirm_password"
FIELD_USER_PIN: Final = "pin"
FIELD_USER_ACTIVE: Final = "active"

USER_TEXT_FIELDS: Final[tuple[str, ...]] = (
    FIELD_USER_USERNAME,
    FIELD_USER_FULL_NAME,
    FIELD_USER_PASSWORD,
    FIELD_USER_CONFIRM,
    FIELD_USER_PIN,
)
USER_SECRET_FIELDS: Final[frozenset[str]] = frozenset(
    {FIELD_USER_PASSWORD, FIELD_USER_CONFIRM, FIELD_USER_PIN}
)
USER_FORM_FIELDS: Final[tuple[str, ...]] = (
    *USER_TEXT_FIELDS,
    FIELD_USER_ROLE,
)

ROLE_ADMIN: Final = "ADMIN"
ROLE_SUPERVISOR: Final = "SUPERVISOR"
ROLE_OPERATOR: Final = "OPERATOR"
ROLE_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    (ROLE_ADMIN, "Administrator"),
    (ROLE_SUPERVISOR, "Supervisor"),
    (ROLE_OPERATOR, "Operator"),
)
ROLE_LABELS: Final[dict[str, str]] = dict(ROLE_OPTIONS)
DEFAULT_USER_ROLE: Final = ROLE_OPERATOR

USER_ACTIVE_LABEL: Final = "Aktif"
USER_INACTIVE_LABEL: Final = "Nonaktif"


# Names match the ``scale_configs`` boolean columns one to one.
TOGGLE_CCTV_ENABLED: Final = "cctv_enabled"
TOGGLE_GATE_ENABLED: Final = "gate_enabled"
TOGGLE_RFID_ANPR_ENABLED: Final = "rfid_anpr_enabled"

PLUGIN_TOGGLES: Final[tuple[str, ...]] = (
    TOGGLE_CCTV_ENABLED,
    TOGGLE_GATE_ENABLED,
    TOGGLE_RFID_ANPR_ENABLED,
)

FORM_FIELDS: Final[tuple[str, ...]] = (
    FIELD_COM_PORT,
    FIELD_BAUDRATE,
    FIELD_DATA_BITS,
    FIELD_PARITY,
    FIELD_STOP_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_BASE_IMAGE_URL,
    FIELD_LOADCELL_COUNT,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_LOADCELL_ERROR_PERCENT,
    FIELD_MIN_NET_WEIGHT_KG,
    *PLUGIN_URL_FIELDS,
)

# --- Password dialog fields --------------------------------------------------
PASSWORD_FIELD_CURRENT: Final = "current_password"
PASSWORD_FIELD_NEW: Final = "new_password"
PASSWORD_FIELD_CONFIRM: Final = "confirm_password"

PASSWORD_FIELDS: Final[tuple[str, ...]] = (
    PASSWORD_FIELD_CURRENT,
    PASSWORD_FIELD_NEW,
    PASSWORD_FIELD_CONFIRM,
)

EMPTY_VALUE_DISPLAY: Final = PLACEHOLDER_WEIGHT

# Baudrate pilihan pada form; divalidasi ulang oleh Logic layer.
BAUDRATE_OPTIONS: Final[tuple[str, ...]] = (
    "1200",
    "2400",
    "4800",
    "9600",
    "19200",
    "38400",
    "57600",
    "115200",
)

# Format frame UART: data bits, parity, stop bits, dan flow control. Nilai ini
# harus cocok dengan manual indikator; indikator lama sering memakai 7-E-1.
DATA_BITS_OPTIONS: Final[tuple[str, ...]] = ("5", "6", "7", "8")

PARITY_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("N", "None (N)"),
    ("E", "Even (E)"),
    ("O", "Odd (O)"),
    ("M", "Mark (M)"),
    ("S", "Space (S)"),
)

STOP_BITS_OPTIONS: Final[tuple[str, ...]] = ("1", "1.5", "2")

FLOW_CONTROL_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("NONE", "None"),
    ("XONXOFF", "XON/XOFF"),
    ("RTSCTS", "RTS/CTS"),
    ("DSRDTR", "DSR/DTR"),
)


@dataclass(frozen=True, slots=True)
class CameraRow:
    """Detached projection of one ``cameras`` row for the Settings screen.

    The View and the Coordinator never hold a live ORM instance
    (``.cline/rules/02-architecture-mvvc.md``), so the Logic layer copies the
    columns of interest into this frozen dataclass.
    """

    id: int
    code: str
    name: str
    role: str
    trigger: str
    source: str = ""
    timeout_s: str = DEFAULT_CAMERA_TIMEOUT_TEXT
    is_enabled: bool = False
    show_preview: bool = True

    @property
    def role_label(self) -> str:
        """Indonesian label of the functional camera role."""
        return CAMERA_ROLE_LABELS.get(self.role, self.role)

    @property
    def trigger_label(self) -> str:
        """Indonesian label of the weighing stage that fires the camera."""
        return CAMERA_TRIGGER_LABELS.get(self.trigger, self.trigger)

    @property
    def is_configured(self) -> bool:
        """``True`` when the camera has an image source to grab from."""
        return bool(self.source)

    @property
    def source_display(self) -> str:
        """The source, or a placeholder when it is not configured yet."""
        return self.source or UNCONFIGURED_CAMERA_SOURCE

    @property
    def summary(self) -> str:
        """One line description shown in the camera list."""
        return f"{self.role_label} \u00b7 {self.trigger_label}"


@dataclass(frozen=True, slots=True)
class UserRow:
    """Detached projection of one ``users`` row for the Settings screen.

    The View and the Coordinator never hold a live ORM instance
    (``.cline/rules/02-architecture-mvvc.md``); the Logic layer copies the
    columns of interest into this frozen dataclass.
    """

    id: int
    username: str
    full_name: str
    role: str
    is_active: bool = True

    @property
    def role_label(self) -> str:
        """Indonesian label of the authorisation role."""
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def status_label(self) -> str:
        """``Aktif`` or ``Nonaktif`` label of the account."""
        return USER_ACTIVE_LABEL if self.is_active else USER_INACTIVE_LABEL

    @property
    def summary(self) -> str:
        """One line description shown in the user list."""
        return f"{self.role_label} \u00b7 {self.status_label}"


@dataclass(slots=True)
class SettingsState:
    """Everything the Settings screen and the password dialog need to render."""

    # --- scale_configs form --------------------------------------------------
    scale_config_id: int | None = None
    com_port: str = ""
    baudrate: str = ""
    data_bits: str = ""
    parity: str = ""
    stop_bits: str = ""
    flow_control: str = ""
    base_image_url: str = ""
    loadcell_count: str = ""
    loadcell_capacity_kg: str = ""
    loadcell_error_percent: str = ""
    min_net_weight_kg: str = ""
    gate_endpoint_url: str = ""
    rfid_anpr_endpoint: str = ""

    # --- role based camera editor (Task 5.5.2) ------------------------------
    cameras: list[CameraRow] = field(default_factory=list)
    selected_camera_id: int | None = None
    camera_code: str = ""
    camera_name: str = ""
    camera_role: str = CAMERA_ROLE_PLATE
    camera_trigger: str = CAMERA_TRIGGER_BOTH
    camera_source: str = ""
    camera_timeout_s: str = DEFAULT_CAMERA_TIMEOUT_TEXT
    camera_enabled: bool = False
    camera_preview: bool = True
    is_camera_busy: bool = False
    camera_test_message: str = ""
    camera_test_ok: bool = False

    # --- optional hardware plugin switches (Task T4.1.1) ---------------------
    cctv_enabled: bool = False
    gate_enabled: bool = False
    rfid_anpr_enabled: bool = False

    # --- read-only "Ambang Batas Valid" summary ------------------------------
    margin_error_kg: Decimal | None = None
    valid_threshold_kg: Decimal | None = None
    summary_message: str = ""

    # --- loading / feedback --------------------------------------------------
    is_loading: bool = False
    is_saving: bool = False
    is_backing_up: bool = False
    error_message: str = ""
    success_message: str = ""
    last_backup_name: str = ""

    # --- File > Ganti Password dialog ---------------------------------------
    is_password_dialog_open: bool = False
    is_changing_password: bool = False
    current_password_input: str = ""
    new_password_input: str = ""
    confirm_password_input: str = ""
    password_error_message: str = ""
    password_success_message: str = ""

    # --- user management editor (Task 5.6.1) --------------------------------
    users: list[UserRow] = field(default_factory=list)
    selected_user_id: int | None = None
    user_username: str = ""
    user_full_name: str = ""
    user_role: str = DEFAULT_USER_ROLE
    user_password: str = ""
    user_confirm_password: str = ""
    user_pin: str = ""
    user_active: bool = True
    is_user_busy: bool = False

    # ------------------------------------------------------------------
    # Derived values
    # ------------------------------------------------------------------
    @property
    def is_busy(self) -> bool:
        """``True`` while the form is loading or saving."""
        return self.is_loading or self.is_saving

    @property
    def can_save(self) -> bool:
        """``True`` when the save button may be pressed."""
        return not self.is_busy and not self.is_backing_up

    @property
    def has_thresholds(self) -> bool:
        """``True`` when the read-only summary holds a computed value."""
        return (
            self.margin_error_kg is not None
            and self.valid_threshold_kg is not None
        )

    @property
    def margin_error_display(self) -> str:
        """Formatted margin error of the load cells (kg)."""
        return format_weight_kg(self.margin_error_kg)

    @property
    def valid_threshold_display(self) -> str:
        """Formatted ``Ambang Batas Valid`` (kg)."""
        return format_weight_kg(self.valid_threshold_kg)

    @property
    def has_password_secret(self) -> bool:
        """``True`` when at least one password field is filled in."""
        return any(self.password_value(name) for name in PASSWORD_FIELDS)

    @property
    def can_submit_password(self) -> bool:
        """``True`` when the password dialog may be submitted."""
        if self.is_changing_password:
            return False
        return all(self.password_value(name).strip() for name in PASSWORD_FIELDS)

    # ------------------------------------------------------------------
    # Camera editor derived values (Task 5.5.2)
    # ------------------------------------------------------------------
    @property
    def has_cameras(self) -> bool:
        """``True`` when at least one camera row is stored."""
        return bool(self.cameras)

    @property
    def camera_count(self) -> int:
        """Number of stored cameras."""
        return len(self.cameras)

    @property
    def active_camera_count(self) -> int:
        """Number of cameras that are enabled and have a source."""
        return sum(
            1 for row in self.cameras if row.is_enabled and row.is_configured
        )

    @property
    def selected_camera(self) -> CameraRow | None:
        """The camera currently opened in the editor (``None`` = new camera)."""
        return self.camera_by_id(self.selected_camera_id)

    @property
    def camera_title(self) -> str:
        """Heading of the camera form (``Kamera Baru`` or ``Ubah <kode>``)."""
        selected = self.selected_camera
        if selected is None:
            return "Kamera Baru"
        return f"Ubah {selected.code}"

    @property
    def has_camera_source(self) -> bool:
        """``True`` when the camera form holds an image source."""
        return bool(self.camera_source.strip())

    @property
    def can_save_camera(self) -> bool:
        """``True`` when the camera form may be submitted."""
        if self.is_camera_busy:
            return False
        if not self.camera_code.strip() or not self.camera_name.strip():
            return False
        return (
            self.camera_role in CAMERA_ROLES
            and self.camera_trigger in CAMERA_TRIGGERS
        )

    @property
    def can_delete_camera(self) -> bool:
        """``True`` when an existing camera is selected for deletion."""
        return not self.is_camera_busy and self.selected_camera_id is not None

    @property
    def can_test_camera(self) -> bool:
        """``True`` when the connection test may be started."""
        return not self.is_camera_busy and self.has_camera_source

    def camera_by_id(self, camera_id: int | None) -> CameraRow | None:
        """Return the stored camera with ``camera_id`` (``None`` when absent)."""
        if camera_id is None:
            return None
        for row in self.cameras:
            if row.id == camera_id:
                return row
        return None

    # ------------------------------------------------------------------
    # Form commands
    # ------------------------------------------------------------------
    def set_input(self, name: str, value: str | None) -> None:
        """Store one form input; ``name`` must be a known form field."""
        if name not in FORM_FIELDS:
            raise ValueError(f"Kolom pengaturan tidak dikenal: {name}.")
        setattr(self, name, value or "")

    def input_value(self, name: str) -> str:
        """Return the raw text of one form field."""
        if name not in FORM_FIELDS:
            raise ValueError(f"Kolom pengaturan tidak dikenal: {name}.")
        return getattr(self, name)

    def form_values(self) -> dict[str, str]:
        """Every form field as a ``{name: raw text}`` mapping."""
        return {name: getattr(self, name) for name in FORM_FIELDS}

    def load_values(
        self,
        values: dict[str, str],
        *,
        config_id: int | None = None,
    ) -> None:
        """Replace the whole form with ``values`` (after a database read)."""
        for name in FORM_FIELDS:
            setattr(self, name, str(values.get(name, "")))
        self.scale_config_id = config_id
        self.clear_messages()

    # ------------------------------------------------------------------
    # Hardware plugin switches
    # ------------------------------------------------------------------
    def set_toggle(self, name: str, enabled: bool) -> None:
        """Store one plugin enable switch; ``name`` must be a known toggle."""
        if name not in PLUGIN_TOGGLES:
            raise ValueError(f"Plugin pengaturan tidak dikenal: {name}.")
        setattr(self, name, bool(enabled))

    def toggle_value(self, name: str) -> bool:
        """Return the stored value of one plugin enable switch."""
        if name not in PLUGIN_TOGGLES:
            raise ValueError(f"Plugin pengaturan tidak dikenal: {name}.")
        return bool(getattr(self, name))

    def toggle_values(self) -> dict[str, bool]:
        """Every plugin switch as a ``{column name: enabled}`` mapping."""
        return {name: bool(getattr(self, name)) for name in PLUGIN_TOGGLES}

    def load_toggles(self, values: Mapping[str, bool]) -> None:
        """Replace the plugin switches with the stored ``scale_configs`` row."""
        for name in PLUGIN_TOGGLES:
            setattr(self, name, bool(values.get(name, False)))

    @property
    def has_active_plugin(self) -> bool:
        """``True`` when at least one optional device is enabled."""
        return any(self.toggle_values().values())

    # ------------------------------------------------------------------
    # Camera editor commands (Task 5.5.2)
    # ------------------------------------------------------------------
    def load_cameras(self, rows: Iterable[CameraRow]) -> None:
        """Replace the stored cameras with the freshly read ``cameras`` rows."""
        self.cameras = list(rows)
        if self.selected_camera_id is not None:
            if self.selected_camera is None:
                self.start_new_camera()

    def select_camera(self, camera_id: int | None) -> None:
        """Open one stored camera in the editor form."""
        if camera_id is None:
            self.start_new_camera()
            return
        row = self.camera_by_id(camera_id)
        if row is None:
            raise ValueError("Kamera tidak ditemukan. Muat ulang daftar kamera.")
        self.selected_camera_id = row.id
        self.camera_code = row.code
        self.camera_name = row.name
        self.camera_role = row.role
        self.camera_trigger = row.trigger
        self.camera_source = row.source
        self.camera_timeout_s = row.timeout_s
        self.camera_enabled = row.is_enabled
        self.camera_preview = row.show_preview
        self.clear_camera_messages()

    def start_new_camera(self) -> None:
        """Empty the camera form so a new camera can be registered."""
        self.selected_camera_id = None
        self.camera_code = ""
        self.camera_name = ""
        self.camera_role = self.next_free_camera_role()
        self.camera_trigger = CAMERA_TRIGGER_BOTH
        self.camera_source = ""
        self.camera_timeout_s = DEFAULT_CAMERA_TIMEOUT_TEXT
        self.camera_enabled = False
        self.camera_preview = True
        self.clear_camera_messages()

    def next_free_camera_role(self) -> str:
        """Return the first role that has no camera yet (``PLATE`` fallback)."""
        used = {row.role for row in self.cameras}
        for role in CAMERA_ROLES:
            if role not in used:
                return role
        return CAMERA_ROLE_PLATE

    def set_camera_input(self, name: str, value: str | None) -> None:
        """Store one camera form input; ``name`` must be a known camera field."""
        if name not in CAMERA_FORM_FIELDS:
            raise ValueError(f"Kolom kamera tidak dikenal: {name}.")
        setattr(self, f"camera_{name}", value or "")

    def camera_value(self, name: str) -> str:
        """Return the raw text of one camera form field."""
        if name not in CAMERA_FORM_FIELDS:
            raise ValueError(f"Kolom kamera tidak dikenal: {name}.")
        return getattr(self, f"camera_{name}")

    def camera_values(self) -> dict[str, str]:
        """Every camera form field as a ``{name: raw text}`` mapping."""
        return {name: self.camera_value(name) for name in CAMERA_FORM_FIELDS}

    def set_camera_flag(self, name: str, enabled: bool) -> None:
        """Store one camera switch (``enabled``/``preview``)."""
        if name not in CAMERA_FLAG_FIELDS:
            raise ValueError(f"Sakelar kamera tidak dikenal: {name}.")
        setattr(self, f"camera_{name}", bool(enabled))

    def camera_flag(self, name: str) -> bool:
        """Return the stored value of one camera switch."""
        if name not in CAMERA_FLAG_FIELDS:
            raise ValueError(f"Sakelar kamera tidak dikenal: {name}.")
        return bool(getattr(self, f"camera_{name}"))

    def clear_camera_messages(self) -> None:
        """Clear the connection test outcome of the camera editor."""
        self.camera_test_message = ""
        self.camera_test_ok = False

    def set_camera_test(self, ok: bool, message: str) -> None:
        """Publish the outcome of the ``Uji Koneksi`` camera check."""
        self.camera_test_ok = bool(ok)
        self.camera_test_message = message

    # ------------------------------------------------------------------
    # User management derived values (Task 5.6.1)
    # ------------------------------------------------------------------
    @property
    def has_users(self) -> bool:
        """``True`` when at least one account row is stored."""
        return bool(self.users)

    @property
    def user_count(self) -> int:
        """Number of stored accounts (active and inactive)."""
        return len(self.users)

    @property
    def active_user_count(self) -> int:
        """Number of accounts that may still sign in."""
        return sum(1 for row in self.users if row.is_active)

    @property
    def selected_user(self) -> UserRow | None:
        """The account currently opened in the editor (``None`` = new user)."""
        return self.user_by_id(self.selected_user_id)

    @property
    def is_editing_user(self) -> bool:
        """``True`` when the form edits a stored account."""
        return self.selected_user_id is not None

    @property
    def user_title(self) -> str:
        """Heading of the user form (``Pengguna Baru`` or ``Ubah <username>``)."""
        selected = self.selected_user
        if selected is None:
            return "Pengguna Baru"
        return f"Ubah {selected.username}"

    @property
    def can_save_user(self) -> bool:
        """``True`` when the user form may be submitted."""
        if self.is_user_busy:
            return False
        if not self.user_username.strip() or not self.user_full_name.strip():
            return False
        if self.user_role not in ROLE_LABELS:
            return False
        if not self.is_editing_user:
            if not self.user_password.strip():
                return False
            if not self.user_confirm_password.strip():
                return False
            return bool(self.user_pin.strip())
        # Editing: a blank password pair keeps the stored digest, a filled one
        # needs both fields so the confirmation can be compared.
        if self.user_password.strip() or self.user_confirm_password.strip():
            return bool(
                self.user_password.strip() and self.user_confirm_password.strip()
            )
        return True

    @property
    def can_toggle_user(self) -> bool:
        """``True`` when a stored account is selected to activate/deactivate."""
        return not self.is_user_busy and self.selected_user_id is not None

    def user_by_id(self, user_id: int | None) -> UserRow | None:
        """Return the stored account with ``user_id`` (``None`` when absent)."""
        if user_id is None:
            return None
        for row in self.users:
            if row.id == user_id:
                return row
        return None

    # ------------------------------------------------------------------
    # User management commands (Task 5.6.1)
    # ------------------------------------------------------------------
    def load_users(self, rows: Iterable[UserRow]) -> None:
        """Replace the stored accounts with the freshly read ``users`` rows."""
        self.users = list(rows)
        if self.selected_user_id is not None:
            if self.selected_user is None:
                self.start_new_user()

    def select_user(self, user_id: int | None) -> None:
        """Open one stored account in the editor form."""
        if user_id is None:
            self.start_new_user()
            return
        row = self.user_by_id(user_id)
        if row is None:
            raise ValueError(
                "Pengguna tidak ditemukan. Muat ulang daftar pengguna."
            )
        self.selected_user_id = row.id
        self.user_username = row.username
        self.user_full_name = row.full_name
        self.user_role = row.role
        self.user_active = row.is_active
        self.clear_user_secrets()

    def start_new_user(self) -> None:
        """Empty the user form so a new account can be registered."""
        self.selected_user_id = None
        self.user_username = ""
        self.user_full_name = ""
        self.user_role = DEFAULT_USER_ROLE
        self.user_active = True
        self.clear_user_secrets()

    def set_user_input(self, name: str, value: str | None) -> None:
        """Store one user form input; ``name`` must be a known user field."""
        if name not in USER_FORM_FIELDS:
            raise ValueError(f"Kolom pengguna tidak dikenal: {name}.")
        setattr(self, f"user_{name}", value or "")

    def user_value(self, name: str) -> str:
        """Return the raw text of one user form field."""
        if name not in USER_FORM_FIELDS:
            raise ValueError(f"Kolom pengguna tidak dikenal: {name}.")
        return getattr(self, f"user_{name}")

    def user_values(self) -> dict[str, str]:
        """Every user form field as a ``{name: raw text}`` mapping."""
        return {name: self.user_value(name) for name in USER_FORM_FIELDS}

    def set_user_active(self, enabled: bool) -> None:
        """Store the ``Aktif`` switch of the user editor."""
        self.user_active = bool(enabled)

    def clear_user_secrets(self) -> None:
        """Wipe the write only password, confirmation, and PIN fields."""
        self.user_password = ""
        self.user_confirm_password = ""
        self.user_pin = ""

    def set_thresholds(
        self,
        margin_error_kg: Decimal,
        valid_threshold_kg: Decimal,
    ) -> None:
        """Store the summary computed by the Logic layer."""
        self.margin_error_kg = Decimal(margin_error_kg)
        self.valid_threshold_kg = Decimal(valid_threshold_kg)
        self.summary_message = ""

    def clear_thresholds(self, message: str = "") -> None:
        """Empty the summary and explain why it cannot be computed yet."""
        self.margin_error_kg = None
        self.valid_threshold_kg = None
        self.summary_message = message

    def clear_messages(self) -> None:
        """Clear the error and success messages."""
        self.error_message = ""
        self.success_message = ""

    # ------------------------------------------------------------------
    # Password dialog commands
    # ------------------------------------------------------------------
    def open_password_dialog(self) -> None:
        """Open the ``Ganti Password`` dialog with empty fields."""
        self.is_password_dialog_open = True
        self.is_changing_password = False
        self.clear_password_secrets()
        self.clear_password_messages()

    def close_password_dialog(self) -> None:
        """Close the dialog and wipe every typed secret."""
        self.is_password_dialog_open = False
        self.is_changing_password = False
        self.clear_password_secrets()
        self.clear_password_messages()

    def set_password_input(self, name: str, value: str | None) -> None:
        """Store one password dialog input."""
        if name not in PASSWORD_FIELDS:
            raise ValueError(f"Kolom password tidak dikenal: {name}.")
        setattr(self, f"{name}_input", value or "")
        self.password_error_message = ""

    def password_value(self, name: str) -> str:
        """Return the raw text of one password dialog input."""
        if name not in PASSWORD_FIELDS:
            raise ValueError(f"Kolom password tidak dikenal: {name}.")
        return getattr(self, f"{name}_input")

    def clear_password_secrets(self) -> None:
        """Wipe the plain text secrets from memory."""
        self.current_password_input = ""
        self.new_password_input = ""
        self.confirm_password_input = ""

    def clear_password_messages(self) -> None:
        """Clear the password dialog messages."""
        self.password_error_message = ""
        self.password_success_message = ""


