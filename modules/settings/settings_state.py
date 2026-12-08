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
  and their endpoint URLs (Task T4.1.1); the endpoints are typed as text like
  every other field so the Logic layer owns the URL validation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from core.shell_state import PLACEHOLDER_WEIGHT, format_weight_kg

__all__ = [
    "BAUDRATE_OPTIONS",
    "EMPTY_VALUE_DISPLAY",
    "FIELD_BASE_IMAGE_URL",
    "FIELD_BAUDRATE",
    "FIELD_CCTV_IN_URL",
    "FIELD_CCTV_OUT_URL",
    "FIELD_COM_PORT",
    "FIELD_GATE_ENDPOINT_URL",
    "FIELD_LOADCELL_CAPACITY_KG",
    "FIELD_LOADCELL_COUNT",
    "FIELD_LOADCELL_ERROR_PERCENT",
    "FIELD_MIN_NET_WEIGHT_KG",
    "FIELD_RFID_ANPR_ENDPOINT",
    "FORM_FIELDS",
    "PASSWORD_FIELDS",
    "PASSWORD_FIELD_CONFIRM",
    "PASSWORD_FIELD_CURRENT",
    "PASSWORD_FIELD_NEW",
    "PLUGIN_TOGGLES",
    "PLUGIN_URL_FIELDS",
    "SettingsState",
    "TOGGLE_CCTV_ENABLED",
    "TOGGLE_GATE_ENABLED",
    "TOGGLE_RFID_ANPR_ENABLED",
]

# --- Editable form fields ----------------------------------------------------
FIELD_COM_PORT: Final = "com_port"
FIELD_BAUDRATE: Final = "baudrate"
FIELD_BASE_IMAGE_URL: Final = "base_image_url"
FIELD_LOADCELL_COUNT: Final = "loadcell_count"
FIELD_LOADCELL_CAPACITY_KG: Final = "loadcell_capacity_kg"
FIELD_LOADCELL_ERROR_PERCENT: Final = "loadcell_error_percent"
FIELD_MIN_NET_WEIGHT_KG: Final = "min_net_weight_kg"

# --- Optional hardware plugin endpoints (Task T4.1.1) -----------------------
FIELD_CCTV_IN_URL: Final = "cctv_in_url"
FIELD_CCTV_OUT_URL: Final = "cctv_out_url"
FIELD_GATE_ENDPOINT_URL: Final = "gate_endpoint_url"
FIELD_RFID_ANPR_ENDPOINT: Final = "rfid_anpr_endpoint"

PLUGIN_URL_FIELDS: Final[tuple[str, ...]] = (
    FIELD_CCTV_IN_URL,
    FIELD_CCTV_OUT_URL,
    FIELD_GATE_ENDPOINT_URL,
    FIELD_RFID_ANPR_ENDPOINT,
)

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


@dataclass(slots=True)
class SettingsState:
    """Everything the Settings screen and the password dialog need to render."""

    # --- scale_configs form --------------------------------------------------
    scale_config_id: int | None = None
    com_port: str = ""
    baudrate: str = ""
    base_image_url: str = ""
    loadcell_count: str = ""
    loadcell_capacity_kg: str = ""
    loadcell_error_percent: str = ""
    min_net_weight_kg: str = ""
    cctv_in_url: str = ""
    cctv_out_url: str = ""
    gate_endpoint_url: str = ""
    rfid_anpr_endpoint: str = ""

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


