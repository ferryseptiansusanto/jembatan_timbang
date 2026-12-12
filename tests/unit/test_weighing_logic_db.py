"""Database behaviour of ``WeighingLogic`` (Task T3.2.1).

An isolated in-memory SQLite database (``StaticPool`` plus ``PRAGMA
foreign_keys=ON``) keeps the ``OPEN`` -> ``CLOSED`` cycle, the duplicate plate
rule, the audit trail and the Surat Jalan photo path fast and independent from
the PostgreSQL test server (``06-testing-pytest.md``).
``Base.metadata.create_all()`` is only used inside the fixture, as the rule
allows.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core import security
from core.shell_state import SCALE_STATUS_CONNECTED, SCALE_STATUS_DISCONNECTED
from models.auth import User, UserRole
from models.base import Base
from models.master import (
    DEFAULT_BAUDRATE,
    DEFAULT_COM_PORT,
    Material,
    Partner,
    PartnerType,
    ScaleConfig,
    Vehicle,
)
from models.transaction import (
    MAX_RELATIVE_PATH_LENGTH,
    MAX_VOID_REASON_LENGTH,
    AuditLog,
    FlowType,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketPhoto,
    TicketStatus,
    WeighingTicket,
)
from modules.weighing.weighing_logic import (
    ACTION_CLOSE_TICKET,
    ACTION_CREATE_TICKET,
    ACTION_OVERRIDE_TICKET,
    ACTION_VOID_TICKET,
    ACTION_ZERO_NET_TICKET,
    ERROR_DUPLICATE_OPEN,
    ERROR_MATERIAL_MISSING,
    ERROR_PARTNER_MISSING,
    ERROR_PHOTO_EMPTY,
    ERROR_PHOTO_EXTENSION,
    ERROR_PHOTO_SOURCE_MISSING,
    ERROR_PHOTO_STORAGE,
    ERROR_PHOTO_TOO_LARGE,
    ERROR_PHOTO_TOO_LONG,
    ERROR_PIN_FORMAT,
    ERROR_PIN_INVALID,
    ERROR_PIN_REQUIRED,
    ERROR_ROW_NOT_FOUND,
    ERROR_SCALE_DISCONNECTED,
    ERROR_SNAPSHOT_PATH_REQUIRED,
    ERROR_SNAPSHOT_PATH_TOO_LONG,
    ERROR_SNAPSHOT_ROLE,
    ERROR_SNAPSHOT_STAGE,
    ERROR_SNAPSHOT_TICKET_REQUIRED,
    ERROR_STATE_NOT_READY,
    ERROR_STORAGE_NOT_CONFIGURED,
    ERROR_THRESHOLD_NOT_CONFIGURED,
    ERROR_TICKET_IMMUTABLE,
    ERROR_TICKET_NOT_OPEN,
    ERROR_TICKET_REQUIRED,
    ERROR_TICKET_VOID,
    ERROR_TICKET_WITHOUT_WEIGHT,
    ERROR_VOID_REASON_REQUIRED,
    ERROR_VOID_REASON_TOO_LONG,
    ERROR_WEIGHT_EMPTY,
    ERROR_WEIGHT_UNSTABLE,
    ERROR_WEIGHT_ZERO,
    MAX_PHOTO_BYTES,
    PLUGIN_CONFIG_COLUMNS,
    SUCCESS_PHOTO_STORED,
    WeighingLogic,
)
from modules.weighing.weighing_state import (
    FIELD_DO_NUMBER,
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    FIELD_SUPPLIER_WEIGHT,
    FLOW_IN,
    STAGE_OUT,
    VoidRequest,
    WeighingState,
)

CLOCK_MOMENT = datetime(2026, 12, 8, 9, 15, tzinfo=UTC)
TICKET_PATTERN = re.compile(r"^WB-20261208-\d{4}$")
GROSS_KG = Decimal("18500.00")
TARE_KG = Decimal("8000.00")


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lower the PBKDF2 work factor so account fixtures stay fast."""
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
def operator(session: Session) -> User:
    """Active operator recorded as ``operator_in_id`` / ``operator_out_id``."""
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
def partner(session: Session) -> Partner:
    """Customer used as the ``Relasi`` of the ticket."""
    row = Partner(
        code="CUST-001",
        name="PT Sumber Makmur",
        partner_type=PartnerType.CUSTOMER,
    )
    session.add(row)
    session.commit()
    return row


@pytest.fixture
def material(session: Session) -> Material:
    """Material used as the goods of the ticket."""
    row = Material(code="MTL-001", name="Pasir Beton", unit="kg")
    session.add(row)
    session.commit()
    return row


@pytest.fixture
def scale_config(session: Session) -> ScaleConfig:
    """Single row holding ``zero_band_kg`` and the photo folder."""
    row = ScaleConfig(
        com_port=DEFAULT_COM_PORT,
        baudrate=DEFAULT_BAUDRATE,
        zero_band_kg=Decimal("7.50"),
        base_image_url="//server/foto",
    )
    session.add(row)
    session.commit()
    return row


@pytest.fixture
def state() -> WeighingState:
    """Empty weighing state."""
    return WeighingState()


