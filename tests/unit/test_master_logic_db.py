"""Database behaviour of ``MasterDataLogic`` (Task T2.1.1).

An isolated in-memory SQLite database (``StaticPool`` plus ``PRAGMA
foreign_keys=ON``) keeps the CRUD, uniqueness, permission, audit and
auto-suggest cases fast and independent from the PostgreSQL test server
(``06-testing-pytest.md``). ``Base.metadata.create_all()`` is only used inside
the fixture, as the rule allows.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core import permissions, security
from core.exceptions import PermissionDeniedError
from models.auth import User, UserRole
from models.base import Base
from models.master import Material, Partner, PartnerType, Vehicle, VehicleType
from models.transaction import AuditLog
from modules.master_data.master_logic import (
    ACTION_CREATE_MASTER,
    ACTION_DELETE_MASTER,
    ACTION_UPDATE_MASTER,
    ERROR_DELETE_FORBIDDEN,
    MasterDataLogic,
)
from modules.master_data.master_state import (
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
    SOURCE_HISTORY,
    SOURCE_MASTER,
    MasterDataState,
)


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lower the PBKDF2 work factor so credential cases stay fast."""
    monkeypatch.setattr(security, "ITERATIONS", 1_000)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite engine with every model table created."""
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, future=True
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Session bound to the isolated engine."""
    with Session(bind=engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def admin(session: Session) -> User:
    """Active administrator used as the audit actor."""
    account = User(
        username="admin",
        full_name="Administrator",
        role=UserRole.ADMIN,
        is_active=True,
    )
    account.set_password("Rahasia#2026")
    account.set_pin("123456")
    session.add(account)
    session.commit()
    return account


@pytest.fixture
def operator(session: Session) -> User:
    """Active operator that may create but never delete master data."""
    account = User(
        username="operator",
        full_name="Operator Pos Timbang",
        role=UserRole.OPERATOR,
        is_active=True,
    )
    account.set_password("Rahasia#2026")
    account.set_pin("123456")
    session.add(account)
    session.commit()
    return account


@pytest.fixture
def state() -> MasterDataState:
    """Empty Master Data state."""
    return MasterDataState()


@pytest.fixture
def logic(state: MasterDataState, session: Session, admin: User) -> MasterDataLogic:
    """Logic layer acting as an administrator on the isolated session."""
    return MasterDataLogic(
        state,
        session,
        role=permissions.ROLE_ADMIN,
        user_id=admin.id,
    )


def vehicle_type_payload(
    name: str = "Tronton",
    min_tare: str = "7000",
    max_tare: str = "12000",
) -> dict[str, str]:
    """Return a valid vehicle type form payload."""
    return {
        FIELD_VEHICLE_TYPE_NAME: name,
        FIELD_VEHICLE_TYPE_MIN_TARE: min_tare,
        FIELD_VEHICLE_TYPE_MAX_TARE: max_tare,
    }


def partner_payload(
    code: str = "CUST-001",
    name: str = "PT Sumber Makmur",
    partner_type: str = "CUSTOMER",
) -> dict[str, str]:
    """Return a valid partner form payload."""
    return {
        FIELD_PARTNER_CODE: code,
        FIELD_PARTNER_NAME: name,
        FIELD_PARTNER_TYPE: partner_type,
        FIELD_PARTNER_ADDRESS: "Jl. Raya 1",
    }


def material_payload(
    code: str = "MTL-001",
    name: str = "Pasir",
    unit: str = "kg",
) -> dict[str, str]:
    """Return a valid material form payload."""
    return {
        FIELD_MATERIAL_CODE: code,
        FIELD_MATERIAL_NAME: name,
        FIELD_MATERIAL_UNIT: unit,
    }


def vehicle_payload(
    plate: str = "L 1234 AB",
    type_id: str = "",
    tare: str = "",
    partner_id: str = "",
) -> dict[str, str]:
    """Return a valid vehicle form payload."""
    return {
        FIELD_VEHICLE_PLATE: plate,
        FIELD_VEHICLE_TYPE_ID: type_id,
        FIELD_VEHICLE_TARE: tare,
        FIELD_VEHICLE_PARTNER_ID: partner_id,
    }



def test_apply_role_updates_delete_permission(
    state: MasterDataState,
    session: Session,
) -> None:
    """Only Admin/Supervisor may delete master data."""
    logic = MasterDataLogic(state, session)
    assert state.can_delete is False

    logic.apply_role(permissions.ROLE_OPERATOR)
    assert state.can_delete is False

    logic.apply_role(permissions.ROLE_SUPERVISOR)
    assert state.can_delete is True


def test_load_all_fills_state_and_choices(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """The four lists and the dropdown choices come from one read."""
    vehicle_type = VehicleType(
        name="Tronton",
        min_tare_kg=Decimal("7000.00"),
        max_tare_kg=Decimal("12000.00"),
    )
    partner = Partner(
        code="CUST-001",
        name="PT Sumber Makmur",
        partner_type=PartnerType.CUSTOMER,
    )
    session.add_all([vehicle_type, partner])
    session.flush()
    session.add(
        Vehicle(
            plate_number="L1234AB",
            vehicle_type_id=vehicle_type.id,
            standard_tare_kg=Decimal("8500.00"),
            default_partner_id=partner.id,
        )
    )
    session.add(Material(code="MTL-001", name="Pasir", unit="kg"))
    session.commit()

    logic.load_all()

    assert state.active_row_count == 1
    assert state.vehicles[0].vehicle_type_name == "Tronton"
    assert state.vehicles[0].partner_name == "PT Sumber Makmur"
    assert state.vehicles[0].tare_display == "8.500,00 kg"
    assert [row.code for row in state.partners] == ["CUST-001"]
    assert [row.code for row in state.materials] == ["MTL-001"]
    assert state.vehicle_type_choices[1].label == "Tronton"
    assert state.partner_choices[1].label == "CUST-001 - PT Sumber Makmur"


def test_save_entity_creates_vehicle_type_with_audit(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
    admin: User,
) -> None:
    """A new fleet type is committed and recorded in ``audit_logs``."""
    assert logic.save_entity(ENTITY_VEHICLE_TYPES, vehicle_type_payload()) is True

    row = session.scalars(select(VehicleType)).one()
    assert row.name == "Tronton"
    assert row.min_tare_kg == Decimal("7000.00")
    assert state.success_message == "Data Jenis Armada berhasil ditambahkan."
    assert state.error_message == ""
    assert state.selected_id == row.id
    assert state.selected_label == "Tronton"

    audit = session.scalars(select(AuditLog)).one()
    assert audit.action == ACTION_CREATE_MASTER
    assert audit.target_table == "vehicle_types"
    assert audit.target_id == row.id
    assert audit.user_id == admin.id


def test_save_entity_normalizes_the_plate_number(
    logic: MasterDataLogic,
    session: Session,
) -> None:
    """``l 1234 ab`` is stored as ``L1234AB``."""
    assert logic.save_entity(ENTITY_VEHICLES, vehicle_payload()) is True

    row = session.scalars(select(Vehicle)).one()
    assert row.plate_number == "L1234AB"
    assert row.standard_tare_kg is None


def test_save_entity_rejects_duplicate_plate(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """One plate number may only exist once in ``vehicles``."""
    assert logic.save_entity(ENTITY_VEHICLES, vehicle_payload("L 1234 AB")) is True
    assert logic.save_entity(ENTITY_VEHICLES, vehicle_payload("l-1234-ab")) is False

    assert len(session.scalars(select(Vehicle)).all()) == 1
    assert "sudah terdaftar" in state.error_message
    assert state.form_error_message == state.error_message
    assert state.success_message == ""


def test_save_entity_rejects_invalid_payload(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """Validation errors stay in the form and never reach the database."""
    assert logic.save_entity(ENTITY_PARTNERS, partner_payload(code=" ")) is False
    assert "wajib diisi" in state.form_error_message
    assert session.scalars(select(Partner)).all() == []


def test_save_entity_updates_existing_row(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """``entity_id`` turns the form into an update plus an audit entry."""
    assert logic.save_entity(ENTITY_MATERIALS, material_payload()) is True
    row = session.scalars(select(Material)).one()

    assert (
        logic.save_entity(
            ENTITY_MATERIALS,
            material_payload(code="mtl-001", name="Pasir Beton", unit="TON"),
            entity_id=row.id,
        )
        is True
    )
    session.refresh(row)
    assert row.name == "Pasir Beton"
    assert row.unit == "ton"
    assert state.success_message == "Data Material berhasil diperbarui."

    actions = [
        audit.action
        for audit in session.scalars(select(AuditLog).order_by(AuditLog.id))
    ]
    assert actions == [ACTION_CREATE_MASTER, ACTION_UPDATE_MASTER]


def test_save_entity_rejects_missing_dropdown_reference(
    logic: MasterDataLogic,
    state: MasterDataState,
) -> None:
    """A stale dropdown id is refused with a friendly message."""
    assert (
        logic.save_entity(
            ENTITY_VEHICLES, vehicle_payload(type_id="999")
        )
        is False
    )
    assert "Jenis armada" in state.form_error_message



def test_delete_entity_requires_privileged_role(
    state: MasterDataState,
    session: Session,
    operator: User,
) -> None:
    """An operator cannot delete master data, even with a valid id."""
    logic = MasterDataLogic(
        state,
        session,
        role=permissions.ROLE_OPERATOR,
        user_id=operator.id,
    )
    session.add(Material(code="MTL-001", name="Pasir", unit="kg"))
    session.commit()
    material = session.scalars(select(Material)).one()

    with pytest.raises(PermissionDeniedError):
        logic.delete_entity(ENTITY_MATERIALS, material.id)

    assert state.error_message == ERROR_DELETE_FORBIDDEN
    assert session.scalars(select(Material)).all() != []


def test_delete_entity_removes_row_and_audits(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """An administrator deletes the row and the audit keeps the old values."""
    assert logic.save_entity(ENTITY_PARTNERS, partner_payload()) is True
    partner = session.scalars(select(Partner)).one()
    state.select_row(partner.id, "CUST-001 - PT Sumber Makmur")

    assert logic.delete_entity(ENTITY_PARTNERS, partner.id) is True
    assert session.scalars(select(Partner)).all() == []
    assert state.success_message == "Data Relasi berhasil dihapus."
    assert state.has_selection is False

    audits = session.scalars(
        select(AuditLog).order_by(AuditLog.id)
    ).all()
    assert [audit.action for audit in audits] == [
        ACTION_CREATE_MASTER,
        ACTION_DELETE_MASTER,
    ]
    assert "CUST-001 - PT Sumber Makmur" in (audits[-1].details or "")


def test_delete_entity_reports_missing_row(
    logic: MasterDataLogic,
    state: MasterDataState,
) -> None:
    """Deleting an already removed row keeps a friendly message."""
    assert logic.delete_entity(ENTITY_MATERIALS, 404) is False
    assert "sudah tidak ada" in state.error_message


def test_delete_unknown_entity_raises(
    logic: MasterDataLogic,
) -> None:
    """An unknown entity key is a programming error."""
    with pytest.raises(ValueError, match="tidak dikenal"):
        logic.delete_entity("unknown", 1)


def test_find_vehicle_returns_snapshot(
    logic: MasterDataLogic,
    session: Session,
) -> None:
    """The weighing screen reads the standard tare from this snapshot."""
    vehicle_type = VehicleType(
        name="Tronton",
        min_tare_kg=Decimal("7000.00"),
        max_tare_kg=Decimal("12000.00"),
    )
    partner = Partner(code="CUST-001", name="PT Sumber Makmur")
    session.add_all([vehicle_type, partner])
    session.flush()
    session.add(
        Vehicle(
            plate_number="L1234AB",
            vehicle_type_id=vehicle_type.id,
            standard_tare_kg=Decimal("8500.00"),
            default_partner_id=partner.id,
        )
    )
    session.commit()

    snapshot = logic.find_vehicle("l 1234 ab")
    assert snapshot is not None
    assert snapshot.plate_number == "L1234AB"
    assert snapshot.vehicle_type_name == "Tronton"
    assert snapshot.standard_tare_kg == Decimal("8500.00")
    assert snapshot.partner_name == "PT Sumber Makmur"

    assert logic.find_vehicle("B 9999 XY") is None
    assert logic.find_vehicle("") is None


def test_suggest_plate_numbers_prefers_master_data(
    logic: MasterDataLogic,
    state: MasterDataState,
    session: Session,
) -> None:
    """Master matches come first and short queries return nothing."""
    session.add_all(
        [
            Vehicle(plate_number="L1234AB"),
            Vehicle(plate_number="L1234AC"),
            Vehicle(plate_number="B9XY"),
        ]
    )
    session.commit()

    suggestions = logic.suggest_plate_numbers("l 12")
    assert [item.plate_number for item in suggestions] == ["L1234AB", "L1234AC"]
    assert {item.source for item in suggestions} == {SOURCE_MASTER}
    assert state.plate_suggestions == suggestions

    assert logic.suggest_plate_numbers("   ") == []
    assert state.plate_suggestions == []


def test_suggest_plate_numbers_marks_history_only_plates(
    logic: MasterDataLogic,
    state: MasterDataState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """History matches are labelled as ``HISTORY`` when no master row exists."""
    monkeypatch.setattr(
        MasterDataLogic,
        "_select_history_plates",
        staticmethod(lambda _session, _pattern: [("B9XY", 3)]),
    )

    suggestions = logic.suggest_plate_numbers("b9")
    assert [item.plate_number for item in suggestions] == ["B9XY"]
    assert suggestions[0].source == SOURCE_HISTORY
    assert suggestions[0].label == "B9XY - 3 tiket terakhir"
    assert state.suggestion_labels == ["B9XY - 3 tiket terakhir"]


def test_logic_requires_state() -> None:
    """Without a state the layer fails with an explicit Indonesian message."""
    logic = MasterDataLogic(None)
    with pytest.raises(ValueError, match="belum siap"):
        logic.load_all()
