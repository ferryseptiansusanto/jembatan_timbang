"""Reactive state of the Welcome Dashboard (Task T3.1.1).

``DashboardState`` is a plain dataclass: it imports neither ``flet`` nor
``sqlalchemy`` so ``modules/dashboard/dashboard_logic.py`` can fill it headless
and ``modules/dashboard/dashboard_view.py`` can render it inside the Flet single
thread (``.cline/rules/02-architecture-mvvc.md``).

The module also owns the small value objects shared by the Logic and View layers:

* :class:`PluginStatus` - one hardware plugin chip (CCTV, Barrier Gate, RFID/ANPR),
* :class:`TicketStatsRow` - the slim ticket projection the Logic layer aggregates,
* :class:`DailySummary` - the daily ``OPEN`` / ``CLOSED`` / tonnage cards,
* :func:`format_tonnage` - kilogram to ton rendering with Indonesian separators,
* :func:`is_open_weighing_shortcut` - the ``F2`` quick action matcher.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from core import permissions
from core.shell_state import (
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    SCALE_STATUS_SIMULATOR,
    format_weight_kg,
    scale_status_label,
)

__all__ = [
    "DAILY_SUMMARY_TITLE",
    "EMPTY_VALUE_DISPLAY",
    "KG_PER_TON",
    "PLUGIN_CCTV",
    "PLUGIN_GATE",
    "PLUGIN_LABELS",
    "PLUGIN_RFID_ANPR",
    "SCALE_STATUS_CONNECTED",
    "SCALE_STATUS_DISCONNECTED",
    "SCALE_STATUS_SIMULATOR",
    "SHORTCUT_OPEN_WEIGHING",
    "STABILITY_STABLE_TEXT",
    "STABILITY_UNKNOWN_TEXT",
    "STABILITY_UNSTABLE_TEXT",
    "TICKET_STATUS_CLOSED",
    "TICKET_STATUS_OPEN",
    "TICKET_STATUS_VOID",
    "TON_QUANTUM",
    "WEIGHING_MENU_KEY",
    "WEIGHT_QUANTUM",
    "DailySummary",
    "DashboardState",
    "PluginStatus",
    "TicketStatsRow",
    "format_tonnage",
    "is_open_weighing_shortcut",
    "kg_to_ton",
    "normalise_shortcut_key",
]

# --- Display tokens ----------------------------------------------------------
EMPTY_VALUE_DISPLAY: Final = "-"
DAILY_SUMMARY_TITLE: Final = "Ringkasan Hari Ini"
STABILITY_STABLE_TEXT: Final = "Stabil"
STABILITY_UNSTABLE_TEXT: Final = "Tidak stabil"
STABILITY_UNKNOWN_TEXT: Final = EMPTY_VALUE_DISPLAY
PLUGIN_ENABLED_TEXT: Final = "Aktif"
PLUGIN_DISABLED_TEXT: Final = "Nonaktif"

# --- Shortcut ----------------------------------------------------------------
SHORTCUT_OPEN_WEIGHING: Final = "F2"

# --- Numeric policy (``04-sqlalchemy-core.md``: ``Decimal`` only) ------------
WEIGHT_QUANTUM: Final = Decimal("0.01")
TON_QUANTUM: Final = Decimal("0.01")
KG_PER_TON: Final = Decimal("1000")
ZERO_WEIGHT: Final = Decimal("0.00")

# --- Ticket status (``20-2-weighbridge-domain.md``) --------------------------
TICKET_STATUS_OPEN: Final = "OPEN"
TICKET_STATUS_CLOSED: Final = "CLOSED"
TICKET_STATUS_VOID: Final = "VOID"

# --- Hardware plugins (``20-1-app-blueprint.md``) ----------------------------
PLUGIN_CCTV: Final = "cctv"
PLUGIN_GATE: Final = "gate"
PLUGIN_RFID_ANPR: Final = "rfid_anpr"
PLUGIN_LABELS: Final[dict[str, str]] = {
    PLUGIN_CCTV: "CCTV",
    PLUGIN_GATE: "Barrier Gate",
    PLUGIN_RFID_ANPR: "RFID / ANPR",
}

# Target of the ``F2`` quick action (``20-1-app-blueprint.md``).
WEIGHING_MENU_KEY: Final = permissions.MENU_TRANSAKSI


# -----------------------------------------------------------------------------
# Pure helpers
# -----------------------------------------------------------------------------
def kg_to_ton(net_tonnage_kg: Decimal) -> Decimal:
    """Convert a kilogram total to ton with two ``Decimal`` places."""
    return (Decimal(net_tonnage_kg) / KG_PER_TON).quantize(
        TON_QUANTUM,
        rounding=ROUND_HALF_UP,
    )


def format_tonnage(net_tonnage_kg: Decimal | None) -> str:
    """Render a kilogram total as ``12,34 ton``.

    ``None`` means "not loaded yet" and renders as :data:`EMPTY_VALUE_DISPLAY`.
    """
    if net_tonnage_kg is None:
        return EMPTY_VALUE_DISPLAY
    return f"{format_weight_kg(kg_to_ton(net_tonnage_kg))} ton"


def normalise_shortcut_key(key: str | None) -> str:
    """Upper-case and trim a keyboard key label (``f2`` becomes ``F2``)."""
    return (key or "").strip().upper()


def is_open_weighing_shortcut(key: str | None) -> bool:
    """``True`` when ``key`` is the ``F2`` quick action to the weighing screen."""
    return normalise_shortcut_key(key) == SHORTCUT_OPEN_WEIGHING


# -----------------------------------------------------------------------------
# Value objects
# -----------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class PluginStatus:
    """One hardware plugin chip displayed on the dashboard."""

    key: str
    label: str
    enabled: bool

    @property
    def status_text(self) -> str:
        """Indonesian on/off label of the plugin."""
        return PLUGIN_ENABLED_TEXT if self.enabled else PLUGIN_DISABLED_TEXT


@dataclass(frozen=True, slots=True)
class TicketStatsRow:
    """Slim ticket projection aggregated by the Logic layer."""

    status: str
    net_weight_kg: Decimal | None = None
    is_zero_net: bool = False


@dataclass(frozen=True, slots=True)
class DailySummary:
    """Daily counters rendered in the summary cards."""

    open_count: int = 0
    closed_count: int = 0
    void_count: int = 0
    net_tonnage_kg: Decimal = ZERO_WEIGHT

    @property
    def total_tickets(self) -> int:
        """Number of tickets seen today (``OPEN`` + ``CLOSED`` + ``VOID``)."""
        return self.open_count + self.closed_count + self.void_count

    @property
    def open_display(self) -> str:
        """Text of the ``OPEN`` card."""
        return str(self.open_count)

    @property
    def closed_display(self) -> str:
        """Text of the ``CLOSED`` card."""
        return str(self.closed_count)

    @property
    def void_display(self) -> str:
        """Text of the ``VOID`` card."""
        return str(self.void_count)

    @property
    def net_tonnage_display(self) -> str:
        """Text of the net tonnage card, e.g. ``12,34 ton``."""
        return format_tonnage(self.net_tonnage_kg)


# -----------------------------------------------------------------------------
# Screen state
# -----------------------------------------------------------------------------
@dataclass(slots=True)
class DashboardState:
    """Everything the Welcome Dashboard needs to paint itself."""

    operator_name: str = ""
    role_label: str = ""
    scale_status: str = SCALE_STATUS_DISCONNECTED
    weight_kg: Decimal | None = None
    weight_stable: bool = False
    summary: DailySummary = field(default_factory=DailySummary)
    plugins: list[PluginStatus] = field(default_factory=list)
    is_active: bool = False
    is_loading: bool = False
    error_message: str = ""
    success_message: str = ""

    # ------------------------------------------------------------------
    # Session
    # ------------------------------------------------------------------
    @property
    def greeting(self) -> str:
        """Headline of the welcome card."""
        if not self.operator_name:
            return "Selamat datang"
        return f"Selamat datang, {self.operator_name}"

    # ------------------------------------------------------------------
    # Scale indicator
    # ------------------------------------------------------------------
    @property
    def weight_display(self) -> str:
        """Formatted live weight (``----`` when there is no reading)."""
        return format_weight_kg(self.weight_kg)

    @property
    def is_connected(self) -> bool:
        """``True`` while the indicator (or the simulator) feeds readings."""
        return self.scale_status in (
            SCALE_STATUS_CONNECTED,
            SCALE_STATUS_SIMULATOR,
        )

    @property
    def scale_status_display(self) -> str:
        """Indonesian label of the scale connection state."""
        return scale_status_label(self.scale_status)

    @property
    def stability_display(self) -> str:
        """Indonesian stability label of the last reading."""
        if not self.is_connected or self.weight_kg is None:
            return STABILITY_UNKNOWN_TEXT
        if self.weight_stable:
            return STABILITY_STABLE_TEXT
        return STABILITY_UNSTABLE_TEXT

    # ------------------------------------------------------------------
    # Plugins
    # ------------------------------------------------------------------
    @property
    def active_plugins(self) -> tuple[PluginStatus, ...]:
        """The plugins currently enabled in ``scale_configs``."""
        return tuple(plugin for plugin in self.plugins if plugin.enabled)

    @property
    def active_plugin_labels(self) -> str:
        """Comma separated labels of the enabled plugins (or the empty text)."""
        labels = ", ".join(plugin.label for plugin in self.active_plugins)
        return labels or EMPTY_VALUE_DISPLAY

    def plugin(self, key: str) -> PluginStatus | None:
        """Return the plugin chip for ``key``, or ``None``."""
        for plugin in self.plugins:
            if plugin.key == key:
                return plugin
        return None

    # ------------------------------------------------------------------
    # Mutations driven by the coordinator
    # ------------------------------------------------------------------
    def apply_scale(
        self,
        weight_kg: Decimal | None,
        *,
        stable: bool | None = None,
        status: str | None = None,
    ) -> None:
        """Store the latest scale snapshot coming from the application shell."""
        if status is not None:
            self.scale_status = status
        self.weight_kg = weight_kg
        if stable is not None:
            self.weight_stable = stable

    def set_summary(self, summary: DailySummary) -> None:
        """Replace the daily summary counters."""
        self.summary = summary

    def set_plugins(
        self,
        plugins: list[PluginStatus] | tuple[PluginStatus, ...],
    ) -> None:
        """Replace the hardware plugin chips."""
        self.plugins = list(plugins)

    def sync_session(self, full_name: str, role_label: str) -> None:
        """Copy the signed in operator from the application shell."""
        self.operator_name = full_name.strip()
        self.role_label = role_label.strip()

    def clear_messages(self) -> None:
        """Clear both the error and the success message."""
        self.error_message = ""
        self.success_message = ""

    def signature(self) -> tuple[object, ...]:
        """Hashable snapshot used to repaint only when something changed."""
        return (
            self.operator_name,
            self.role_label,
            self.scale_status,
            self.weight_kg,
            self.weight_stable,
            self.summary,
            tuple(self.plugins),
            self.error_message,
        )
