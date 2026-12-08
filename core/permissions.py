"""Role based access rules for the five main menus.

The module is pure Python: it imports neither ``flet`` nor ``sqlalchemy`` so the
``core`` shell (``core/app_coordinator.py``) and the ``modules`` layers can share
one single source of truth about which role may open which menu, exactly as
described in ``20-1-app-blueprint.md``.

Keeping the rule here also prevents the circular import that
``.cline/rules/02-architecture-mvvc.md`` forbids: ``core`` never imports
``modules``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = [
    "ALL_ROLES",
    "MAIN_MENUS",
    "MENU_FILE",
    "MENU_LAPORAN",
    "MENU_MASTER_DATA",
    "MENU_SETTINGS",
    "MENU_TRANSAKSI",
    "PRIVILEGED_ROLES",
    "ROLE_ADMIN",
    "ROLE_OPERATOR",
    "ROLE_SUPERVISOR",
    "MenuPermission",
    "can_access_menu",
    "can_access_settings",
    "can_delete_master_data",
    "can_void_ticket",
    "menu_permission",
    "role_label",
]

# --- Role codes (mirrors ``models.auth.UserRole`` values) -------------------
ROLE_ADMIN: Final = "ADMIN"
ROLE_SUPERVISOR: Final = "SUPERVISOR"
ROLE_OPERATOR: Final = "OPERATOR"

ALL_ROLES: Final[frozenset[str]] = frozenset(
    {ROLE_ADMIN, ROLE_SUPERVISOR, ROLE_OPERATOR}
)
PRIVILEGED_ROLES: Final[frozenset[str]] = frozenset({ROLE_ADMIN, ROLE_SUPERVISOR})

# --- Menu keys --------------------------------------------------------------
MENU_FILE: Final = "file"
MENU_MASTER_DATA: Final = "master_data"
MENU_TRANSAKSI: Final = "transaksi"
MENU_LAPORAN: Final = "laporan"
MENU_SETTINGS: Final = "settings"

_ROLE_LABELS: Final[dict[str, str]] = {
    ROLE_ADMIN: "Administrator",
    ROLE_SUPERVISOR: "Supervisor",
    ROLE_OPERATOR: "Operator",
}


@dataclass(frozen=True, slots=True)
class MenuPermission:
    """One entry of the five main menus with its allowed roles."""

    key: str
    label: str
    icon_name: str
    description: str
    roles: frozenset[str]

    def is_allowed_for(self, role: str | None) -> bool:
        """Return ``True`` when ``role`` may open this menu."""
        if not role:
            return False
        return role in self.roles


MAIN_MENUS: Final[tuple[MenuPermission, ...]] = (
    MenuPermission(
        key=MENU_FILE,
        label="File",
        icon_name="FOLDER_OPEN",
        description=(
            "Profil, ganti operator, ekspor cadangan data, dan keluar aplikasi."
        ),
        roles=ALL_ROLES,
    ),
    MenuPermission(
        key=MENU_MASTER_DATA,
        label="Master Data",
        icon_name="INVENTORY_2",
        description=(
            "Data kendaraan, jenis armada, relasi customer/supplier, dan material."
        ),
        roles=ALL_ROLES,
    ),
    MenuPermission(
        key=MENU_TRANSAKSI,
        label="Transaksi",
        icon_name="SCALE",
        description=(
            "Penimbangan masuk/keluar, daftar antrean kendaraan, dan pembatalan "
            "tiket."
        ),
        roles=ALL_ROLES,
    ),
    MenuPermission(
        key=MENU_LAPORAN,
        label="Laporan",
        icon_name="ASSESSMENT",
        description=(
            "Riwayat tiket, cetak ulang struk PDF, dan rekapitulasi periode."
        ),
        roles=ALL_ROLES,
    ),
    MenuPermission(
        key=MENU_SETTINGS,
        label="Settings",
        icon_name="SETTINGS",
        description=(
            "Port serial, kalibrasi load cell, plugin perangkat keras, dan "
            "manajemen pengguna."
        ),
        roles=PRIVILEGED_ROLES,
    ),
)

_MENU_BY_KEY: Final[dict[str, MenuPermission]] = {
    menu.key: menu for menu in MAIN_MENUS
}


def menu_permission(menu_key: str | None) -> MenuPermission | None:
    """Return the :class:`MenuPermission` for ``menu_key``, or ``None``."""
    if not menu_key:
        return None
    return _MENU_BY_KEY.get(menu_key)


def can_access_menu(role: str | None, menu_key: str | None) -> bool:
    """Return ``True`` when ``role`` may open ``menu_key``."""
    menu = menu_permission(menu_key)
    if menu is None:
        return False
    return menu.is_allowed_for(role)


def can_access_settings(role: str | None) -> bool:
    """Return ``True`` for the roles allowed to open the Settings menu."""
    return can_access_menu(role, MENU_SETTINGS)


def can_delete_master_data(role: str | None) -> bool:
    """Deleting master data is restricted to Admin and Supervisor."""
    return bool(role) and role in PRIVILEGED_ROLES


def can_void_ticket(role: str | None) -> bool:
    """Voiding a weighing ticket is restricted to Admin and Supervisor."""
    return bool(role) and role in PRIVILEGED_ROLES


def role_label(role: str | None) -> str:
    """Return the Indonesian label of ``role`` (empty for unknown roles)."""
    if not role:
        return ""
    return _ROLE_LABELS.get(role, "")
