"""Reactive state of the application shell (header, menus, weight indicator).

``ShellState`` is a plain dataclass: it imports neither ``flet`` nor
``sqlalchemy`` so ``core/app_coordinator.py`` can render it and the ``pytest``
suite can assert every menu/weight transition without a running GUI, as required
by ``.cline/rules/02-architecture-mvvc.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from core import permissions

__all__ = [
    "PLACEHOLDER_WEIGHT",
    "SCALE_STATUS_CONNECTED",
    "SCALE_STATUS_DISCONNECTED",
    "SCALE_STATUS_SIMULATOR",
    "MenuEntry",
    "ShellState",
    "format_weight_kg",
    "scale_status_label",
]

PLACEHOLDER_WEIGHT: Final = "----"
WEIGHT_QUANTUM: Final = Decimal("0.01")

SCALE_STATUS_DISCONNECTED: Final = "DISCONNECTED"
SCALE_STATUS_CONNECTED: Final = "CONNECTED"
SCALE_STATUS_SIMULATOR: Final = "SIMULATOR"

_SCALE_STATUS_LABELS: Final[dict[str, str]] = {
    SCALE_STATUS_DISCONNECTED: "Indikator terputus",
    SCALE_STATUS_CONNECTED: "Indikator terhubung",
    SCALE_STATUS_SIMULATOR: "Mode simulator",
}


def format_weight_kg(weight_kg: Decimal | None) -> str:
    """Format ``weight_kg`` with Indonesian separators (``12.340,50``).

    ``None`` means "no reading yet" and renders as :data:`PLACEHOLDER_WEIGHT`.
    """
    if weight_kg is None:
        return PLACEHOLDER_WEIGHT
    quantised = Decimal(weight_kg).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)
    is_negative = quantised < 0
    whole_part, _, fraction_part = f"{abs(quantised):.2f}".partition(".")
    grouped = f"{int(whole_part):,}".replace(",", ".")
    formatted = f"{grouped},{fraction_part}"
    return f"-{formatted}" if is_negative else formatted


def scale_status_label(status: str | None) -> str:
    """Return the Indonesian label of a scale connection status."""
    if not status:
        return _SCALE_STATUS_LABELS[SCALE_STATUS_DISCONNECTED]
    return _SCALE_STATUS_LABELS.get(status, status)



@dataclass(frozen=True, slots=True)
class MenuEntry:
    """One renderable main menu entry with its resolved permission."""

    key: str
    label: str
    icon_name: str
    description: str
    enabled: bool

    @property
    def locked(self) -> bool:
        """``True`` when the current role may not open this menu."""
        return not self.enabled


@dataclass(slots=True)
class ShellState:
    """Everything the application shell needs to paint itself."""

    app_version: str = ""
    user_id: int | None = None
    user_full_name: str = ""
    user_role: str = ""
    active_menu: str = permissions.MENU_TRANSAKSI
    weight_kg: Decimal | None = None
    weight_stable: bool = False
    scale_status: str = SCALE_STATUS_DISCONNECTED

    # ------------------------------------------------------------------
    # Session
    # ------------------------------------------------------------------
    @property
    def is_authenticated(self) -> bool:
        """``True`` once a session (role) is established."""
        return bool(self.user_role)

    @property
    def role_label(self) -> str:
        """Indonesian label of the current role."""
        return permissions.role_label(self.user_role)

    @property
    def user_display(self) -> str:
        """Header chip text, e.g. ``Ferry (Administrator)``."""
        if not self.user_full_name:
            return ""
        if self.role_label:
            return f"{self.user_full_name} ({self.role_label})"
        return self.user_full_name

    def sign_in(
        self,
        full_name: str,
        role: str,
        user_id: int | None = None,
    ) -> None:
        """Attach the authenticated operator to the shell."""
        self.user_id = user_id
        self.user_full_name = full_name.strip()
        self.user_role = role.strip()

    def sign_out(self) -> None:
        """Detach the current operator; menus fall back to locked state."""
        self.user_id = None
        self.user_full_name = ""
        self.user_role = ""
        self.active_menu = permissions.MENU_TRANSAKSI

    # ------------------------------------------------------------------
    # Menus
    # ------------------------------------------------------------------
    def menu_entries(self) -> tuple[MenuEntry, ...]:
        """Return the five main menus resolved for the current role."""
        return tuple(
            MenuEntry(
                key=menu.key,
                label=menu.label,
                icon_name=menu.icon_name,
                description=menu.description,
                enabled=menu.is_allowed_for(self.user_role),
            )
            for menu in permissions.MAIN_MENUS
        )

    def menu_entry(self, menu_key: str | None) -> MenuEntry | None:
        """Return the resolved menu entry for ``menu_key``, or ``None``."""
        for entry in self.menu_entries():
            if entry.key == menu_key:
                return entry
        return None

    def can_open(self, menu_key: str | None) -> bool:
        """``True`` when the current role may open ``menu_key``."""
        entry = self.menu_entry(menu_key)
        return bool(entry and entry.enabled)

    # ------------------------------------------------------------------
    # Mini weight indicator
    # ------------------------------------------------------------------
    @property
    def weight_display(self) -> str:
        """Formatted gross weight shown in the header indicator."""
        return format_weight_kg(self.weight_kg)

    @property
    def scale_status_label(self) -> str:
        """Indonesian label of the current scale connection status."""
        return scale_status_label(self.scale_status)

    def set_weight(
        self,
        weight_kg: Decimal | None,
        *,
        stable: bool | None = None,
    ) -> None:
        """Store the latest scale reading, optionally updating stability."""
        self.weight_kg = weight_kg
        if stable is not None:
            self.weight_stable = stable

    def set_scale_status(self, status: str) -> None:
        """Store the latest scale connection status and reset the reading."""
        self.scale_status = status
        if status not in (SCALE_STATUS_CONNECTED, SCALE_STATUS_SIMULATOR):
            self.weight_kg = None
            self.weight_stable = False
