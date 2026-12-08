"""Unit tests for the Welcome Dashboard Logic and State layers (Task T3.1.1).

Everything runs headless: :class:`DashboardState` is a plain dataclass and
:class:`DashboardLogic` only touches ``sqlalchemy``, so no Flet window is needed
(``.cline/rules/06-testing-pytest.md``).

The ``weighing_tickets`` table is registered by Task T3.2.1. The aggregation
cases still inject a synthetic ``Table`` (dependency injection) so they never
mutate ``Base.metadata`` nor depend on the real column set.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core import permissions
from core.exceptions import DatabaseError
from core.shell_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    SCALE_STATUS_SIMULATOR,
)
from models.base import Base
from models.master import ScaleConfig
from modules.dashboard.dashboard_logic import (
    TICKET_TABLE_NAME,
    DashboardLogic,
    build_plugin_statuses,
    summarize_tickets,
)
from modules.dashboard.dashboard_state import (
    PLUGIN_CCTV,
    PLUGIN_GATE,
    PLUGIN_LABELS,
    PLUGIN_RFID_ANPR,
    TICKET_STATUS_CLOSED,
    TICKET_STATUS_OPEN,
    TICKET_STATUS_VOID,
    WEIGHING_MENU_KEY,
    DailySummary,
    DashboardState,
    PluginStatus,
    TicketStatsRow,
    format_tonnage,
    is_open_weighing_shortcut,
    kg_to_ton,
    normalise_shortcut_key,
)

TODAY = date(2026, 12, 8)
YESTERDAY = TODAY - timedelta(days=1)

# The synthetic table must not collide with the real ``weighing_tickets`` table
# that Task T3.2.1 registers in ``Base.metadata``.
STUB_TICKET_TABLE_NAME = "weighing_tickets_stub"



# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------
@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite engine."""
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, future=True)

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
def ticket_table() -> Table:
    """Synthetic ``weighing_tickets`` table mirroring the T3.2.1 model."""
    return _build_ticket_table()


@pytest.fixture
def state() -> DashboardState:
    """Empty dashboard state."""
    return DashboardState()


def _build_ticket_table(
    *,
    with_status: bool = True,
    with_net_weight: bool = True,
    with_zero_net: bool = True,
) -> Table:
    """Create the synthetic ticket table used by the aggregation cases."""
    columns: list[Any] = [Column("id", Integer, primary_key=True)]
    if with_status:
        columns.append(Column("status", String(16), nullable=False))
    if with_net_weight:
        columns.append(Column("net_weight", Numeric(12, 2)))
    if with_zero_net:
        columns.append(Column("is_zero_net", Boolean, nullable=False, default=False))
    columns.append(Column("created_at", DateTime, nullable=False))
    return Table(STUB_TICKET_TABLE_NAME, MetaData(), *columns)


def _prepare_tickets(engine: Engine, table: Table) -> None:
    """Create ``table`` inside the isolated engine."""
    table.metadata.create_all(engine)


def _insert_tickets(
    session: Session,
    table: Table,
    rows: list[dict[str, Any]],
) -> None:
    """Insert ``rows`` into the synthetic ticket table."""
    session.execute(table.insert(), rows)
    session.commit()


def _today_row(
    status: str,
    *,
    net_weight: str | None = None,
    zero_net: bool = False,
    hour: int = 9,
) -> dict[str, Any]:
    """Build one ticket row created today."""
    row: dict[str, Any] = {
        "status": status,
        "created_at": datetime(TODAY.year, TODAY.month, TODAY.day, hour, 0, 0),
        "is_zero_net": zero_net,
        "net_weight": None,
    }
    if net_weight is not None:
        row["net_weight"] = Decimal(net_weight)
    return row


def _yesterday_row(
    status: str,
    *,
    net_weight: str | None = None,
) -> dict[str, Any]:
    """Build one ticket row created yesterday."""
    row: dict[str, Any] = {
        "status": status,
        "created_at": datetime(
            YESTERDAY.year, YESTERDAY.month, YESTERDAY.day, 15, 30, 0
        ),
        "is_zero_net": False,
        "net_weight": None,
    }
    if net_weight is not None:
        row["net_weight"] = Decimal(net_weight)
    return row

# -----------------------------------------------------------------------------
# Pure helpers & value objects
# -----------------------------------------------------------------------------
def test_kg_to_ton_uses_two_decimal_places() -> None:
    assert kg_to_ton(Decimal("12340.00")) == Decimal("12.34")


