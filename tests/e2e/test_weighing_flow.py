"""End to end weighing flow (Task T3.3.1).

The complete View -> Coordinator -> Logic -> database chain runs on an isolated
in-memory SQLite database (``StaticPool``) with a fake Flet page: Timbang 1
issues an ``OPEN`` ticket, a Timbang 2 Netto below the two layer tolerance is
rejected, the operator resolves it as ``ZERO_NET`` or with the Supervisor PIN,
and the ``VOID`` path keeps the ``AuditLog`` complete
(``20-2-weighbridge-domain.md``, ``06-testing-pytest.md``).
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
from core.app_coordinator import AppCoordinator
from core.shell_state import SCALE_STATUS_CONNECTED
from models.auth import User, UserRole
from models.base import Base
from models.master import (
    DEFAULT_BAUDRATE,
    DEFAULT_COM_PORT,
    Material,
    Partner,
    PartnerType,
    ScaleConfig,
)
from models.transaction import AuditLog, TicketStatus, WeighingTicket
from modules.weighing.weighing_coordinator import (
    VOID_FORBIDDEN_TITLE,
    WeighingCoordinator,
)
from modules.weighing.weighing_logic import (
    ACTION_CREATE_TICKET,
    ACTION_OVERRIDE_TICKET,
    ACTION_VOID_TICKET,
    ACTION_ZERO_NET_TICKET,
    ERROR_TICKET_IMMUTABLE,
    WeighingLogic,
)
from modules.weighing.weighing_state import (
    FIELD_MATERIAL_ID,
    FIELD_PARTNER_ID,
    FIELD_PLATE_NUMBER,
    STAGE_OUT,
    WeighingState,
)
from tests.fakes import FakeFilePicker, RecordingPage

pytestmark = pytest.mark.e2e

SUPERVISOR_PIN = "246802"
OPERATOR_PIN = "123456"
GROSS_KG = Decimal("18500.00")
BLOCKED_WEIGHT_2_KG = Decimal("18400.00")
VALID_WEIGHT_2_KG = Decimal("8000.00")


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lower the PBKDF2 work factor so the account fixtures stay fast."""
    monkeypatch.setattr(security, "ITERATIONS", 1_000)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite engine with every model table created."""
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        future=True,
        connect_args={"check_same_thread": False},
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
    """Active operator that fills the weighing screen."""
    account = User(
        username="operator",
        full_name="Operator Pos Timbang",
        role=UserRole.OPERATOR,
        is_active=True,
    )
    account.set_password("Rahasia#2026")
    account.set_pin(OPERATOR_PIN)
    session.add(account)
    session.commit()
    return account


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
    """Scale row whose defaults give ``50 + 200 = 250 kg`` of tolerance."""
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
def weighing_page() -> RecordingPage:
    """Fake Flet page that runs the short background tasks synchronously."""
    return RecordingPage()


@pytest.fixture
def app_coordinator(weighing_page: RecordingPage) -> AppCoordinator:
    """Root shell mounted on :class:`RecordingPage`."""
    return AppCoordinator(weighing_page)


@pytest.fixture
def state() -> WeighingState:
    """Empty weighing state."""
    return WeighingState()


@pytest.fixture
def coordinator(
    app_coordinator: AppCoordinator,
    state: WeighingState,
    session: Session,
    operator: User,
) -> WeighingCoordinator:
    """Coordinator wired to the real Logic layer of the isolated database."""
    logic = WeighingLogic(state, session, user_id=operator.id)
    return WeighingCoordinator(
        app_coordinator,
        state=state,
        logic=logic,
        file_picker=FakeFilePicker(),
        live_interval_s=0,
    )


# -----------------------------------------------------------------------------
# Flow helpers
# -----------------------------------------------------------------------------
def only_ticket(session: Session) -> WeighingTicket:
    """Return the single ``WeighingTicket`` row of the isolated database."""
    tickets = session.scalars(select(WeighingTicket)).all()
    assert len(tickets) == 1
    return tickets[0]


def audit_actions(session: Session) -> list[str]:
    """Return the ``AuditLog`` actions in insertion order."""
    return list(session.scalars(select(AuditLog.action).order_by(AuditLog.id)))


def sign_in(
    coordinator: WeighingCoordinator,
    role: str = permissions.ROLE_OPERATOR,
    user_id: int = 1,
) -> None:
    """Authenticate the fake shell and open the weighing menu."""
    coordinator.app.show_shell(
        full_name="Operator Pos Timbang", role=role, user_id=user_id
    )
    coordinator.open_weighing()


def register_stage_1(
    coordinator: WeighingCoordinator,
    partner: Partner,
    material: Material,
) -> int:
    """Fill Timbang 1, save it and return the ``OPEN`` ticket id."""
    coordinator.app.set_scale_status(SCALE_STATUS_CONNECTED)
    coordinator.app.set_weight(GROSS_KG, stable=True)
    coordinator.sync_live()
    coordinator.update_field(FIELD_PLATE_NUMBER, "B1234XY")
    coordinator.update_field(FIELD_PARTNER_ID, str(partner.id))
    coordinator.update_field(FIELD_MATERIAL_ID, str(material.id))

    coordinator.save()

    assert coordinator.state.open_ticket_count == 1
    return coordinator.state.open_tickets[0].ticket_id


def arm_stage_2(
    coordinator: WeighingCoordinator,
    ticket_id: int,
    weight_kg: Decimal,
) -> None:
    """Switch to Timbang 2, select the ticket and publish the new weight."""
    coordinator.switch_stage(STAGE_OUT)
    coordinator.select_ticket(str(ticket_id))
    coordinator.app.set_weight(weight_kg, stable=True)
    coordinator.sync_live()


# -----------------------------------------------------------------------------
# Two layer tolerance: rejection, Zero-Net and Supervisor override
# -----------------------------------------------------------------------------
def test_small_netto_is_rejected_then_closed_as_zero_net(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    operator: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, user_id=operator.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    weighing_page.dialogs.clear()

    arm_stage_2(coordinator, ticket_id, BLOCKED_WEIGHT_2_KG)
    coordinator.save()

    assert coordinator.state.needs_close_decision is True
    assert "250,00 kg" in coordinator.state.error_message
    assert coordinator.state.close_request is not None
    assert only_ticket(session).status == TicketStatus.OPEN
    assert weighing_page.last_dialog is coordinator.view.close_dialog

    coordinator.close_as_zero_net()

    ticket = only_ticket(session)
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.is_zero_net is True
    assert ticket.net_weight == Decimal("0.00")
    assert coordinator.state.needs_close_decision is False
    assert weighing_page.dialogs == []
    assert ACTION_ZERO_NET_TICKET in audit_actions(session)


def test_supervisor_override_keeps_the_real_netto(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    supervisor: User,
    operator: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, user_id=operator.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    weighing_page.dialogs.clear()
    arm_stage_2(coordinator, ticket_id, BLOCKED_WEIGHT_2_KG)
    coordinator.save()

    coordinator.update_pin(SUPERVISOR_PIN)
    coordinator.submit_override()

    ticket = only_ticket(session)
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.is_zero_net is False
    assert ticket.net_weight == Decimal("100.00")
    assert ticket.override_by == supervisor.id
    assert coordinator.state.needs_close_decision is False
    assert weighing_page.dialogs == []
    assert ACTION_OVERRIDE_TICKET in audit_actions(session)


def test_operator_pin_cannot_override_the_tolerance(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    operator: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, user_id=operator.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    weighing_page.dialogs.clear()
    arm_stage_2(coordinator, ticket_id, BLOCKED_WEIGHT_2_KG)
    coordinator.save()

    coordinator.update_pin(OPERATOR_PIN)
    coordinator.submit_override()

    assert coordinator.state.needs_close_decision is True
    assert "PIN" in coordinator.state.dialog_error
    assert only_ticket(session).status == TicketStatus.OPEN
    assert weighing_page.last_dialog is coordinator.view.close_dialog


def test_closed_ticket_cannot_be_weighed_again(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    operator: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, user_id=operator.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    weighing_page.dialogs.clear()
    arm_stage_2(coordinator, ticket_id, VALID_WEIGHT_2_KG)

    coordinator.save()

    closed = only_ticket(session)
    assert closed.status == TicketStatus.CLOSED
    assert closed.net_weight == Decimal("10500.00")
    assert weighing_page.dialogs == []

    assert coordinator.logic.close_stage_2(ticket_id) is None

    assert coordinator.state.error_message == ERROR_TICKET_IMMUTABLE
    assert only_ticket(session).status == TicketStatus.CLOSED


# -----------------------------------------------------------------------------
# VOID: mandatory reason + Supervisor PIN + AuditLog
# -----------------------------------------------------------------------------
def test_void_requires_a_reason_and_a_supervisor_pin(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    supervisor: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, permissions.ROLE_ADMIN, supervisor.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    coordinator.select_ticket(str(ticket_id))
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()

    assert coordinator.state.needs_void_decision is True
    assert weighing_page.last_dialog is coordinator.view.void_dialog

    coordinator.update_void_reason("salah input plat nomor")
    coordinator.update_pin(OPERATOR_PIN)
    coordinator.submit_void()

    assert coordinator.state.needs_void_decision is True
    assert "PIN" in coordinator.state.dialog_error
    assert only_ticket(session).status == TicketStatus.OPEN

    coordinator.update_pin(SUPERVISOR_PIN)
    coordinator.submit_void()

    ticket = only_ticket(session)
    assert ticket.status == TicketStatus.VOID
    assert ticket.void_reason == "salah input plat nomor"
    assert ticket.override_by == supervisor.id
    assert coordinator.state.needs_void_decision is False
    assert weighing_page.dialogs == []
    assert ACTION_CREATE_TICKET in audit_actions(session)
    assert ACTION_VOID_TICKET in audit_actions(session)


def test_operator_cannot_open_the_void_dialog(
    coordinator: WeighingCoordinator,
    session: Session,
    partner: Partner,
    material: Material,
    scale_config: ScaleConfig,
    operator: User,
    weighing_page: RecordingPage,
) -> None:
    sign_in(coordinator, user_id=operator.id)
    ticket_id = register_stage_1(coordinator, partner, material)
    coordinator.select_ticket(str(ticket_id))
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()

    assert coordinator.state.needs_void_decision is False
    assert weighing_page.last_dialog is not coordinator.view.void_dialog
    assert VOID_FORBIDDEN_TITLE in str(weighing_page.last_dialog.title)
    assert only_ticket(session).status == TicketStatus.OPEN
