"""Reactive state of the Master Data screen (Task T2.1.1).

Pure Python dataclasses only: no ``flet`` and no ``sqlalchemy`` import, so the
whole layer is unit tested headless (``.cline/rules/02-architecture-mvvc.md``).

The state holds the four master data lists of ``20-1-app-blueprint.md``
(vehicle types, vehicles, partners, materials), the editor form, the delete
confirmation dialog, and the hybrid plate number auto-suggest results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

__all__ = [
    "DEFAULT_FORM_VALUES",
    "EMPTY_VALUE_DISPLAY",
    "ENTITY_LABELS",
    "ENTITY_MATERIALS",
    "ENTITY_ORDER",
    "ENTITY_PARTNERS",
    "ENTITY_VEHICLES",
    "ENTITY_VEHICLE_TYPES",
    "FIELD_MATERIAL_CODE",
    "FIELD_MATERIAL_NAME",
    "FIELD_MATERIAL_UNIT",
    "FIELD_PARTNER_ADDRESS",
    "FIELD_PARTNER_CODE",
    "FIELD_PARTNER_NAME",
    "FIELD_PARTNER_TYPE",
    "FIELD_VEHICLE_PARTNER_ID",
    "FIELD_VEHICLE_PLATE",
    "FIELD_VEHICLE_TARE",
    "FIELD_VEHICLE_TYPE_ID",
    "FIELD_VEHICLE_TYPE_MAX_TARE",
    "FIELD_VEHICLE_TYPE_MIN_TARE",
    "FIELD_VEHICLE_TYPE_NAME",
    "FORM_FIELDS",
    "MasterDataState",
    "MaterialRow",
    "OptionChoice",
    "PARTNER_TYPE_LABELS",
    "PARTNER_TYPE_OPTIONS",
    "PartnerRow",
    "PlateSuggestion",
    "SOURCE_HISTORY",
    "SOURCE_MASTER",
    "VehicleRow",
    "VehicleSnapshot",
    "VehicleTypeRow",
    "format_amount_text",
    "format_kg",
]

# --- Entities ----------------------------------------------------------------
ENTITY_VEHICLES: Final = "vehicles"
ENTITY_VEHICLE_TYPES: Final = "vehicle_types"
ENTITY_PARTNERS: Final = "partners"
ENTITY_MATERIALS: Final = "materials"

ENTITY_ORDER: Final[tuple[str, ...]] = (
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    ENTITY_PARTNERS,
    ENTITY_MATERIALS,
)

ENTITY_LABELS: Final[dict[str, str]] = {
    ENTITY_VEHICLES: "Kendaraan",
    ENTITY_VEHICLE_TYPES: "Jenis Armada",
    ENTITY_PARTNERS: "Relasi",
    ENTITY_MATERIALS: "Material",
}

# --- Form field keys ---------------------------------------------------------
FIELD_VEHICLE_PLATE: Final = "vehicle_plate_number"
FIELD_VEHICLE_TYPE_ID: Final = "vehicle_type_id"
FIELD_VEHICLE_TARE: Final = "vehicle_standard_tare_kg"
FIELD_VEHICLE_PARTNER_ID: Final = "vehicle_default_partner_id"

FIELD_VEHICLE_TYPE_NAME: Final = "vehicle_type_name"
FIELD_VEHICLE_TYPE_MIN_TARE: Final = "vehicle_type_min_tare_kg"
FIELD_VEHICLE_TYPE_MAX_TARE: Final = "vehicle_type_max_tare_kg"

FIELD_PARTNER_CODE: Final = "partner_code"
FIELD_PARTNER_NAME: Final = "partner_name"
FIELD_PARTNER_TYPE: Final = "partner_type"
FIELD_PARTNER_ADDRESS: Final = "partner_address"

FIELD_MATERIAL_CODE: Final = "material_code"
FIELD_MATERIAL_NAME: Final = "material_name"
FIELD_MATERIAL_UNIT: Final = "material_unit"

FORM_FIELDS: Final[dict[str, tuple[str, ...]]] = {
    ENTITY_VEHICLES: (
        FIELD_VEHICLE_PLATE,
        FIELD_VEHICLE_TYPE_ID,
        FIELD_VEHICLE_TARE,
        FIELD_VEHICLE_PARTNER_ID,
    ),
    ENTITY_VEHICLE_TYPES: (
        FIELD_VEHICLE_TYPE_NAME,
        FIELD_VEHICLE_TYPE_MIN_TARE,
        FIELD_VEHICLE_TYPE_MAX_TARE,
    ),
    ENTITY_PARTNERS: (
        FIELD_PARTNER_CODE,
        FIELD_PARTNER_NAME,
        FIELD_PARTNER_TYPE,
        FIELD_PARTNER_ADDRESS,
    ),
    ENTITY_MATERIALS: (
        FIELD_MATERIAL_CODE,
        FIELD_MATERIAL_NAME,
        FIELD_MATERIAL_UNIT,
    ),
}

PARTNER_TYPE_OPTIONS: Final[tuple[str, ...]] = ("CUSTOMER", "SUPPLIER", "BOTH")
PARTNER_TYPE_LABELS: Final[dict[str, str]] = {
    "CUSTOMER": "Customer (Pembeli)",
    "SUPPLIER": "Supplier (Pemasok)",
    "BOTH": "Customer & Supplier",
}

# The defaults mirror ``models.master`` (this module may not import it because
# the models import ``sqlalchemy``); ``MasterDataLogic`` validates the values.
DEFAULT_FORM_VALUES: Final[dict[str, dict[str, str]]] = {
    ENTITY_VEHICLES: {
        FIELD_VEHICLE_PLATE: "",
        FIELD_VEHICLE_TYPE_ID: "",
        FIELD_VEHICLE_TARE: "",
        FIELD_VEHICLE_PARTNER_ID: "",
    },
    ENTITY_VEHICLE_TYPES: {
        FIELD_VEHICLE_TYPE_NAME: "",
        FIELD_VEHICLE_TYPE_MIN_TARE: "0.00",
        FIELD_VEHICLE_TYPE_MAX_TARE: "30000.00",
    },
    ENTITY_PARTNERS: {
        FIELD_PARTNER_CODE: "",
        FIELD_PARTNER_NAME: "",
        FIELD_PARTNER_TYPE: "BOTH",
        FIELD_PARTNER_ADDRESS: "",
    },
    ENTITY_MATERIALS: {
        FIELD_MATERIAL_CODE: "",
        FIELD_MATERIAL_NAME: "",
        FIELD_MATERIAL_UNIT: "kg",
    },
}

# --- Plate auto-suggest sources ---------------------------------------------
SOURCE_MASTER: Final = "MASTER"
SOURCE_HISTORY: Final = "HISTORY"

EMPTY_VALUE_DISPLAY: Final = "-"


def format_kg(value: Decimal | int | None) -> str:
    """Render a weight as ``30.000,00 kg`` style text (Indonesian format)."""
    if value is None:
        return EMPTY_VALUE_DISPLAY
    formatted = f"{Decimal(str(value)):,.2f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def format_amount_text(value: Decimal | int | None) -> str:
    """Render a stored amount as plain form text (``50000.00``)."""
    if value is None:
        return ""
    return f"{Decimal(str(value)):f}"


# --- Read only rows published by the Logic layer ----------------------------
@dataclass(frozen=True, slots=True)
class VehicleTypeRow:
    """One ``vehicle_types`` row."""

    id: int
    name: str
    min_tare_kg: Decimal
    max_tare_kg: Decimal

    @property
    def display_label(self) -> str:
        """Short label used in tables and dialogs."""
        return self.name

    @property
    def tare_range_display(self) -> str:
        """The standard empty weight range, e.g. ``0,00 - 30.000,00 kg``."""
        return f"{format_kg(self.min_tare_kg)} - {format_kg(self.max_tare_kg)} kg"

    def as_form_values(self) -> dict[str, str]:
        """Return the editor prefill for this row."""
        return {
            FIELD_VEHICLE_TYPE_NAME: self.name,
            FIELD_VEHICLE_TYPE_MIN_TARE: format_amount_text(self.min_tare_kg),
            FIELD_VEHICLE_TYPE_MAX_TARE: format_amount_text(self.max_tare_kg),
        }


@dataclass(frozen=True, slots=True)
class VehicleRow:
    """One ``vehicles`` row joined with its type and default partner."""

    id: int
    plate_number: str
    vehicle_type_id: int | None = None
    vehicle_type_name: str = ""
    standard_tare_kg: Decimal | None = None
    default_partner_id: int | None = None
    partner_name: str = ""

    @property
    def display_label(self) -> str:
        """Short label used in tables and dialogs."""
        return self.plate_number

    @property
    def vehicle_type_display(self) -> str:
        """Type name or ``-`` when the vehicle has no type yet."""
        return self.vehicle_type_name or EMPTY_VALUE_DISPLAY

    @property
    def tare_display(self) -> str:
        """Standard tare, e.g. ``8.500,00 kg`` or ``-``."""
        if self.standard_tare_kg is None:
            return EMPTY_VALUE_DISPLAY
        return f"{format_kg(self.standard_tare_kg)} kg"

    def as_form_values(self) -> dict[str, str]:
        """Return the editor prefill for this row."""
        return {
            FIELD_VEHICLE_PLATE: self.plate_number,
            FIELD_VEHICLE_TYPE_ID: (
                str(self.vehicle_type_id) if self.vehicle_type_id else ""
            ),
            FIELD_VEHICLE_TARE: format_amount_text(self.standard_tare_kg),
            FIELD_VEHICLE_PARTNER_ID: (
                str(self.default_partner_id) if self.default_partner_id else ""
            ),
        }


@dataclass(frozen=True, slots=True)
class PartnerRow:
    """One ``partners`` row."""

    id: int
    code: str
    name: str
    partner_type: str = "BOTH"
    address: str = ""

    @property
    def display_label(self) -> str:
        """Short label used in tables and dialogs."""
        return f"{self.code} - {self.name}"

    @property
    def partner_type_label(self) -> str:
        """Indonesian label of the stored ``CUSTOMER``/``SUPPLIER``/``BOTH``."""
        return PARTNER_TYPE_LABELS.get(self.partner_type, self.partner_type)

    def as_form_values(self) -> dict[str, str]:
        """Return the editor prefill for this row."""
        return {
            FIELD_PARTNER_CODE: self.code,
            FIELD_PARTNER_NAME: self.name,
            FIELD_PARTNER_TYPE: self.partner_type,
            FIELD_PARTNER_ADDRESS: self.address,
        }


@dataclass(frozen=True, slots=True)
class MaterialRow:
    """One ``materials`` row."""

    id: int
    code: str
    name: str
    unit: str = "kg"

    @property
    def display_label(self) -> str:
        """Short label used in tables and dialogs."""
        return f"{self.code} - {self.name}"

    def as_form_values(self) -> dict[str, str]:
        """Return the editor prefill for this row."""
        return {
            FIELD_MATERIAL_CODE: self.code,
            FIELD_MATERIAL_NAME: self.name,
            FIELD_MATERIAL_UNIT: self.unit,
        }


@dataclass(frozen=True, slots=True)
class OptionChoice:
    """One entry of a dropdown backed by a master data table."""

    value: int | None
    label: str

    @property
    def key(self) -> str:
        """The dropdown key as text (empty for the "not selected" entry)."""
        return "" if self.value is None else str(self.value)


@dataclass(frozen=True, slots=True)
class PlateSuggestion:
    """One hybrid auto-suggest entry of the plate number input."""

    plate_number: str
    source: str = SOURCE_MASTER
    detail: str = ""
    standard_tare_kg: Decimal | None = None

    @property
    def label(self) -> str:
        """Text rendered by the suggestion button."""
        if not self.detail:
            return self.plate_number
        return f"{self.plate_number} - {self.detail}"

    @property
    def is_from_history(self) -> bool:
        """``True`` when the plate was found in the weighing history only."""
        return self.source == SOURCE_HISTORY


@dataclass(frozen=True, slots=True)
class VehicleSnapshot:
    """Minimal vehicle description consumed by the weighing screen."""

    plate_number: str
    vehicle_type_name: str = ""
    standard_tare_kg: Decimal | None = None
    partner_name: str = ""

    @property
    def tare_display(self) -> str:
        """Standard tare, e.g. ``8.500,00 kg`` or ``-``."""
        if self.standard_tare_kg is None:
            return EMPTY_VALUE_DISPLAY
        return f"{format_kg(self.standard_tare_kg)} kg"


# --- Mutable screen state ----------------------------------------------------
@dataclass
class MasterDataState:
    """Everything the Master Data screen renders, plus the editor state."""

    active_entity: str = ENTITY_VEHICLES
    vehicle_types: list[VehicleTypeRow] = field(default_factory=list)
    vehicles: list[VehicleRow] = field(default_factory=list)
    partners: list[PartnerRow] = field(default_factory=list)
    materials: list[MaterialRow] = field(default_factory=list)
    vehicle_type_choices: list[OptionChoice] = field(default_factory=list)
    partner_choices: list[OptionChoice] = field(default_factory=list)

    selected_id: int | None = None
    selected_label: str = ""

    is_form_open: bool = False
    form_entity: str = ""
    form_entity_id: int | None = None
    form_values: dict[str, str] = field(default_factory=dict)
    form_error_message: str = ""

    is_delete_dialog_open: bool = False
    pending_delete_id: int | None = None
    pending_delete_label: str = ""

    plate_query: str = ""
    plate_suggestions: list[PlateSuggestion] = field(default_factory=list)

    is_loading: bool = False
    is_saving: bool = False
    is_deleting: bool = False
    can_delete: bool = False

    error_message: str = ""
    success_message: str = ""

    # ------------------------------------------------------------------
    # Read only views
    # ------------------------------------------------------------------
    @property
    def entity_label(self) -> str:
        """Indonesian label of the active list, e.g. ``Jenis Armada``."""
        return ENTITY_LABELS.get(self.active_entity, self.active_entity)

    @property
    def is_busy(self) -> bool:
        """``True`` while a database task of this module is running."""
        return self.is_loading or self.is_saving or self.is_deleting

    @property
    def is_editing(self) -> bool:
        """``True`` when the open form updates an existing row."""
        return self.form_entity_id is not None

    @property
    def form_title(self) -> str:
        """Dialog title: ``Tambah ...`` or ``Ubah ...``."""
        label = ENTITY_LABELS.get(self.form_entity, self.form_entity)
        action = "Ubah" if self.is_editing else "Tambah"
        return f"{action} {label}"

    @property
    def has_selection(self) -> bool:
        """``True`` when a row of the active list is selected."""
        return self.selected_id is not None

    @property
    def can_create(self) -> bool:
        """``Tambah`` is enabled unless a task is running."""
        return not self.is_busy

    @property
    def can_edit(self) -> bool:
        """``Ubah`` needs one selected row and an idle module."""
        return self.has_selection and not self.is_busy

    @property
    def can_request_delete(self) -> bool:
        """``Hapus`` needs a privileged role and one selected row."""
        return self.can_delete and self.can_edit

    @property
    def active_rows(self) -> list[object]:
        """Rows of the active entity in display order."""
        return self.rows_for(self.active_entity)

    @property
    def active_row_count(self) -> int:
        """Number of rows shown in the active table."""
        return len(self.active_rows)

    @property
    def is_plate_suggest_visible(self) -> bool:
        """The hybrid plate search only belongs to the vehicle list."""
        return self.active_entity == ENTITY_VEHICLES

    @property
    def has_suggestions(self) -> bool:
        """``True`` when at least one plate suggestion is available."""
        return bool(self.plate_suggestions)

    @property
    def suggestion_labels(self) -> list[str]:
        """Labels of the plate suggestions, in display order."""
        return [suggestion.label for suggestion in self.plate_suggestions]

    # ------------------------------------------------------------------
    # List management
    # ------------------------------------------------------------------
    def rows_for(self, entity: str) -> list[object]:
        """Return the cached rows of ``entity``."""
        if entity == ENTITY_VEHICLES:
            return list(self.vehicles)
        if entity == ENTITY_VEHICLE_TYPES:
            return list(self.vehicle_types)
        if entity == ENTITY_PARTNERS:
            return list(self.partners)
        if entity == ENTITY_MATERIALS:
            return list(self.materials)
        raise ValueError(f"Jenis data master tidak dikenal: {entity}.")

    def set_rows(self, entity: str, rows: list[object]) -> None:
        """Replace the cached rows of ``entity`` after a reload."""
        if entity == ENTITY_VEHICLES:
            self.vehicles = list(rows)
        elif entity == ENTITY_VEHICLE_TYPES:
            self.vehicle_types = list(rows)
        elif entity == ENTITY_PARTNERS:
            self.partners = list(rows)
        elif entity == ENTITY_MATERIALS:
            self.materials = list(rows)
        else:
            raise ValueError(f"Jenis data master tidak dikenal: {entity}.")
        if entity != self.active_entity or self.selected_id is None:
            return
        if self.find_row(entity, self.selected_id) is None:
            self.clear_selection()

    def set_choices(
        self,
        vehicle_types: list[VehicleTypeRow],
        partners: list[PartnerRow],
    ) -> None:
        """Refresh the dropdown options of the vehicle editor."""
        self.vehicle_type_choices = [
            OptionChoice(value=None, label="Tanpa jenis armada"),
            *[OptionChoice(value=row.id, label=row.name) for row in vehicle_types],
        ]
        self.partner_choices = [
            OptionChoice(value=None, label="Tanpa relasi default"),
            *[
                OptionChoice(value=row.id, label=row.display_label)
                for row in partners
            ],
        ]

    def select_entity(self, entity: str) -> None:
        """Switch the visible list and reset every transient detail."""
        if entity not in ENTITY_ORDER:
            raise ValueError(f"Jenis data master tidak dikenal: {entity}.")
        self.active_entity = entity
        self.clear_selection()
        self.close_form()
        self.clear_plate_suggestions()

    def find_row(self, entity: str, row_id: int | None) -> object | None:
        """Return the cached row with ``row_id`` from ``entity``, if any."""
        if row_id is None:
            return None
        for row in self.rows_for(entity):
            if getattr(row, "id", None) == row_id:
                return row
        return None

    def select_row(self, row_id: int | None, label: str = "") -> None:
        """Mark one row of the active list as selected."""
        self.selected_id = row_id
        self.selected_label = label if row_id is not None else ""

    def clear_selection(self) -> None:
        """Drop the current row selection."""
        self.selected_id = None
        self.selected_label = ""

    # ------------------------------------------------------------------
    # Editor form
    # ------------------------------------------------------------------
    def open_form(
        self,
        entity: str,
        values: dict[str, str] | None = None,
        *,
        entity_id: int | None = None,
        label: str = "",
    ) -> None:
        """Open the create (``entity_id is None``) or update form."""
        if entity not in FORM_FIELDS:
            raise ValueError(f"Form data master tidak dikenal: {entity}.")
        source = DEFAULT_FORM_VALUES[entity] if values is None else values
        self.form_entity = entity
        self.form_entity_id = entity_id
        self.form_values = {
            name: str(source.get(name, "")) for name in FORM_FIELDS[entity]
        }
        self.form_error_message = ""
        self.is_form_open = True
        self.selected_label = label or self.selected_label

    def close_form(self) -> None:
        """Close the form and forget every typed value."""
        self.is_form_open = False
        self.form_entity = ""
        self.form_entity_id = None
        self.form_values = {}
        self.form_error_message = ""

    def set_form_input(self, name: str, value: str | None) -> None:
        """Store one form edit (``name`` must belong to the open form)."""
        if not self.is_form_open or name not in FORM_FIELDS.get(
            self.form_entity, ()
        ):
            raise ValueError(f"Kolom form tidak dikenal: {name}.")
        self.form_values[name] = value or ""
        self.form_error_message = ""

    def form_value(self, name: str) -> str:
        """Return the typed value of one field (empty when unknown)."""
        return self.form_values.get(name, "")

    def form_inputs(self) -> dict[str, str]:
        """Return a copy of the typed values of the open form."""
        return dict(self.form_values)

    def set_form_error(self, message: str) -> None:
        """Publish an Indonesian validation message inside the form."""
        self.form_error_message = message

    # ------------------------------------------------------------------
    # Delete confirmation
    # ------------------------------------------------------------------
    def open_delete_dialog(self, row_id: int, label: str) -> None:
        """Remember which row the delete confirmation belongs to."""
        self.pending_delete_id = row_id
        self.pending_delete_label = label
        self.is_delete_dialog_open = True

    def close_delete_dialog(self) -> None:
        """Forget the pending deletion."""
        self.pending_delete_id = None
        self.pending_delete_label = ""
        self.is_delete_dialog_open = False


    # ------------------------------------------------------------------
    # Hybrid plate auto-suggest
    # ------------------------------------------------------------------
    def set_plate_query(self, value: str | None) -> None:
        """Store the typed plate fragment and drop stale suggestions."""
        self.plate_query = value or ""
        if not self.plate_query.strip():
            self.clear_plate_suggestions()

    def set_plate_suggestions(self, suggestions: list[PlateSuggestion]) -> None:
        """Publish the suggestions returned by the Logic layer."""
        self.plate_suggestions = list(suggestions)

    def clear_plate_suggestions(self) -> None:
        """Remove every rendered suggestion."""
        self.plate_suggestions = []

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------
    def clear_messages(self) -> None:
        """Clear both the error and the success banner."""
        self.error_message = ""
        self.success_message = ""