@pytest.mark.parametrize(
    ("kilograms", "expected"),
    [
        ("1250", "1.25"),
        ("1234", "1.23"),
        ("1235", "1.24"),
        ("0", "0.00"),
        ("999", "1.00"),
    ],
)
def test_kg_to_ton_rounds_half_up(kilograms: str, expected: str) -> None:
    assert kg_to_ton(Decimal(kilograms)) == Decimal(expected)


def test_format_tonnage_renders_indonesian_separators() -> None:
    assert format_tonnage(Decimal("12340.00")) == "12,34 ton"
    assert format_tonnage(Decimal("0")) == "0,00 ton"
    assert format_tonnage(Decimal("1234567")) == "1.234,57 ton"


def test_format_tonnage_renders_placeholder_when_unknown() -> None:
    assert format_tonnage(None) == "-"


@pytest.mark.parametrize(
    ("raw_key", "expected"),
    [("F2", "F2"), ("f2", "F2"), (" f2 ", "F2"), ("", ""), (None, "")],
)
def test_normalise_shortcut_key(raw_key: str | None, expected: str) -> None:
    assert normalise_shortcut_key(raw_key) == expected


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("F2", True),
        ("f2", True),
        ("F1", False),
        ("F12", False),
        ("", False),
        (None, False),
    ],
)
def test_is_open_weighing_shortcut(key: str | None, expected: bool) -> None:
    assert is_open_weighing_shortcut(key) is expected


def test_weighing_menu_key_points_to_transaksi() -> None:
    assert WEIGHING_MENU_KEY == permissions.MENU_TRANSAKSI


def test_plugin_status_texts() -> None:
    enabled = PluginStatus(key=PLUGIN_CCTV, label="CCTV", enabled=True)
    disabled = PluginStatus(key=PLUGIN_GATE, label="Barrier Gate", enabled=False)

    assert enabled.status_text == "Aktif"
    assert disabled.status_text == "Nonaktif"


def test_daily_summary_displays() -> None:
    summary = DailySummary(
        open_count=3,
        closed_count=7,
        void_count=2,
        net_tonnage_kg=Decimal("12340.00"),
    )

    assert summary.total_tickets == 12
    assert summary.open_display == "3"
    assert summary.closed_display == "7"
    assert summary.void_display == "2"
    assert summary.net_tonnage_display == "12,34 ton"


def test_daily_summary_defaults_are_zero() -> None:
    summary = DailySummary()

    assert summary.total_tickets == 0
    assert summary.net_tonnage_kg == Decimal("0.00")
    assert summary.net_tonnage_display == "0,00 ton"


# -----------------------------------------------------------------------------
# summarize_tickets
# -----------------------------------------------------------------------------
def test_summarize_tickets_without_rows_returns_zeroes() -> None:
    assert summarize_tickets([]) == DailySummary()


def test_summarize_tickets_counts_every_status() -> None:
    summary = summarize_tickets(
        [
            TicketStatsRow(status=TICKET_STATUS_OPEN),
            TicketStatsRow(
                status=TICKET_STATUS_CLOSED, net_weight_kg=Decimal("100.00")
            ),
            TicketStatsRow(
                status=TICKET_STATUS_CLOSED, net_weight_kg=Decimal("40.50")
            ),
            TicketStatsRow(
                status=TICKET_STATUS_VOID, net_weight_kg=Decimal("999.00")
            ),
        ]
    )

    assert summary.open_count == 1
    assert summary.closed_count == 2
    assert summary.void_count == 1
    assert summary.net_tonnage_kg == Decimal("140.50")


def test_summarize_tickets_skips_void_and_zero_net_tonnage() -> None:
    summary = summarize_tickets(
        [
            TicketStatsRow(
                status=TICKET_STATUS_CLOSED, net_weight_kg=Decimal("500.00")
            ),
            TicketStatsRow(
                status=TICKET_STATUS_CLOSED,
                net_weight_kg=Decimal("0.00"),
                is_zero_net=True,
            ),
            TicketStatsRow(
                status=TICKET_STATUS_VOID, net_weight_kg=Decimal("750.00")
            ),
        ]
    )

    assert summary.closed_count == 2
    assert summary.void_count == 1
    assert summary.net_tonnage_kg == Decimal("500.00")


def test_summarize_tickets_ignores_unknown_and_missing_status() -> None:
    summary = summarize_tickets(
        [
            TicketStatsRow(status="DRAFT"),
            TicketStatsRow(status=""),
            TicketStatsRow(status=TICKET_STATUS_CLOSED, net_weight_kg=None),
        ]
    )

    assert summary.closed_count == 1
    assert summary.open_count == 0
    assert summary.void_count == 0
    assert summary.net_tonnage_kg == Decimal("0.00")


