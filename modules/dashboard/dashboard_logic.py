"""Business rules of the Welcome Dashboard (Task T3.1.1).

The Logic layer is 100% headless: it imports ``sqlalchemy`` and the ``models``
but never ``flet``, so every rule below runs in ``pytest`` without a GUI window
(``.cline/rules/02-architecture-mvvc.md``).

Scope (``20-1-app-blueprint.md``):

* aggregate the daily ticket statistics shown in the summary cards -
  ``VOID`` tickets and ``Zero-Net`` closures never contribute to the net tonnage,
* read the ``scale_configs`` plugin flags (CCTV, Barrier Gate, RFID/ANPR),
* resolve the ``F2`` quick action to the ``Transaksi`` menu key.

Every monetary/weight figure uses ``decimal.Decimal`` (``04-sqlalchemy-core.md``).
The ``weighing_tickets`` table arrives in Task T3.2.1; until then
:meth:`DashboardLogic.ticket_table` resolves to ``None`` and the summary simply
stays empty instead of failing at login.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Column, Table, func, select
from sqlalchemy.orm import Session

from core.base_logic import BaseLogic
from models.base import Base
from models.master import ScaleConfig
from modules.dashboard.dashboard_state import (
    PLUGIN_CCTV,
    PLUGIN_GATE,
    PLUGIN_LABELS,
    PLUGIN_RFID_ANPR,
    TICKET_STATUS_CLOSED,
    TICKET_STATUS_OPEN,
    TICKET_STATUS_VOID,
    WEIGHING_MENU_KEY,
    WEIGHT_QUANTUM,
    DailySummary,
    DashboardState,
    PluginStatus,
    TicketStatsRow,
    is_open_weighing_shortcut,
)

logger = logging.getLogger(__name__)

__all__ = [
    "TICKET_TABLE_NAME",
    "DashboardLogic",
    "build_plugin_statuses",
    "summarize_tickets",
]

TICKET_TABLE_NAME: Final = "weighing_tickets"
NO_TICKET_TABLE_MESSAGE: Final = (
    "Tabel tiket penimbangan belum tersedia; ringkasan harian ditampilkan kosong."
)


def build_plugin_statuses(
    flags: tuple[bool, bool, bool] | None,
) -> list[PluginStatus]:
    """Return the three plugin chips ordered as :data:`PLUGIN_LABELS`."""
    cctv_enabled, gate_enabled, rfid_enabled = (
        flags if flags is not None else (False, False, False)
    )
    enabled_flags: dict[str, bool] = {
        PLUGIN_CCTV: bool(cctv_enabled),
        PLUGIN_GATE: bool(gate_enabled),
        PLUGIN_RFID_ANPR: bool(rfid_enabled),
    }
    return [
        PluginStatus(key=key, label=label, enabled=enabled_flags[key])
        for key, label in PLUGIN_LABELS.items()
    ]


def summarize_tickets(
    rows: Iterable[TicketStatsRow],
    *,
    open_count: int | None = None,
) -> DailySummary:
    """Aggregate ``rows`` into the daily dashboard counters.

    ``VOID`` tickets are counted but never summed into the tonnage, and a
    ``Zero-Net`` closure (Batal Muat) contributes ``0`` as well
    (``20-2-weighbridge-domain.md``). ``open_count`` overrides the number of
    ``OPEN`` tickets found in ``rows`` so the caller can count every still open
    ticket regardless of its creation date.
    """
    counted_open = 0
    closed_total = 0
    void_total = 0
    tonnage = Decimal("0.00")

    for row in rows:
        status = (row.status or "").strip().upper()
        if status == TICKET_STATUS_OPEN:
            counted_open += 1
            continue
        if status == TICKET_STATUS_VOID:
            void_total += 1
            continue
        if status != TICKET_STATUS_CLOSED:
            logger.debug("Status tiket diabaikan pada ringkasan: %s", row.status)
            continue
        closed_total += 1
        if row.is_zero_net or row.net_weight_kg is None:
            continue
        tonnage += Decimal(str(row.net_weight_kg))

    return DailySummary(
        open_count=counted_open if open_count is None else int(open_count),
        closed_count=closed_total,
        void_count=void_total,
        net_tonnage_kg=tonnage.quantize(WEIGHT_QUANTUM),
    )


def _column(table: Table, name: str) -> Column[Any] | None:
    """Return ``table.columns[name]`` or ``None`` when the column is absent."""
    if name not in table.columns:
        return None
    return table.columns[name]


def _to_stats_row(row: Any, *, has_net: bool, has_zero: bool) -> TicketStatsRow:
    """Map one database row onto :class:`TicketStatsRow`."""
    index = 1
    net_weight: Decimal | None = None
    if has_net:
        raw_weight = row[index]
        net_weight = None if raw_weight is None else Decimal(str(raw_weight))
        index += 1
    is_zero_net = bool(row[index]) if has_zero else False
    return TicketStatsRow(
        status=str(row[0] or ""),
        net_weight_kg=net_weight,
        is_zero_net=is_zero_net,
    )


class DashboardLogic(BaseLogic):
    """Read-only rules behind the Welcome Dashboard."""

    def __init__(
        self,
        state: DashboardState | None = None,
        session: Session | None = None,
        *,
        ticket_table: Table | None = None,
    ) -> None:
        super().__init__(state, session)
        # Dependency injection keeps the unit tests free of ``Base.metadata``
        # mutations; production resolves the table through ``Base.metadata``.
        self._ticket_table = ticket_table

    # ------------------------------------------------------------------
    # Table resolution
    # ------------------------------------------------------------------
    @property
    def ticket_table(self) -> Table | None:
        """The ``weighing_tickets`` table, or ``None`` before Task T3.2.1."""
        if self._ticket_table is not None:
            return self._ticket_table
        return Base.metadata.tables.get(TICKET_TABLE_NAME)

    # ------------------------------------------------------------------
    # Public API used by the coordinator
    # ------------------------------------------------------------------
    def load_daily_summary(self, day: date | None = None) -> DailySummary:
        """Read today's counters and publish them on the state."""
        target_day = day if day is not None else date.today()
        summary = self._read(
            lambda session: self._query_daily_summary(session, target_day)
        )
        if self.state is not None:
            self.state.set_summary(summary)
        return summary

    def load_plugin_statuses(self) -> list[PluginStatus]:
        """Read the ``scale_configs`` plugin flags and publish the chips."""
        flags = self._read(self._select_plugin_flags)
        statuses = build_plugin_statuses(flags)
        if self.state is not None:
            self.state.set_plugins(statuses)
        return statuses

    def refresh(self, day: date | None = None) -> DailySummary:
        """Reload the daily summary and the plugin flags in one call."""
        summary = self.load_daily_summary(day)
        self.load_plugin_statuses()
        return summary

    def shortcut_target(self, key: str | None) -> str | None:
        """Menu key triggered by ``key`` (``F2`` opens ``Transaksi``)."""
        if is_open_weighing_shortcut(key):
            return WEIGHING_MENU_KEY
        return None

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def _query_daily_summary(self, session: Session, day: date) -> DailySummary:
        """Build the counters straight from the ticket table."""
        table = self.ticket_table
        if table is None:
            logger.info(NO_TICKET_TABLE_MESSAGE)
            return DailySummary()

        status_column = _column(table, "status")
        if status_column is None:
            logger.warning("Tabel %s tidak memiliki kolom status.", TICKET_TABLE_NAME)
            return DailySummary()

        net_column = _column(table, "net_weight")
        zero_column = _column(table, "is_zero_net")
        selected: list[Any] = [status_column]
        if net_column is not None:
            selected.append(net_column)
        if zero_column is not None:
            selected.append(zero_column)

        statement = select(*selected)
        created_column = _column(table, "created_at")
        if created_column is not None:
            statement = statement.where(
                created_column >= datetime.combine(day, time.min)
            )

        has_net = net_column is not None
        has_zero = zero_column is not None
        rows: Sequence[TicketStatsRow] = [
            _to_stats_row(row, has_net=has_net, has_zero=has_zero)
            for row in session.execute(statement).all()
        ]
        open_total = self._count_open_tickets(session, table, status_column)
        return summarize_tickets(rows, open_count=open_total)

    def _count_open_tickets(
        self,
        session: Session,
        table: Table,
        status_column: Column[Any],
    ) -> int:
        """Count every ticket still ``OPEN``, whatever day it was created."""
        statement = (
            select(func.count())
            .select_from(table)
            .where(status_column == TICKET_STATUS_OPEN)
        )
        return int(session.execute(statement).scalar_one() or 0)

    def _select_plugin_flags(
        self,
        session: Session,
    ) -> tuple[bool, bool, bool] | None:
        """Return the ``(cctv, gate, rfid_anpr)`` flags, or ``None`` when unset."""
        statement = (
            select(
                ScaleConfig.cctv_enabled,
                ScaleConfig.gate_enabled,
                ScaleConfig.rfid_anpr_enabled,
            )
            .order_by(ScaleConfig.id)
            .limit(1)
        )
        row = session.execute(statement).first()
        if row is None:
            return None
        return bool(row[0]), bool(row[1]), bool(row[2])