@pytest.fixture
def clock() -> Callable[[], datetime]:
    """Deterministic transaction clock (``WB-20261208-XXXX``)."""
    return lambda: CLOCK_MOMENT


@pytest.fixture
def logic(
    state: WeighingState,
    session: Session,
    operator: User,
    clock: Callable[[], datetime],
) -> WeighingLogic:
    """Logic layer acting as the operator on the isolated session."""
    return WeighingLogic(
        state,
        session,
        user_id=operator.id,
        role=UserRole.OPERATOR.value,
        clock=clock,
    )


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def prepare_stage_1_state(
    state: WeighingState,
    partner: Partner,
    material: Material,
    plate_number: str = "B1234XY",
) -> None:
    """Fill the Timbang 1 draft with a stable, connected reading."""
    state.sync_session(1, "Operator Pos Timbang", "Operator")
    state.apply_scale(
        GROSS_KG,
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )
    state.set_field(FIELD_PLATE_NUMBER, plate_number)
    state.set_field(FIELD_PARTNER_ID, str(partner.id))
    state.set_field(FIELD_MATERIAL_ID, str(material.id))
    state.set_field(FIELD_DO_NUMBER, "DO-77")
    state.set_field(FIELD_SUPPLIER_WEIGHT, "12340,50")


def only_ticket(session: Session) -> WeighingTicket:
    """Return the single ``WeighingTicket`` row of the isolated database."""
    tickets = session.scalars(select(WeighingTicket)).all()
    assert len(tickets) == 1
    return tickets[0]


def photo_rows(session: Session) -> list[TicketPhoto]:
    """Return every ``weighing_ticket_photos`` row in insertion order."""
    return list(session.scalars(select(TicketPhoto).order_by(TicketPhoto.id)))


def photo_path(
    session: Session,
    role: PhotoRole,
    stage: PhotoStage,
    source: PhotoSource,
) -> str | None:
    """Return the stored path of one ``(role, stage, source)`` photo slot."""
    for row in photo_rows(session):
        if (row.role, row.stage, row.source) == (role, stage, source):
            return row.path
    return None



def audit_actions(session: Session) -> list[str]:
    """Return the ``AuditLog`` actions in insertion order."""
    return list(session.scalars(select(AuditLog.action).order_by(AuditLog.id)))


# -----------------------------------------------------------------------------
# Reads
# -----------------------------------------------------------------------------
def test_load_reference_data_publishes_choices_and_zero_band(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
) -> None:
    logic.load_reference_data()

    assert [option.value for option in state.partner_options] == [partner.id]
    assert state.partner_options[0].label == "CUST-001 - PT Sumber Makmur"
    assert [option.value for option in state.material_options] == [material.id]
    assert state.zero_band_kg == Decimal("7.50")


def test_refresh_open_tickets_starts_empty(
    logic: WeighingLogic,
    state: WeighingState,
) -> None:
    logic.refresh_open_tickets()

    assert state.open_ticket_count == 0
    assert state.selected_ticket is None


def test_logic_requires_a_state(clock: Callable[[], datetime]) -> None:
    logic = WeighingLogic(None, None, clock=clock)

    with pytest.raises(ValueError, match=ERROR_STATE_NOT_READY):
        logic.refresh_open_tickets()


# -----------------------------------------------------------------------------
# Timbang 1 -> OPEN
# -----------------------------------------------------------------------------
def test_register_stage_1_creates_open_ticket_with_audit(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)

    ticket_no = logic.register_stage_1()

    assert ticket_no is not None
    assert TICKET_PATTERN.match(ticket_no)
    ticket = only_ticket(session)
    assert ticket.ticket_no == ticket_no
    assert ticket.plate_number == "B1234XY"
    assert ticket.driver_name is None
    assert ticket.partner_id == partner.id
    assert ticket.material_id == material.id
    assert ticket.do_number == "DO-77"
    assert ticket.supplier_weight == Decimal("12340.50")
    assert ticket.weight_1 == GROSS_KG
    assert ticket.status == TicketStatus.OPEN
    assert ticket.operator_in_id is not None
    assert audit_actions(session) == [ACTION_CREATE_TICKET]
    assert state.last_ticket_no == ticket_no
    assert state.plate_number == ""
    assert "dibuat (OPEN)" in state.success_message
    assert state.open_ticket_count == 1