def test_summarize_tickets_accepts_an_open_count_override() -> None:
    summary = summarize_tickets(
        [TicketStatsRow(status=TICKET_STATUS_CLOSED, net_weight_kg=Decimal("10.00"))],
        open_count=4,
    )

    assert summary.open_count == 4


def test_summarize_tickets_normalises_lowercase_status() -> None:
    summary = summarize_tickets(
        [
            TicketStatsRow(status=" open "),
            TicketStatsRow(status="closed", net_weight_kg=Decimal("12.00")),
        ]
    )

    assert summary.open_count == 1
    assert summary.closed_count == 1


# -----------------------------------------------------------------------------
# build_plugin_statuses
# -----------------------------------------------------------------------------
def test_build_plugin_statuses_maps_every_flag() -> None:
    statuses = build_plugin_statuses((True, False, True))

    assert [status.key for status in statuses] == list(PLUGIN_LABELS)
    assert {status.key: status.enabled for status in statuses} == {
        PLUGIN_CCTV: True,
        PLUGIN_GATE: False,
        PLUGIN_RFID_ANPR: True,
    }
    assert [status.label for status in statuses] == list(PLUGIN_LABELS.values())


def test_build_plugin_statuses_without_flags_disables_everything() -> None:
    statuses = build_plugin_statuses(None)

    assert len(statuses) == 3
    assert all(status.enabled is False for status in statuses)


# -----------------------------------------------------------------------------
# DashboardState
# -----------------------------------------------------------------------------
def test_state_greeting_without_operator(state: DashboardState) -> None:
    assert state.greeting == "Selamat datang"


def test_state_sync_session_builds_the_greeting(state: DashboardState) -> None:
    state.sync_session("  Ferry  ", " Administrator ")

    assert state.operator_name == "Ferry"
    assert state.role_label == "Administrator"
    assert state.greeting == "Selamat datang, Ferry"


def test_state_weight_display_without_reading(state: DashboardState) -> None:
    assert state.weight_display == "----"


