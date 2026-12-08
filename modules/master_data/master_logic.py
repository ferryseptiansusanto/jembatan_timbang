"""Business rules of the Master Data module (Task T2.1.1).

The Logic layer is 100% headless: it imports ``sqlalchemy`` and ``models`` but
never ``flet``, so every rule is tested with ``pytest`` without a GUI window
(``.cline/rules/02-architecture-mvvc.md``).

Scope (``20-1-app-blueprint.md`` + ``20-2-weighbridge-domain.md``):

* read the four master tables into :class:`MasterDataState` (vehicle types,
  vehicles, partners, materials) plus the dropdown choices of the vehicle form,
* validate and persist the CRUD forms inside :meth:`BaseLogic._mutate`, always
  storing plate numbers through :func:`models.master.normalize_plate_number`,
* delete rows only for Admin/Supervisor and always record an ``AuditLog`` row,
* provide the hybrid plate number auto-suggest ("Master Data" first, then the
  weighing history once ``weighing_tickets`` exists) and the vehicle snapshot
  lookup reused by the weighing screen.

Duplicate values are rejected with a friendly ``ValueError`` before commit; the
unique constraints of the tables stay the last line of defence.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core import permissions
from core.base_logic import BaseLogic
from core.exceptions import PermissionDeniedError
from models.base import Base
from models.master import (
    DEFAULT_MATERIAL_UNIT,
    MAX_CODE_LENGTH,
    MAX_NAME_LENGTH,
    Material,
    Partner,
    PartnerType,
    Vehicle,
    VehicleType,
    normalize_plate_number,
    sanitize_plate_number,
)
from models.transaction import AuditLog
from modules.master_data.master_state import (
    ENTITY_LABELS,
    ENTITY_MATERIALS,
    ENTITY_PARTNERS,
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    FIELD_MATERIAL_CODE,
    FIELD_MATERIAL_NAME,
    FIELD_MATERIAL_UNIT,
    FIELD_PARTNER_ADDRESS,
    FIELD_PARTNER_CODE,
    FIELD_PARTNER_NAME,
    FIELD_PARTNER_TYPE,
    FIELD_VEHICLE_PARTNER_ID,
    FIELD_VEHICLE_PLATE,
    FIELD_VEHICLE_TARE,
    FIELD_VEHICLE_TYPE_ID,
    FIELD_VEHICLE_TYPE_MAX_TARE,
    FIELD_VEHICLE_TYPE_MIN_TARE,
    FIELD_VEHICLE_TYPE_NAME,
    PARTNER_TYPE_OPTIONS,
    SOURCE_HISTORY,
    SOURCE_MASTER,
    MasterDataState,
    MaterialRow,
    PartnerRow,
    PlateSuggestion,
    VehicleRow,
    VehicleSnapshot,
    VehicleTypeRow,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_CREATE_MASTER",
    "ACTION_DELETE_MASTER",
    "ACTION_UPDATE_MASTER",
    "ERROR_DELETE_FORBIDDEN",
    "MAX_TARE_KG",
    "SUGGESTION_LIMIT",
    "MasterDataLogic",
    "build_material_values",
    "build_partner_values",
    "build_vehicle_type_values",
    "build_vehicle_values",
    "normalize_code",
    "normalize_optional_text",
    "normalize_text",
    "normalize_unit",
    "parse_amount",
    "parse_amount_field",
    "parse_choice_id",
    "parse_optional_amount",
    "parse_partner_type",
]

# --- Audit trail -------------------------------------------------------------
ACTION_CREATE_MASTER: Final = "CREATE_MASTER_DATA"
ACTION_UPDATE_MASTER: Final = "UPDATE_MASTER_DATA"
ACTION_DELETE_MASTER: Final = "DELETE_MASTER_DATA"

# --- Numeric and text policy -------------------------------------------------
AMOUNT_QUANTUM: Final = Decimal("0.01")
MAX_TARE_KG: Final = Decimal("1000000.00")
MAX_ADDRESS_LENGTH: Final = 255
MAX_UNIT_LENGTH: Final = 20
SUGGESTION_LIMIT: Final = 8
MIN_SUGGESTION_LENGTH: Final = 1
HISTORY_TABLE_NAME: Final = "weighing_tickets"

# ``8.500`` and ``30.000`` are Indonesian thousands; ``8500.5`` stays a decimal.
_THOUSANDS_PATTERN: Final = re.compile(r"^\d{1,3}(\.\d{3})+$")

# --- Indonesian messages -----------------------------------------------------
ERROR_STATE_NOT_READY: Final = "State modul Master Data belum siap."
ERROR_UNKNOWN_ENTITY: Final = "Jenis data master tidak dikenal: {entity}."
ERROR_DELETE_FORBIDDEN: Final = (
    "Penghapusan data master hanya dapat dilakukan oleh Admin atau Supervisor."
)
ERROR_ROW_NOT_FOUND: Final = (
    "Data yang dipilih sudah tidak ada. Muat ulang daftar data."
)
ERROR_VEHICLE_TYPE_MISSING: Final = "Jenis armada yang dipilih tidak ditemukan."
ERROR_PARTNER_MISSING: Final = "Relasi yang dipilih tidak ditemukan."
ERROR_PARTNER_TYPE: Final = "Jenis relasi harus CUSTOMER, SUPPLIER, atau BOTH."
ERROR_TARE_RANGE: Final = (
    "Batas atas berat kosong harus lebih besar atau sama dengan batas bawah."
)
ERROR_TARE_TOO_LARGE: Final = (
    "Berat kosong tidak wajar (maksimal 1.000.000 kg)."
)
ERROR_NEGATIVE_AMOUNT: Final = "{label} tidak boleh negatif."
ERROR_DUPLICATE: Final = "{label} '{value}' sudah terdaftar. Gunakan nilai lain."
ERROR_INVALID_NUMBER: Final = "{label} harus berupa angka yang valid."
ERROR_REQUIRED: Final = "{label} wajib diisi."
ERROR_TOO_LONG: Final = "{label} maksimal {length} karakter."
ERROR_CODE_WITH_SPACE: Final = "{label} tidak boleh mengandung spasi."
ERROR_INVALID_CHOICE: Final = "{label} yang dipilih tidak valid."

SUCCESS_CREATED: Final = "Data {label} berhasil ditambahkan."
SUCCESS_UPDATED: Final = "Data {label} berhasil diperbarui."
SUCCESS_DELETED: Final = "Data {label} berhasil dihapus."

_ENTITY_MODELS: Final[dict[str, type[Base]]] = {
    ENTITY_VEHICLES: Vehicle,
    ENTITY_VEHICLE_TYPES: VehicleType,
    ENTITY_PARTNERS: Partner,
    ENTITY_MATERIALS: Material,
}

_ENTITY_TABLES: Final[dict[str, str]] = {
    ENTITY_VEHICLES: "vehicles",
    ENTITY_VEHICLE_TYPES: "vehicle_types",
    ENTITY_PARTNERS: "partners",
    ENTITY_MATERIALS: "materials",
}

# entity -> (unique column, Indonesian label used inside the error message)
_UNIQUE_COLUMNS: Final[dict[str, tuple[str, str]]] = {
    ENTITY_VEHICLES: ("plate_number", "Nomor polisi"),
    ENTITY_VEHICLE_TYPES: ("name", "Nama jenis armada"),
    ENTITY_PARTNERS: ("code", "Kode relasi"),
    ENTITY_MATERIALS: ("code", "Kode material"),
}


# =============================================================================
# Pure validation helpers (imported by the Logic layer and by the tests)
# =============================================================================
def normalize_text(
    raw_value: str | None,
    label: str,
    *,
    max_length: int = MAX_NAME_LENGTH,
) -> str:
    """Return ``raw_value`` collapsed to single spaces and validated."""
    text = " ".join((raw_value or "").split())
    if not text:
        raise ValueError(ERROR_REQUIRED.format(label=label))
    if len(text) > max_length:
        raise ValueError(ERROR_TOO_LONG.format(label=label, length=max_length))
    return text


def normalize_optional_text(
    raw_value: str | None,
    label: str,
    *,
    max_length: int = MAX_ADDRESS_LENGTH,
) -> str | None:
    """Return the collapsed optional text, or ``None`` when it is empty."""
    text = " ".join((raw_value or "").split())
    if not text:
        return None
    if len(text) > max_length:
        raise ValueError(ERROR_TOO_LONG.format(label=label, length=max_length))
    return text


def normalize_code(
    raw_value: str | None,
    label: str,
    *,
    max_length: int = MAX_CODE_LENGTH,
) -> str:
    """Return the code in capitals without spaces (``cust-001`` -> ``CUST-001``)."""
    text = normalize_text(raw_value, label, max_length=max_length)
    if " " in text:
        raise ValueError(ERROR_CODE_WITH_SPACE.format(label=label))
    return text.upper()


def normalize_unit(raw_value: str | None) -> str:
    """Return the material unit in lower case (``KG`` -> ``kg``)."""
    raw_text = (raw_value or "").strip() or DEFAULT_MATERIAL_UNIT
    text = normalize_text(raw_text, "Satuan", max_length=MAX_UNIT_LENGTH)
    return text.lower()


def parse_amount(raw_value: str | None, label: str) -> Decimal:
    """Parse an Indonesian or plain decimal amount into :class:`Decimal`."""
    text = (raw_value or "").strip().replace(" ", "")
    if not text:
        raise ValueError(ERROR_REQUIRED.format(label=label))
    if "." in text and "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    elif _THOUSANDS_PATTERN.match(text):
        text = text.replace(".", "")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(ERROR_INVALID_NUMBER.format(label=label)) from exc
    if not value.is_finite():
        raise ValueError(ERROR_INVALID_NUMBER.format(label=label))
    return value


def _quantize(value: Decimal, label: str) -> Decimal:
    """Round ``value`` to two decimals and reject negative amounts."""
    if value < 0:
        raise ValueError(ERROR_NEGATIVE_AMOUNT.format(label=label))
    if value > MAX_TARE_KG:
        raise ValueError(ERROR_TARE_TOO_LARGE)
    return value.quantize(AMOUNT_QUANTUM, rounding=ROUND_HALF_UP)


def parse_amount_field(raw_value: str | None, label: str) -> Decimal:
    """Parse a mandatory non negative amount rounded to two decimals."""
    return _quantize(parse_amount(raw_value, label), label)


def parse_optional_amount(raw_value: str | None, label: str) -> Decimal | None:
    """Parse an optional amount; an empty value stays ``None``."""
    if not (raw_value or "").strip():
        return None
    return _quantize(parse_amount(raw_value, label), label)


def parse_choice_id(raw_value: str | None, label: str) -> int | None:
    """Parse a dropdown value into a primary key (empty stays ``None``)."""
    text = (raw_value or "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise ValueError(ERROR_INVALID_CHOICE.format(label=label))
    return int(text)


# =============================================================================
# Form payload builders (one per entity)
# =============================================================================
def build_vehicle_type_values(payload: Mapping[str, str]) -> dict[str, Any]:
    """Validate the vehicle type form and return the column values."""
    name = normalize_text(
        payload.get(FIELD_VEHICLE_TYPE_NAME),
        "Nama jenis armada",
        max_length=MAX_NAME_LENGTH,
    )
    min_tare = parse_amount_field(
        payload.get(FIELD_VEHICLE_TYPE_MIN_TARE),
        "Batas bawah berat kosong",
    )
    max_tare = parse_amount_field(
        payload.get(FIELD_VEHICLE_TYPE_MAX_TARE),
        "Batas atas berat kosong",
    )
    if max_tare < min_tare:
        raise ValueError(ERROR_TARE_RANGE)
    return {"name": name, "min_tare_kg": min_tare, "max_tare_kg": max_tare}


def build_vehicle_values(payload: Mapping[str, str]) -> dict[str, Any]:
    """Validate the vehicle form; the plate number is always normalized."""
    plate_number = normalize_plate_number(payload.get(FIELD_VEHICLE_PLATE))
    return {
        "plate_number": plate_number,
        "vehicle_type_id": parse_choice_id(
            payload.get(FIELD_VEHICLE_TYPE_ID), "Jenis armada"
        ),
        "standard_tare_kg": parse_optional_amount(
            payload.get(FIELD_VEHICLE_TARE), "Berat tara standar"
        ),
        "default_partner_id": parse_choice_id(
            payload.get(FIELD_VEHICLE_PARTNER_ID), "Relasi default"
        ),
    }


def build_partner_values(payload: Mapping[str, str]) -> dict[str, Any]:
    """Validate the partner form and return the column values."""
    return {
        "code": normalize_code(payload.get(FIELD_PARTNER_CODE), "Kode relasi"),
        "name": normalize_text(
            payload.get(FIELD_PARTNER_NAME),
            "Nama relasi",
            max_length=MAX_NAME_LENGTH,
        ),
        "partner_type": parse_partner_type(payload.get(FIELD_PARTNER_TYPE)),
        "address": normalize_optional_text(
            payload.get(FIELD_PARTNER_ADDRESS),
            "Alamat",
            max_length=MAX_ADDRESS_LENGTH,
        ),
    }


def build_material_values(payload: Mapping[str, str]) -> dict[str, Any]:
    """Validate the material form and return the column values."""
    return {
        "code": normalize_code(payload.get(FIELD_MATERIAL_CODE), "Kode material"),
        "name": normalize_text(
            payload.get(FIELD_MATERIAL_NAME),
            "Nama material",
            max_length=MAX_NAME_LENGTH,
        ),
        "unit": normalize_unit(payload.get(FIELD_MATERIAL_UNIT)),
    }


VALIDATORS: Final[dict[str, Callable[[Mapping[str, str]], dict[str, Any]]]] = {
    ENTITY_VEHICLES: build_vehicle_values,
    ENTITY_VEHICLE_TYPES: build_vehicle_type_values,
    ENTITY_PARTNERS: build_partner_values,
    ENTITY_MATERIALS: build_material_values,
}



def parse_partner_type(raw_value: str | None) -> PartnerType:
    """Return the :class:`PartnerType` of the typed dropdown value."""
    text = (raw_value or "").strip().upper()
    if text not in PARTNER_TYPE_OPTIONS:
        raise ValueError(ERROR_PARTNER_TYPE)
    return PartnerType(text)


# =============================================================================
# Row helpers
# =============================================================================
def _as_decimal(value: Any) -> Decimal | None:
    """Return ``value`` as :class:`Decimal` (``None`` stays ``None``)."""
    if value is None:
        return None
    return Decimal(str(value))


def _partner_type_text(value: Any) -> str:
    """Return the stored partner type as plain text (``BOTH`` by default)."""
    if isinstance(value, PartnerType):
        return value.value
    text = str(value or "").strip().upper()
    return text or PartnerType.BOTH.value


def _vehicle_type_row(row: VehicleType) -> VehicleTypeRow:
    """Build the read only row of one ``vehicle_types`` record."""
    return VehicleTypeRow(
        id=row.id,
        name=row.name,
        min_tare_kg=_as_decimal(row.min_tare_kg) or Decimal("0.00"),
        max_tare_kg=_as_decimal(row.max_tare_kg) or Decimal("0.00"),
    )


def _partner_row(row: Partner) -> PartnerRow:
    """Build the read only row of one ``partners`` record."""
    return PartnerRow(
        id=row.id,
        code=row.code,
        name=row.name,
        partner_type=_partner_type_text(row.partner_type),
        address=row.address or "",
    )


def _vehicle_row(row: Vehicle) -> VehicleRow:
    """Build the read only row of one ``vehicles`` record."""
    vehicle_type = row.vehicle_type
    partner = row.default_partner
    return VehicleRow(
        id=row.id,
        plate_number=row.plate_number,
        vehicle_type_id=row.vehicle_type_id,
        vehicle_type_name=vehicle_type.name if vehicle_type is not None else "",
        standard_tare_kg=_as_decimal(row.standard_tare_kg),
        default_partner_id=row.default_partner_id,
        partner_name=partner.name if partner is not None else "",
    )


def _material_row(row: Material) -> MaterialRow:
    """Build the read only row of one ``materials`` record."""
    return MaterialRow(
        id=row.id,
        code=row.code,
        name=row.name,
        unit=row.unit or DEFAULT_MATERIAL_UNIT,
    )


def _audit_details(entity: str, row: Base) -> str:
    """Describe ``row`` inside the ``AuditLog.details`` column."""
    if entity == ENTITY_VEHICLES:
        plate = getattr(row, "plate_number", "")
        return f"Kendaraan {plate} (id {row.id})."
    if entity == ENTITY_VEHICLE_TYPES:
        name = getattr(row, "name", "")
        return f"Jenis armada {name} (id {row.id})."
    if entity == ENTITY_PARTNERS:
        code = getattr(row, "code", "")
        name = getattr(row, "name", "")
        return f"Relasi {code} - {name} (id {row.id})."
    code = getattr(row, "code", "")
    name = getattr(row, "name", "")
    return f"Material {code} - {name} (id {row.id})."


def _insert_audit(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    details: str,
    target_table: str,
    target_id: int,
) -> None:
    """Append one ``AuditLog`` row to the current transaction."""
    if user_id is None:
        logger.info("Audit %s dilewati: pengguna belum diketahui.", action)
        return
    session.add(
        AuditLog(
            user_id=user_id,
            action=action,
            target_table=target_table,
            target_id=target_id,
            details=details,
        )
    )


# =============================================================================
# Logic layer
# =============================================================================
class MasterDataLogic(BaseLogic):
    """Business rules of the Master Data CRUD screen."""

    def __init__(
        self,
        state: MasterDataState | None = None,
        session: Session | None = None,
        *,
        role: str | None = None,
        user_id: int | None = None,
    ) -> None:
        super().__init__(state, session)
        self.role = role
        self.user_id = user_id
        self.apply_role(role, user_id)

    # ------------------------------------------------------------------
    # Session identity and permissions
    # ------------------------------------------------------------------
    def apply_role(
        self,
        role: str | None,
        user_id: int | None = None,
    ) -> None:
        """Store the logged in identity and refresh ``state.can_delete``."""
        self.role = role
        self.user_id = user_id
        if self.state is not None:
            self.state.can_delete = permissions.can_delete_master_data(role)

    def _require_state(self) -> MasterDataState:
        """Return the injected state or fail with a clear message."""
        if self.state is None:
            raise ValueError(ERROR_STATE_NOT_READY)
        return self.state

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------
    def load_all(self) -> None:
        """Reload the four master tables and the dropdown choices."""
        state = self._require_state()
        rows = self._read(self._select_rows)
        for entity in (
            ENTITY_VEHICLES,
            ENTITY_VEHICLE_TYPES,
            ENTITY_PARTNERS,
            ENTITY_MATERIALS,
        ):
            state.set_rows(entity, rows[entity])
        state.set_choices(rows[ENTITY_VEHICLE_TYPES], rows[ENTITY_PARTNERS])

    @staticmethod
    def _select_rows(session: Session) -> dict[str, list[object]]:
        """Read every master reference table ordered for display."""
        vehicle_types = [
            _vehicle_type_row(row)
            for row in session.scalars(
                select(VehicleType).order_by(VehicleType.name)
            )
        ]
        partners = [
            _partner_row(row)
            for row in session.scalars(select(Partner).order_by(Partner.name))
        ]
        vehicles = [
            _vehicle_row(row)
            for row in session.scalars(
                select(Vehicle).order_by(Vehicle.plate_number)
            )
        ]
        materials = [
            _material_row(row)
            for row in session.scalars(select(Material).order_by(Material.name))
        ]
        return {
            ENTITY_VEHICLES: vehicles,
            ENTITY_VEHICLE_TYPES: vehicle_types,
            ENTITY_PARTNERS: partners,
            ENTITY_MATERIALS: materials,
        }

    def find_vehicle(self, plate_number: str | None) -> VehicleSnapshot | None:
        """Return the master snapshot of ``plate_number`` when it exists."""
        try:
            normalized = normalize_plate_number(plate_number)
        except ValueError:
            return None
        return self._read(
            lambda session: self._select_vehicle_snapshot(session, normalized)
        )

    @staticmethod
    def _select_vehicle_snapshot(
        session: Session,
        plate_number: str,
    ) -> VehicleSnapshot | None:
        """Read one vehicle joined with its type and default partner."""
        row = session.scalars(
            select(Vehicle).where(Vehicle.plate_number == plate_number)
        ).first()
        if row is None:
            return None
        vehicle_type = row.vehicle_type
        partner = row.default_partner
        return VehicleSnapshot(
            plate_number=row.plate_number,
            vehicle_type_name=vehicle_type.name if vehicle_type is not None else "",
            standard_tare_kg=_as_decimal(row.standard_tare_kg),
            partner_name=partner.name if partner is not None else "",
        )

    # ------------------------------------------------------------------
    # Hybrid plate auto-suggest (master data first, then history)
    # ------------------------------------------------------------------
    def suggest_plate_numbers(self, query: str | None) -> list[PlateSuggestion]:
        """Return the plate suggestions of the typed fragment."""
        state = self._require_state()
        normalized = sanitize_plate_number(query)
        if len(normalized) < MIN_SUGGESTION_LENGTH:
            state.set_plate_suggestions([])
            return []
        suggestions = self._read(
            lambda session: self._select_suggestions(session, normalized)
        )
        state.set_plate_suggestions(suggestions)
        return suggestions

    @classmethod
    def _select_suggestions(
        cls,
        session: Session,
        prefix: str,
    ) -> list[PlateSuggestion]:
        """Read the master matches and top them up from the history."""
        pattern = f"{prefix}%"
        suggestions = [
            PlateSuggestion(
                plate_number=row.plate_number,
                source=SOURCE_MASTER,
                detail=(
                    row.vehicle_type.name
                    if row.vehicle_type is not None
                    else "Master data"
                ),
                standard_tare_kg=_as_decimal(row.standard_tare_kg),
            )
            for row in session.scalars(
                select(Vehicle)
                .where(Vehicle.plate_number.like(pattern))
                .order_by(Vehicle.plate_number)
                .limit(SUGGESTION_LIMIT)
            )
        ]
        seen = {suggestion.plate_number for suggestion in suggestions}
        if len(suggestions) >= SUGGESTION_LIMIT:
            return suggestions
        for plate_number, ticket_count in cls._select_history_plates(
            session, pattern
        ):
            if plate_number in seen:
                continue
            seen.add(plate_number)
            suggestions.append(
                PlateSuggestion(
                    plate_number=plate_number,
                    source=SOURCE_HISTORY,
                    detail=f"{ticket_count} tiket terakhir",
                )
            )
            if len(suggestions) >= SUGGESTION_LIMIT:
                break
        return suggestions

    @staticmethod
    def _select_history_plates(
        session: Session,
        pattern: str,
    ) -> list[tuple[str, int]]:
        """Return ``(plate_number, ticket_count)`` from the weighing history.

        The ``weighing_tickets`` table arrives with a later task, so the query
        is skipped while the table is still absent.
        """
        if HISTORY_TABLE_NAME not in Base.metadata.tables:
            return []
        table = Base.metadata.tables[HISTORY_TABLE_NAME]
        if "plate_number" not in table.columns:
            return []
        plate_column = table.columns["plate_number"]
        statement = (
            select(plate_column, func.count())
            .where(plate_column.like(pattern))
            .group_by(plate_column)
            .order_by(func.count().desc(), plate_column)
            .limit(SUGGESTION_LIMIT)
        )
        return [
            (str(plate), int(count))
            for plate, count in session.execute(statement).all()
            if plate
        ]



    # ------------------------------------------------------------------
    # Create / update
    # ------------------------------------------------------------------
    def save_entity(
        self,
        entity: str,
        payload: Mapping[str, str],
        *,
        entity_id: int | None = None,
    ) -> bool:
        """Validate and persist one master data form.

        Returns ``True`` when the transaction is committed. A rejected value
        fills ``state.form_error_message`` (and ``state.error_message``) with an
        Indonesian message instead of raising.
        """
        state = self._require_state()
        self._clear_messages()
        state.form_error_message = ""
        validator = VALIDATORS.get(entity)
        if validator is None:
            raise ValueError(ERROR_UNKNOWN_ENTITY.format(entity=entity))
        try:
            values = validator(payload)
        except ValueError as exc:
            message = str(exc)
            state.set_form_error(message)
            self._set_error(message)
            return False
        saved = self._mutate(
            lambda session: self._persist(
                session, entity, entity_id, values
            )
        )
        if saved is None:
            state.set_form_error(state.error_message)
            return False
        state.set_form_error("")
        label = ENTITY_LABELS.get(entity, entity)
        template = SUCCESS_UPDATED if entity_id is not None else SUCCESS_CREATED
        self._set_success(template.format(label=label))
        state.select_row(saved, self._row_label(entity, saved, values))
        return True

    def _persist(
        self,
        session: Session,
        entity: str,
        entity_id: int | None,
        values: Mapping[str, Any],
    ) -> int:
        """Insert or update one row plus its audit trail entry."""
        model = _ENTITY_MODELS[entity]
        if entity == ENTITY_VEHICLES:
            self._ensure_vehicle_references(session, values)
        self._ensure_unique_value(session, entity, values, entity_id)
        row: Base | None = None
        if entity_id is not None:
            row = session.get(model, entity_id)
            if row is None:
                raise ValueError(ERROR_ROW_NOT_FOUND)
        created = row is None
        if row is None:
            row = model()
            session.add(row)
        for column, value in values.items():
            setattr(row, column, value)
        session.flush()
        _insert_audit(
            session,
            user_id=self.user_id,
            action=ACTION_CREATE_MASTER if created else ACTION_UPDATE_MASTER,
            details=_audit_details(entity, row),
            target_table=_ENTITY_TABLES[entity],
            target_id=row.id,
        )
        return row.id

    @staticmethod
    def _row_label(
        entity: str,
        row_id: int,
        values: Mapping[str, Any],
    ) -> str:
        """Return the label used when the saved row becomes the selection."""
        del row_id
        if entity == ENTITY_VEHICLES:
            return str(values.get("plate_number", ""))
        if entity == ENTITY_VEHICLE_TYPES:
            return str(values.get("name", ""))
        return f"{values.get('code', '')} - {values.get('name', '')}"


    @staticmethod
    def _ensure_unique_value(
        session: Session,
        entity: str,
        values: Mapping[str, Any],
        entity_id: int | None,
    ) -> None:
        """Reject a duplicate plate/name/code before the commit."""
        column_name, label = _UNIQUE_COLUMNS[entity]
        value = values.get(column_name)
        if value is None:
            return
        model = _ENTITY_MODELS[entity]
        column = getattr(model, column_name)
        statement = select(model.id).where(column == value)
        if entity_id is not None:
            statement = statement.where(model.id != entity_id)
        if session.scalars(statement).first() is not None:
            raise ValueError(ERROR_DUPLICATE.format(label=label, value=value))

    @staticmethod
    def _ensure_vehicle_references(
        session: Session,
        values: Mapping[str, Any],
    ) -> None:
        """Reject a vehicle whose dropdown values vanished meanwhile."""
        vehicle_type_id = values.get("vehicle_type_id")
        if (
            vehicle_type_id is not None
            and session.get(VehicleType, vehicle_type_id) is None
        ):
            raise ValueError(ERROR_VEHICLE_TYPE_MISSING)
        partner_id = values.get("default_partner_id")
        if partner_id is not None and session.get(Partner, partner_id) is None:
            raise ValueError(ERROR_PARTNER_MISSING)

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------
    def delete_entity(self, entity: str, entity_id: int) -> bool:
        """Delete one master data row; Admin/Supervisor only."""
        state = self._require_state()
        self._clear_messages()
        if entity not in _ENTITY_MODELS:
            raise ValueError(ERROR_UNKNOWN_ENTITY.format(entity=entity))
        if not permissions.can_delete_master_data(self.role):
            self._set_error(ERROR_DELETE_FORBIDDEN)
            raise PermissionDeniedError(ERROR_DELETE_FORBIDDEN)
        deleted = self._mutate(
            lambda session: self._persist_delete(session, entity, entity_id)
        )
        if deleted is None:
            return False
        label = ENTITY_LABELS.get(entity, entity)
        self._set_success(SUCCESS_DELETED.format(label=label))
        state.clear_selection()
        return True

    def _persist_delete(
        self,
        session: Session,
        entity: str,
        entity_id: int,
    ) -> int:
        """Delete one row and keep its description in the audit trail."""
        model = _ENTITY_MODELS[entity]
        row = session.get(model, entity_id)
        if row is None:
            raise ValueError(ERROR_ROW_NOT_FOUND)
        details = _audit_details(entity, row)
        session.delete(row)
        session.flush()
        _insert_audit(
            session,
            user_id=self.user_id,
            action=ACTION_DELETE_MASTER,
            details=details,
            target_table=_ENTITY_TABLES[entity],
            target_id=entity_id,
        )
        return entity_id