def test_register_stage_1_increments_the_daily_sequence(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    first = logic.register_stage_1()

    prepare_stage_1_state(state, partner, material, plate_number="B9999ZZ")
    second = logic.register_stage_1()

    assert first is not None and first.endswith("-0001")
    assert second is not None and second.endswith("-0002")
    assert state.open_ticket_count == 2


def test_register_stage_1_rejects_a_duplicate_open_plate(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    logic.register_stage_1()

    prepare_stage_1_state(state, partner, material)
    result = logic.register_stage_1()

    assert result is None
    assert "masih memiliki tiket OPEN" in state.error_message
    assert len(session.scalars(select(WeighingTicket)).all()) == 1


def test_register_stage_1_rejects_a_disconnected_scale(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.apply_scale(None, stable=False, status=SCALE_STATUS_DISCONNECTED)

    result = logic.register_stage_1()

    assert result is None
    assert state.error_message == ERROR_SCALE_DISCONNECTED
    assert session.scalars(select(WeighingTicket)).all() == []


def test_register_stage_1_rejects_an_unstable_reading(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.apply_scale(GROSS_KG, stable=False, status=SCALE_STATUS_CONNECTED)

    assert logic.register_stage_1() is None
    assert state.error_message == ERROR_WEIGHT_UNSTABLE


def test_register_stage_1_rejects_a_zero_reading(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.apply_scale(
        Decimal("0.00"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )

    assert logic.register_stage_1() is None
    assert state.error_message == ERROR_WEIGHT_ZERO


def test_register_stage_1_rejects_a_pending_zero_return(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.pending_zero_return = True

    assert logic.register_stage_1() is None
    assert "Platform belum kembali nol" in state.error_message


def test_register_stage_1_rejects_a_missing_partner(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.partner_id = 9999

    assert logic.register_stage_1() is None
    assert state.error_message == ERROR_PARTNER_MISSING


def test_register_stage_1_rejects_a_missing_material(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.material_id = 9999

    assert logic.register_stage_1() is None
    assert state.error_message == ERROR_MATERIAL_MISSING


def test_register_stage_1_stores_the_relative_photo_path(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.set_photo("2026/12/SJ-20261208-091500-B1234XY.jpg", "SJ.jpg")

    logic.register_stage_1()

    assert photo_path(
        session,
        PhotoRole.DO,
        PhotoStage.IN,
        PhotoSource.UPLOAD,
    ) == ("2026/12/SJ-20261208-091500-B1234XY.jpg")
    assert len(photo_rows(session)) == 1


def test_register_stage_1_rejects_an_overlong_photo_path(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.set_photo("a" * 256, "SJ.jpg")

    result = logic.register_stage_1()

    assert result is None
    assert "terlalu panjang" in state.error_message
    assert state.error_message.startswith(ERROR_PHOTO_TOO_LONG.split("{")[0])
    assert session.scalars(select(WeighingTicket)).all() == []


# -----------------------------------------------------------------------------
# Timbang 2 -> CLOSED
# -----------------------------------------------------------------------------
def open_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
    *,
    plate_number: str = "B1234XY",
) -> str:
    """Register Timbang 1, select the new ticket and arm Timbang 2."""
    prepare_stage_1_state(state, partner, material, plate_number=plate_number)
    ticket_no = logic.register_stage_1()
    assert ticket_no is not None
    row = state.open_tickets[0]
    state.select_ticket(row.ticket_id)
    state.apply_scale(TARE_KG, stable=True, status=SCALE_STATUS_CONNECTED)
    return ticket_no


def test_close_stage_2_derives_the_weights_and_closes_the_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    preview = logic.close_stage_2()

    assert preview is not None
    assert preview.gross_kg == GROSS_KG
    assert preview.tare_kg == TARE_KG
    assert preview.net_kg == Decimal("10500.00")
    assert preview.flow_type == FLOW_IN
    assert preview.weight_variance_kg == Decimal("-1840.50")
    ticket = only_ticket(session)
    assert ticket.ticket_no == ticket_no
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.weight_2 == TARE_KG
    assert ticket.gross_weight == GROSS_KG
    assert ticket.tare_weight == TARE_KG
    assert ticket.net_weight == Decimal("10500.00")
    assert ticket.flow_type == FlowType.IN
    assert ticket.operator_out_id is not None
    assert audit_actions(session) == [ACTION_CREATE_TICKET, ACTION_CLOSE_TICKET]
    assert state.pending_zero_return is True
    assert state.is_stage_in is True
    assert state.open_ticket_count == 0
    assert "ditutup (CLOSED)" in state.success_message


def test_close_stage_2_requires_a_selected_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    logic.register_stage_1()
    state.apply_scale(TARE_KG, stable=True, status=SCALE_STATUS_CONNECTED)

    assert logic.close_stage_2() is None
    assert state.error_message == ERROR_TICKET_REQUIRED


def test_close_stage_2_reports_a_vanished_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.close_stage_2(9999) is None
    assert state.error_message == ERROR_ROW_NOT_FOUND


def test_close_stage_2_rejects_an_already_closed_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)
    ticket_id = state.selected_ticket_id
    logic.close_stage_2()

    assert logic.close_stage_2(ticket_id) is None
    assert state.error_message == ERROR_TICKET_IMMUTABLE
    assert ticket_no.startswith("WB-20261208-")


def test_close_stage_2_warns_when_the_tare_deviates(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    session.add(Vehicle(plate_number="B1234XY", standard_tare_kg=TARE_KG))
    session.commit()
    open_ticket(logic, state, partner, material)
    state.apply_scale(
        Decimal("9500.00"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )

    logic.close_stage_2()

    assert "menyimpang" in state.tare_warning
    assert "B1234XY" in state.tare_warning




def test_register_stage_1_needs_a_weight_reading(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.apply_scale(None, stable=False, status=SCALE_STATUS_CONNECTED)

    assert logic.register_stage_1() is None
    assert state.error_message == ERROR_WEIGHT_EMPTY


# -----------------------------------------------------------------------------
# Live preview (Timbang 2)
# -----------------------------------------------------------------------------
def test_update_live_preview_requires_a_selected_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    logic.register_stage_1()
    state.apply_scale(TARE_KG, stable=True, status=SCALE_STATUS_CONNECTED)

    assert logic.update_live_preview() is None
    assert state.preview is None


def test_update_live_preview_uses_the_indicator_reading(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)

    preview = logic.update_live_preview()

    assert preview is not None
    assert preview.gross_kg == GROSS_KG
    assert preview.tare_kg == TARE_KG
    assert preview.net_kg == Decimal("10500.00")
    assert preview.flow_type == FLOW_IN
    assert preview.weight_variance_kg == Decimal("-1840.50")
    assert state.preview is preview


def test_update_live_preview_prefers_an_explicit_weight(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)

    preview = logic.update_live_preview(Decimal("9000.00"))

    assert preview is not None
    assert preview.tare_kg == Decimal("9000.00")
    assert preview.net_kg == Decimal("9500.00")


def test_update_live_preview_clears_the_card_without_a_reading(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)
    state.apply_scale(None, stable=False, status=SCALE_STATUS_DISCONNECTED)

    assert logic.update_live_preview() is None
    assert state.preview is None


# -----------------------------------------------------------------------------
# Surat Jalan photo storage
# -----------------------------------------------------------------------------
def write_photo(directory: Path, name: str = "surat-jalan.jpg") -> Path:
    """Create a small stand-in JPEG inside ``directory``."""
    path = directory / name
    path.write_bytes(b"\xff\xd8\xff\xe0jembatan-timbang")
    return path


def test_store_photo_copies_into_the_configured_base_image_url(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    tmp_path: Path,
) -> None:
    session.add(
        ScaleConfig(
            com_port=DEFAULT_COM_PORT,
            baudrate=DEFAULT_BAUDRATE,
            base_image_url=str(tmp_path / "foto"),
        )
    )
    session.commit()
    state.set_field(FIELD_PLATE_NUMBER, "B1234XY")

    relative_path = logic.store_photo(write_photo(tmp_path))

    assert relative_path == "2026/12/SJ-20261208-091500-B1234XY.jpg"
    assert state.photo_path == relative_path
    assert state.photo_name == "SJ-20261208-091500-B1234XY.jpg"
    assert (tmp_path / "foto" / relative_path).is_file()
    assert state.success_message == SUCCESS_PHOTO_STORED.format(
        name=state.photo_name,
        path=relative_path,
    )


def test_store_photo_never_overwrites_an_existing_file(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = write_photo(inbox)
    storage = tmp_path / "foto"
    state.set_field(FIELD_PLATE_NUMBER, "B1234XY")

    first = logic.store_photo(source, storage_root=storage)
    second = logic.store_photo(source, storage_root=storage)
    third = logic.store_photo(source, storage_root=storage)

    assert first == "2026/12/SJ-20261208-091500-B1234XY.jpg"
    assert second == "2026/12/SJ-20261208-091500-B1234XY-2.jpg"
    assert third == "2026/12/SJ-20261208-091500-B1234XY-3.jpg"
    assert (storage / first).is_file()
    assert (storage / second).is_file()
    assert (storage / third).is_file()


def test_store_photo_rejects_a_missing_source(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    assert logic.store_photo(None, storage_root=tmp_path) is None
    assert state.error_message.startswith(ERROR_PHOTO_SOURCE_MISSING.split("{")[0])

    assert logic.store_photo(tmp_path / "hilang.jpg", storage_root=tmp_path) is None
    assert "hilang.jpg" in state.error_message


def test_store_photo_rejects_an_unsupported_extension(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    source = write_photo(tmp_path, "surat-jalan.pdf")

    assert logic.store_photo(source, storage_root=tmp_path) is None
    assert state.error_message.startswith(ERROR_PHOTO_EXTENSION.split("{")[0])
    assert "surat-jalan.pdf" in state.error_message


def test_store_photo_rejects_an_empty_file(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    source = tmp_path / "kosong.jpg"
    source.write_bytes(b"")

    assert logic.store_photo(source, storage_root=tmp_path) is None
    assert state.error_message == ERROR_PHOTO_EMPTY.format(name="kosong.jpg")


def test_store_photo_rejects_an_oversized_file(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    source = tmp_path / "besar.jpg"
    with source.open("wb") as handle:
        handle.truncate(MAX_PHOTO_BYTES + 1)

    assert logic.store_photo(source, storage_root=tmp_path) is None
    assert state.error_message.startswith(ERROR_PHOTO_TOO_LARGE.split("{")[0])
    assert "besar.jpg" in state.error_message



def test_store_photo_needs_a_base_image_url_in_the_settings(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    source = write_photo(tmp_path)

    assert logic.store_photo(source) is None
    assert state.error_message == ERROR_STORAGE_NOT_CONFIGURED


def test_store_photo_rejects_a_blank_storage_root(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    source = write_photo(tmp_path)

    assert logic.store_photo(source, storage_root="   ") is None
    assert state.error_message == ERROR_STORAGE_NOT_CONFIGURED


def test_store_photo_reports_an_unusable_folder(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = write_photo(inbox)
    blocked = tmp_path / "foto"
    blocked.write_text("bukan folder", encoding="utf-8")

    assert logic.store_photo(source, storage_root=blocked) is None
    assert state.error_message == ERROR_PHOTO_STORAGE


def test_store_photo_reports_a_failed_copy(
    logic: WeighingLogic,
    state: WeighingState,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = write_photo(tmp_path)

    def _explode(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disk penuh")

    monkeypatch.setattr("shutil.copy2", _explode)

    assert logic.store_photo(source, storage_root=tmp_path) is None
    assert state.error_message == ERROR_PHOTO_STORAGE


# -----------------------------------------------------------------------------
# Session identity, audit guard and transaction clock
# -----------------------------------------------------------------------------
def test_apply_session_updates_the_signed_in_identity(logic: WeighingLogic) -> None:
    logic.apply_session(4242)

    assert logic.user_id == 4242
    assert logic.role == UserRole.OPERATOR.value

    logic.apply_session(7, UserRole.SUPERVISOR.value)

    assert logic.user_id == 7
    assert logic.role == UserRole.SUPERVISOR.value


def test_register_stage_1_skips_the_audit_without_a_user(
    session: Session,
    state: WeighingState,
    partner: Partner,
    material: Material,
    clock: Callable[[], datetime],
) -> None:
    logic = WeighingLogic(state, session, user_id=None, clock=clock)
    prepare_stage_1_state(state, partner, material)

    assert logic.register_stage_1() is not None
    assert audit_actions(session) == []
    assert only_ticket(session).operator_in_id is None


def test_now_marks_a_naive_clock_as_utc(
    session: Session,
    state: WeighingState,
) -> None:
    logic = WeighingLogic(
        state,
        session,
        clock=lambda: CLOCK_MOMENT.replace(tzinfo=None),
    )

    moment = logic.now()

    assert moment.tzinfo is UTC
    assert moment.replace(tzinfo=None) == CLOCK_MOMENT.replace(tzinfo=None)

    default_logic = WeighingLogic(state, session)

    assert default_logic.now().tzinfo is UTC


def test_close_stage_2_reports_a_ticket_without_timbang_1(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket = WeighingTicket(
        ticket_no="WB-20261208-0009",
        plate_number="D5678AB",
        partner_id=partner.id,
        material_id=material.id,
        status=TicketStatus.OPEN,
        flow_type=FlowType.IN,
    )
    session.add(ticket)
    session.commit()
    state.apply_scale(TARE_KG, stable=True, status=SCALE_STATUS_CONNECTED)

    assert logic.close_stage_2(ticket.id) is None
    assert state.error_message == ERROR_TICKET_WITHOUT_WEIGHT


# -----------------------------------------------------------------------------
# Task T3.3.1 - two layer tolerance, Zero-Net/Override, and VOID
# -----------------------------------------------------------------------------
SUPERVISOR_PIN = "246802"
BLOCKED_WEIGHT_2_KG = Decimal("18400.00")


@pytest.fixture
def supervisor(session: Session) -> User:
    """Active supervisor owning the PIN that authorises override and VOID."""
    account = User(
        username="supervisor",
        full_name="Supervisor Pos Timbang",
        role=UserRole.SUPERVISOR,
        is_active=True,
    )
    account.set_password("Rahasia#2026")
    account.set_pin(SUPERVISOR_PIN)
    session.add(account)
    session.commit()
    return account


def arm_blocked_close(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> str:
    """Open a ticket whose Timbang 2 Netto stays under the tolerance."""
    ticket_no = open_ticket(logic, state, partner, material)
    state.apply_scale(
        BLOCKED_WEIGHT_2_KG,
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )
    return ticket_no


def test_load_reference_data_publishes_the_two_layer_tolerance(
    logic: WeighingLogic,
    state: WeighingState,
    scale_config: ScaleConfig,
) -> None:
    logic.load_reference_data()

    assert state.threshold is not None
    assert state.threshold.min_net_weight_kg == Decimal("50.00")
    assert state.threshold.margin_error_kg == Decimal("200.00")
    assert state.threshold.threshold_kg == Decimal("250.00")
    assert "250,00 kg" in state.threshold_hint


def test_close_stage_2_blocks_a_netto_under_the_tolerance(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
) -> None:
    ticket_no = arm_blocked_close(logic, state, partner, material)

    assert logic.close_stage_2() is None

    assert state.needs_close_decision is True
    assert state.close_request is not None
    assert state.close_request.ticket_no == ticket_no
    assert state.close_request.threshold.threshold_kg == Decimal("250.00")
    assert state.dialog_error == state.error_message
    assert "250,00 kg" in state.error_message
    assert "Zero-Net" in state.error_message
    assert only_ticket(session).status == TicketStatus.OPEN


def test_zero_net_closes_the_ticket_without_tonnage(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
) -> None:
    ticket_no = arm_blocked_close(logic, state, partner, material)
    assert logic.close_stage_2() is None

    preview = logic.close_stage_2(zero_net=True)

    assert preview is not None
    assert preview.net_kg == Decimal("0.00")
    assert preview.flow_type == "ZERO_NET"
    ticket = only_ticket(session)
    assert ticket.ticket_no == ticket_no
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.is_zero_net is True
    assert ticket.net_weight == Decimal("0.00")
    assert ticket.gross_weight == Decimal("0.00")
    assert ticket.flow_type == FlowType.ZERO_NET
    assert ACTION_ZERO_NET_TICKET in audit_actions(session)
    assert ACTION_OVERRIDE_TICKET not in audit_actions(session)
    assert state.needs_close_decision is False
    assert "Batal Muat" in state.success_message


def test_supervisor_pin_override_keeps_the_real_netto(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
    scale_config: ScaleConfig,
) -> None:
    arm_blocked_close(logic, state, partner, material)
    assert logic.close_stage_2() is None

    preview = logic.close_stage_2(supervisor_pin=SUPERVISOR_PIN)

    assert preview is not None
    assert preview.net_kg == Decimal("100.00")
    ticket = only_ticket(session)
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.is_zero_net is False
    assert ticket.net_weight == Decimal("100.00")
    assert ticket.override_by == supervisor.id
    assert ACTION_CLOSE_TICKET in audit_actions(session)
    assert ACTION_OVERRIDE_TICKET in audit_actions(session)
    assert state.needs_close_decision is False
    assert "override" in state.success_message
    assert supervisor.full_name in state.success_message


def test_an_invalid_pin_keeps_the_tolerance_dialog_open(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
) -> None:
    arm_blocked_close(logic, state, partner, material)
    assert logic.close_stage_2() is None

    assert logic.close_stage_2(supervisor_pin="999999") is None

    assert state.needs_close_decision is True
    assert state.dialog_error == ERROR_PIN_INVALID
    assert only_ticket(session).status == TicketStatus.OPEN


def test_an_operator_pin_cannot_authorise_the_override(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    operator: User,
    scale_config: ScaleConfig,
) -> None:
    arm_blocked_close(logic, state, partner, material)

    assert logic.close_stage_2(supervisor_pin="123456") is None

    assert state.error_message == ERROR_PIN_INVALID
    assert only_ticket(session).status == TicketStatus.OPEN


def test_zero_net_is_rejected_when_the_netto_is_valid(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.close_stage_2(zero_net=True) is None

    assert state.error_message.startswith("Netto 10.500,00 kg")
    assert "transaksi normal" in state.error_message
    assert only_ticket(session).status == TicketStatus.OPEN



# -----------------------------------------------------------------------------
# Task T3.3.1 - VOID (reason + Supervisor PIN + audit)
# -----------------------------------------------------------------------------
def test_void_ticket_cancels_it_with_reason_and_supervisor_pin(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    result = logic.void_ticket(
        reason="  salah   input  plat  nomor ",
        supervisor_pin=SUPERVISOR_PIN,
    )

    assert result == ticket_no
    ticket = only_ticket(session)
    assert ticket.status == TicketStatus.VOID
    assert ticket.void_reason == "salah input plat nomor"
    assert ticket.override_by == supervisor.id
    assert audit_actions(session) == [ACTION_CREATE_TICKET, ACTION_VOID_TICKET]
    assert state.needs_void_decision is False
    assert state.selected_ticket_id is None
    assert "VOID" in state.success_message
    assert "salah input plat nomor" in state.success_message


def test_void_ticket_reads_the_reason_and_pin_from_the_state(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)
    row = state.open_tickets[0]
    state.begin_void(
        VoidRequest(
            ticket_id=row.ticket_id,
            ticket_no=row.ticket_no,
            plate_number=row.plate_number,
        )
    )
    state.set_void_reason("timbangan tidak stabil")
    state.set_pin_input(SUPERVISOR_PIN)

    assert logic.void_ticket() is not None

    assert only_ticket(session).void_reason == "timbangan tidak stabil"
    assert state.void_request is None


def test_void_ticket_rejects_an_empty_reason(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.void_ticket(reason="   ", supervisor_pin=SUPERVISOR_PIN) is None

    assert state.error_message == ERROR_VOID_REASON_REQUIRED
    assert state.dialog_error == ERROR_VOID_REASON_REQUIRED
    assert only_ticket(session).status == TicketStatus.OPEN


def test_void_ticket_rejects_an_operator_pin(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    operator: User,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.void_ticket(reason="salah input", supervisor_pin="123456") is None

    assert state.error_message == ERROR_PIN_INVALID
    assert only_ticket(session).status == TicketStatus.OPEN


def test_void_ticket_rejects_an_already_cancelled_ticket(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    ticket = WeighingTicket(
        ticket_no="WB-20261208-0005",
        plate_number="D5678AB",
        partner_id=partner.id,
        material_id=material.id,
        status=TicketStatus.VOID,
        flow_type=FlowType.IN,
        void_reason="duplikat",
    )
    session.add(ticket)
    session.commit()

    assert logic.void_ticket(ticket.id, reason="salah input") is None

    assert state.error_message == ERROR_TICKET_VOID
    assert audit_actions(session) == []


def test_void_ticket_requires_a_selected_ticket(
    logic: WeighingLogic,
    state: WeighingState,
) -> None:
    assert logic.void_ticket(reason="salah input") is None

    assert state.error_message == ERROR_TICKET_REQUIRED


def test_a_void_ticket_can_no_longer_be_closed(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)
    row = state.open_tickets[0]
    assert logic.void_ticket(
        row.ticket_id,
        reason="salah input plat nomor",
        supervisor_pin=SUPERVISOR_PIN,
    )

    state.apply_scale(TARE_KG, stable=True, status=SCALE_STATUS_CONNECTED)

    assert logic.close_stage_2(row.ticket_id) is None
    assert state.error_message == ERROR_TICKET_VOID
    assert only_ticket(session).status == TicketStatus.VOID


def test_close_without_a_scale_configuration_explains_the_missing_tolerance(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)
    state.apply_scale(GROSS_KG, stable=True, status=SCALE_STATUS_CONNECTED)

    assert logic.close_stage_2() is None

    assert state.needs_close_decision is True
    assert state.error_message == ERROR_THRESHOLD_NOT_CONFIGURED.format(
        netto="0,00 kg"
    )


def test_closing_an_already_closed_ticket_is_rejected(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    open_ticket(logic, state, partner, material)
    only_ticket(session).status = TicketStatus.CLOSED
    session.commit()

    assert logic.close_stage_2() is None

    assert state.error_message == ERROR_TICKET_IMMUTABLE


def test_a_void_ticket_rejects_a_reason_that_is_too_long(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)

    assert (
        logic.void_ticket(
            reason="x" * (MAX_VOID_REASON_LENGTH + 1),
            supervisor_pin=SUPERVISOR_PIN,
        )
        is None
    )

    assert state.error_message == ERROR_VOID_REASON_TOO_LONG.format(
        length=MAX_VOID_REASON_LENGTH
    )
    assert state.dialog_error == state.error_message
    assert only_ticket(session).status == TicketStatus.OPEN


def test_a_void_ticket_requires_a_pin(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.void_ticket(reason="salah input", supervisor_pin="   ") is None

    assert state.error_message == ERROR_PIN_REQUIRED
    assert only_ticket(session).status == TicketStatus.OPEN


def test_a_void_ticket_rejects_a_pin_with_the_wrong_format(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
    supervisor: User,
) -> None:
    open_ticket(logic, state, partner, material)

    assert logic.void_ticket(reason="salah input", supervisor_pin="24ab") is None

    assert state.error_message == ERROR_PIN_FORMAT.format(
        length=security.PIN_LENGTH
    )
    assert only_ticket(session).status == TicketStatus.OPEN


def test_a_void_ticket_with_an_unknown_id_fails_without_audit(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    supervisor: User,
) -> None:
    assert logic.void_ticket(999, reason="salah input") is None

    assert state.error_message == ERROR_ROW_NOT_FOUND
    assert state.dialog_error == ERROR_ROW_NOT_FOUND
    assert audit_actions(session) == []


# -----------------------------------------------------------------------------
# Optional hardware plugins: config + CCTV snapshot (Task T4.1.1, ``20-3``)
# -----------------------------------------------------------------------------
def test_read_plugin_config_reports_every_device_disabled(
    logic: WeighingLogic,
    scale_config: ScaleConfig,
) -> None:
    config = logic.read_plugin_config()

    assert set(config) == set(PLUGIN_CONFIG_COLUMNS)
    assert config["cctv_enabled"] is False
    assert config["gate_enabled"] is False
    assert config["rfid_anpr_enabled"] is False
    assert config["gate_endpoint_url"] == ""
    assert config["rfid_anpr_endpoint"] == ""
    assert config["base_image_url"] == "//server/foto"


def test_read_plugin_config_without_a_configuration_row(
    logic: WeighingLogic,
) -> None:
    config = logic.read_plugin_config()

    assert set(config) == set(PLUGIN_CONFIG_COLUMNS)
    assert all(value in ("", False) for value in config.values())


def test_read_plugin_config_surfaces_the_enabled_devices(
    logic: WeighingLogic,
    session: Session,
    scale_config: ScaleConfig,
) -> None:
    scale_config.cctv_enabled = True
    scale_config.gate_enabled = True
    scale_config.gate_endpoint_url = "http://10.0.0.9/gate"
    scale_config.rfid_anpr_enabled = True
    scale_config.rfid_anpr_endpoint = "http://10.0.0.9/anpr"
    session.commit()

    config = logic.read_plugin_config()

    assert config["cctv_enabled"] is True
    assert config["gate_enabled"] is True
    assert config["gate_endpoint_url"] == "http://10.0.0.9/gate"
    assert config["rfid_anpr_enabled"] is True
    assert config["rfid_anpr_endpoint"] == "http://10.0.0.9/anpr"

def test_attach_snapshots_stores_one_row_per_camera_role(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    stored = logic.attach_snapshots(
        ticket_no,
        {
            PhotoRole.PLATE: "  2026/12/in_plate.jpg ",
            PhotoRole.LOAD: "2026/12/in_load.jpg",
            PhotoRole.DO: "2026/12/in_do.jpg",
        },
    )

    assert stored == {
        PhotoRole.PLATE: "2026/12/in_plate.jpg",
        PhotoRole.LOAD: "2026/12/in_load.jpg",
        PhotoRole.DO: "2026/12/in_do.jpg",
    }
    assert len(photo_rows(session)) == 3
    assert photo_path(
        session,
        PhotoRole.PLATE,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/in_plate.jpg"
    assert photo_path(
        session,
        PhotoRole.LOAD,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/in_load.jpg"
    assert photo_path(
        session,
        PhotoRole.DO,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/in_do.jpg"


def test_attach_snapshots_stores_the_out_stage_beside_the_in_stage(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)
    logic.attach_snapshots(ticket_no, {PhotoRole.PLATE: "2026/12/in.jpg"})

    stored = logic.attach_snapshots(
        ticket_no,
        {
            PhotoRole.PLATE: "2026/12/out.jpg",
            PhotoRole.LOAD: "2026/12/out_load.jpg",
        },
        stage=STAGE_OUT,
    )

    assert stored == {
        PhotoRole.PLATE: "2026/12/out.jpg",
        PhotoRole.LOAD: "2026/12/out_load.jpg",
    }
    assert photo_path(
        session,
        PhotoRole.PLATE,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/in.jpg"
    assert photo_path(
        session,
        PhotoRole.PLATE,
        PhotoStage.OUT,
        PhotoSource.CAMERA,
    ) == "2026/12/out.jpg"
    assert len(photo_rows(session)) == 3
def test_attach_snapshots_overwrites_the_slot_of_a_retaken_photo(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)
    logic.attach_snapshots(ticket_no, {PhotoRole.PLATE: "2026/12/first.jpg"})

    logic.attach_snapshots(ticket_no, {PhotoRole.PLATE: "2026/12/second.jpg"})

    assert len(photo_rows(session)) == 1
    assert photo_path(
        session,
        PhotoRole.PLATE,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/second.jpg"


def test_attach_snapshots_keeps_the_uploaded_do_photo(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    prepare_stage_1_state(state, partner, material)
    state.set_photo("2026/12/sj.jpg", "SJ.jpg")
    ticket_no = logic.register_stage_1()

    logic.attach_snapshots(
        ticket_no or "",
        {PhotoRole.DO: "2026/12/do_cam.jpg"},
    )

    assert photo_path(
        session,
        PhotoRole.DO,
        PhotoStage.IN,
        PhotoSource.UPLOAD,
    ) == "2026/12/sj.jpg"
    assert photo_path(
        session,
        PhotoRole.DO,
        PhotoStage.IN,
        PhotoSource.CAMERA,
    ) == "2026/12/do_cam.jpg"


def test_attach_snapshots_rejects_an_unknown_ticket(
    logic: WeighingLogic,
    state: WeighingState,
) -> None:
    stored = logic.attach_snapshots(
        "WB-20261208-9999",
        {PhotoRole.PLATE: "2026/12/a.jpg"},
    )

    assert stored == {}
    assert state.error_message == ERROR_ROW_NOT_FOUND


def test_attach_snapshots_rejects_a_blank_ticket_number(
    logic: WeighingLogic,
) -> None:
    with pytest.raises(ValueError, match=ERROR_SNAPSHOT_TICKET_REQUIRED):
        logic.attach_snapshots("   ", {PhotoRole.PLATE: "2026/12/a.jpg"})


def test_attach_snapshots_rejects_an_unknown_stage(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    with pytest.raises(
        ValueError,
        match=re.escape(ERROR_SNAPSHOT_STAGE.format(stage="UP")),
    ):
        logic.attach_snapshots(
            ticket_no,
            {PhotoRole.PLATE: "2026/12/a.jpg"},
            stage="UP",
        )


def test_attach_snapshots_rejects_an_unknown_role(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    with pytest.raises(
        ValueError,
        match=re.escape(ERROR_SNAPSHOT_ROLE.format(role="TOP")),
    ):
        logic.attach_snapshots(ticket_no, {"TOP": "2026/12/a.jpg"})


def test_attach_snapshots_rejects_an_empty_batch(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    with pytest.raises(ValueError, match=ERROR_SNAPSHOT_PATH_REQUIRED):
        logic.attach_snapshots(ticket_no, {})


def test_attach_snapshots_rejects_a_blank_path(
    logic: WeighingLogic,
    state: WeighingState,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)

    with pytest.raises(ValueError, match=ERROR_SNAPSHOT_PATH_REQUIRED):
        logic.attach_snapshots(ticket_no, {PhotoRole.PLATE: "   "})


def test_attach_snapshots_rejects_a_path_that_is_too_long(
    logic: WeighingLogic,
    state: WeighingState,
    session: Session,
    partner: Partner,
    material: Material,
) -> None:
    ticket_no = open_ticket(logic, state, partner, material)
    too_long = ERROR_SNAPSHOT_PATH_TOO_LONG.format(
        length=MAX_RELATIVE_PATH_LENGTH
    )

    with pytest.raises(ValueError, match=re.escape(too_long)):
        logic.attach_snapshots(
            ticket_no,
            {PhotoRole.PLATE: "a" * (MAX_RELATIVE_PATH_LENGTH + 1)},
        )

    assert state.error_message == ""
    assert photo_rows(session) == []