def test_state_apply_scale_updates_the_snapshot(state: DashboardState) -> None:
    state.apply_scale(
        Decimal("12340.5"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )

    assert state.weight_display == "12.340,50"
    assert state.weight_stable is True
    assert state.is_connected is True
    assert state.scale_status_display == "Indikator terhubung"
    assert state.stability_display == "Stabil"


def test_state_apply_scale_keeps_previous_stability_when_omitted(
    state: DashboardState,
) -> None:
    state.apply_scale(Decimal("10"), stable=True, status=SCALE_STATUS_CONNECTED)

    state.apply_scale(Decimal("20"))

    assert state.weight_stable is True
    assert state.weight_kg == Decimal("20")


def test_state_stability_is_unknown_without_reading(state: DashboardState) -> None:
    state.apply_scale(None, status=SCALE_STATUS_SIMULATOR)

    assert state.stability_display == "-"
    assert state.scale_status_display == "Mode simulator"


def test_state_reports_unstable_reading(state: DashboardState) -> None:
    state.apply_scale(Decimal("500"), stable=False, status=SCALE_STATUS_CONNECTED)

    assert state.stability_display == "Tidak stabil"


def test_state_disconnected_label(state: DashboardState) -> None:
    state.apply_scale(Decimal("500"), status=SCALE_STATUS_DISCONNECTED)

    assert state.is_connected is False
    assert state.scale_status_display == "Indikator terputus"
    assert state.stability_display == "-"


def test_state_plugin_accessors(state: DashboardState) -> None:
    state.set_plugins(build_plugin_statuses((True, False, True)))

    assert state.active_plugin_labels == "CCTV, RFID / ANPR"
    assert [plugin.key for plugin in state.active_plugins] == [
        PLUGIN_CCTV,
        PLUGIN_RFID_ANPR,
    ]
    gate = state.plugin(PLUGIN_GATE)
    assert gate is not None
    assert gate.enabled is False


def test_state_active_plugin_labels_without_plugins(state: DashboardState) -> None:
    assert state.active_plugin_labels == "-"
    assert state.plugin(PLUGIN_CCTV) is None


def test_state_set_plugins_accepts_a_tuple(state: DashboardState) -> None:
    statuses = tuple(build_plugin_statuses((False, False, False)))

    state.set_plugins(statuses)

    assert state.plugins == list(statuses)


def test_state_set_summary_replaces_the_counters(state: DashboardState) -> None:
    summary = DailySummary(open_count=1, closed_count=2, void_count=3)

    state.set_summary(summary)

    assert state.summary is summary


def test_state_clear_messages(state: DashboardState) -> None:
    state.error_message = "Gagal"
    state.success_message = "Berhasil"

    state.clear_messages()

    assert state.error_message == ""
    assert state.success_message == ""


def test_state_signature_changes_with_the_live_weight(
    state: DashboardState,
) -> None:
    before = state.signature()

    state.apply_scale(Decimal("1500"), stable=True, status=SCALE_STATUS_CONNECTED)

    assert state.signature() != before


def test_state_signature_is_stable_without_changes(state: DashboardState) -> None:
    assert state.signature() == state.signature()


# -----------------------------------------------------------------------------
# DashboardLogic - table resolution
# -----------------------------------------------------------------------------
def test_ticket_table_falls_back_to_metadata_lookup(
    state: DashboardState,
    session: Session,
) -> None:
    logic = DashboardLogic(state, session)

    # Task T3.2.1 registered ``weighing_tickets`` in ``Base.metadata``.
    assert logic.ticket_table is Base.metadata.tables[TICKET_TABLE_NAME]


def test_ticket_table_prefers_the_injected_table(
    state: DashboardState,
    session: Session,
    ticket_table: Table,
) -> None:
    logic = DashboardLogic(state, session, ticket_table=ticket_table)

    assert logic.ticket_table is ticket_table


def test_load_daily_summary_without_rows_returns_zeroes(
    state: DashboardState,
    session: Session,
) -> None:
    logic = DashboardLogic(state, session)

    summary = logic.load_daily_summary(TODAY)

    assert summary == DailySummary()
    assert state.summary == DailySummary()


# -----------------------------------------------------------------------------
# DashboardLogic - aggregation
# -----------------------------------------------------------------------------
def test_load_daily_summary_aggregates_todays_tickets(
    engine: Engine,
    session: Session,
    state: DashboardState,
    ticket_table: Table,
) -> None:
    _prepare_tickets(engine, ticket_table)
    _insert_tickets(
        session,
        ticket_table,
        [
            _today_row(TICKET_STATUS_OPEN),
            _today_row(TICKET_STATUS_CLOSED, net_weight="12340.00"),
            _today_row(TICKET_STATUS_CLOSED, net_weight="0.00", zero_net=True),
            _today_row(TICKET_STATUS_VOID, net_weight="8000.00", hour=11),
        ],
    )
    logic = DashboardLogic(state, session, ticket_table=ticket_table)

    summary = logic.load_daily_summary(TODAY)

    assert summary.open_count == 1
    assert summary.closed_count == 2
    assert summary.void_count == 1
    assert summary.net_tonnage_kg == Decimal("12340.00")
    assert summary.net_tonnage_display == "12,34 ton"
    assert state.summary == summary


def test_load_daily_summary_counts_open_tickets_from_other_days(
    engine: Engine,
    session: Session,
    state: DashboardState,
    ticket_table: Table,
) -> None:
    _prepare_tickets(engine, ticket_table)
    _insert_tickets(
        session,
        ticket_table,
        [
            _today_row(TICKET_STATUS_OPEN),
            _yesterday_row(TICKET_STATUS_OPEN),
            _yesterday_row(TICKET_STATUS_CLOSED, net_weight="999.00"),
        ],
    )
    logic = DashboardLogic(state, session, ticket_table=ticket_table)

    summary = logic.load_daily_summary(TODAY)

    # Two tickets are still open (any date) but only today's tickets count.
    assert summary.open_count == 2
    assert summary.closed_count == 0
    assert summary.net_tonnage_kg == Decimal("0.00")


def test_load_daily_summary_without_net_weight_column_still_counts_tickets(
    engine: Engine,
    session: Session,
    state: DashboardState,
) -> None:
    table = _build_ticket_table(with_net_weight=False, with_zero_net=False)
    _prepare_tickets(engine, table)
    _insert_tickets(
        session,
        table,
        [
            {
                "status": TICKET_STATUS_CLOSED,
                "created_at": datetime(TODAY.year, TODAY.month, TODAY.day, 8, 0),
            },
            {
                "status": TICKET_STATUS_VOID,
                "created_at": datetime(TODAY.year, TODAY.month, TODAY.day, 9, 0),
            },
        ],
    )
    logic = DashboardLogic(state, session, ticket_table=table)

    summary = logic.load_daily_summary(TODAY)

    assert summary.closed_count == 1
    assert summary.void_count == 1
    assert summary.net_tonnage_kg == Decimal("0.00")


def test_load_daily_summary_without_status_column_returns_zeroes(
    engine: Engine,
    session: Session,
    state: DashboardState,
) -> None:
    table = _build_ticket_table(with_status=False, with_net_weight=False)
    _prepare_tickets(engine, table)
    _insert_tickets(
        session,
        table,
        [{"created_at": datetime(TODAY.year, TODAY.month, TODAY.day, 8, 0, 0)}],
    )
    logic = DashboardLogic(state, session, ticket_table=table)

    assert logic.load_daily_summary(TODAY) == DailySummary()


def test_load_daily_summary_defaults_to_today(
    engine: Engine,
    session: Session,
    state: DashboardState,
    ticket_table: Table,
) -> None:
    _prepare_tickets(engine, ticket_table)
    today = date.today()
    _insert_tickets(
        session,
        ticket_table,
        [
            {
                "status": TICKET_STATUS_CLOSED,
                "net_weight": Decimal("500.00"),
                "is_zero_net": False,
                "created_at": datetime(today.year, today.month, today.day, 7, 15),
            }
        ],
    )
    logic = DashboardLogic(state, session, ticket_table=ticket_table)

    summary = logic.load_daily_summary()

    assert summary.closed_count == 1
    assert summary.net_tonnage_kg == Decimal("500.00")


def test_load_daily_summary_does_not_change_the_state_on_failure(
    state: DashboardState,
) -> None:
    class BrokenSession:
        """Session double whose query fails like a dropped connection."""

        def execute(self, *_args: Any, **_kwargs: Any) -> Any:
            raise OperationalError("SELECT 1", {}, Exception("koneksi putus"))

    logic = DashboardLogic(
        state,
        cast(Session, BrokenSession()),
        ticket_table=_build_ticket_table(),
    )

    with pytest.raises(DatabaseError):
        logic.load_daily_summary(TODAY)

    assert state.summary == DailySummary()


# -----------------------------------------------------------------------------
# DashboardLogic - plugin flags & shortcut
# -----------------------------------------------------------------------------
def test_load_plugin_statuses_reads_the_scale_config(
    session: Session,
    state: DashboardState,
) -> None:
    session.add(
        ScaleConfig(
            cctv_enabled=True,
            gate_enabled=True,
            rfid_anpr_enabled=False,
        )
    )
    session.commit()
    logic = DashboardLogic(state, session)

    statuses = logic.load_plugin_statuses()

    assert {status.key: status.enabled for status in statuses} == {
        PLUGIN_CCTV: True,
        PLUGIN_GATE: True,
        PLUGIN_RFID_ANPR: False,
    }
    assert state.plugins == statuses


def test_load_plugin_statuses_without_config_disables_plugins(
    session: Session,
    state: DashboardState,
) -> None:
    logic = DashboardLogic(state, session)

    statuses = logic.load_plugin_statuses()

    assert len(statuses) == 3
    assert all(status.enabled is False for status in statuses)
    assert state.active_plugins == ()


def test_refresh_publishes_summary_and_plugins(
    engine: Engine,
    session: Session,
    state: DashboardState,
    ticket_table: Table,
) -> None:
    _prepare_tickets(engine, ticket_table)
    _insert_tickets(
        session,
        ticket_table,
        [_today_row(TICKET_STATUS_CLOSED, net_weight="1500.00")],
    )
    session.add(ScaleConfig(cctv_enabled=True))
    session.commit()
    logic = DashboardLogic(state, session, ticket_table=ticket_table)

    summary = logic.refresh(TODAY)

    assert summary.net_tonnage_kg == Decimal("1500.00")
    assert state.summary == summary
    assert state.plugin(PLUGIN_CCTV) is not None
    assert state.plugin(PLUGIN_CCTV).enabled is True


def test_shortcut_target_maps_f2_to_the_weighing_menu(
    state: DashboardState,
) -> None:
    logic = DashboardLogic(state)

    assert logic.shortcut_target("F2") == WEIGHING_MENU_KEY
    assert logic.shortcut_target("f2") == WEIGHING_MENU_KEY


@pytest.mark.parametrize("key", ["F1", "F3", "", None])
def test_shortcut_target_ignores_other_keys(
    state: DashboardState,
    key: str | None,
) -> None:
    logic = DashboardLogic(state)

    assert logic.shortcut_target(key) is None


def test_logic_without_state_still_returns_the_summary(
    engine: Engine,
    session: Session,
    ticket_table: Table,
) -> None:
    _prepare_tickets(engine, ticket_table)
    _insert_tickets(
        session,
        ticket_table,
        [_today_row(TICKET_STATUS_CLOSED, net_weight="250.00")],
    )
    logic = DashboardLogic(ticket_table=ticket_table, session=session)

    summary = logic.load_daily_summary(TODAY)

    assert summary.closed_count == 1
    assert summary.net_tonnage_kg == Decimal("250.00")

