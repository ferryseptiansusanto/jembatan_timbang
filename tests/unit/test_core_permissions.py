"""Unit tests for ``core.permissions`` (Task 0.2.1).

Covers the happy path (every role may open the four shared menus), the edge case
(unknown / missing role) and the negative case (Operator may not open Settings).
"""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest

from core import permissions

EXPECTED_MENUS = (
    ("file", "File"),
    ("master_data", "Master Data"),
    ("transaksi", "Transaksi"),
    ("laporan", "Laporan"),
    ("settings", "Settings"),
)


def test_main_menus_follow_the_blueprint_order() -> None:
    assert tuple((menu.key, menu.label) for menu in permissions.MAIN_MENUS) == (
        EXPECTED_MENUS
    )


def test_menu_keys_are_unique() -> None:
    keys = [menu.key for menu in permissions.MAIN_MENUS]

    assert len(keys) == len(set(keys)) == 5


def test_every_menu_icon_exists_in_flet() -> None:
    for menu in permissions.MAIN_MENUS:
        assert hasattr(ft.Icons, menu.icon_name), menu.icon_name


def test_every_menu_has_an_indonesian_description() -> None:
    for menu in permissions.MAIN_MENUS:
        assert menu.description.strip()
        assert not menu.description.islower()


@pytest.mark.parametrize(
    ("role", "menu_key"),
    [
        (permissions.ROLE_ADMIN, "file"),
        (permissions.ROLE_ADMIN, "master_data"),
        (permissions.ROLE_ADMIN, "transaksi"),
        (permissions.ROLE_ADMIN, "laporan"),
        (permissions.ROLE_ADMIN, "settings"),
        (permissions.ROLE_SUPERVISOR, "settings"),
        (permissions.ROLE_OPERATOR, "file"),
        (permissions.ROLE_OPERATOR, "master_data"),
        (permissions.ROLE_OPERATOR, "transaksi"),
        (permissions.ROLE_OPERATOR, "laporan"),
    ],
)
def test_allowed_menus_per_role(role: str, menu_key: str) -> None:
    assert permissions.can_access_menu(role, menu_key) is True


@pytest.mark.parametrize("role", [None, "", "OPERATOR", "SUPERVISOR", "ADMIN"])
def test_settings_is_locked_for_operator_and_unknown_roles(role: str | None) -> None:
    expected = role in {permissions.ROLE_ADMIN, permissions.ROLE_SUPERVISOR}

    assert permissions.can_access_menu(role, "settings") is expected


@pytest.mark.parametrize("role", [None, "", "GUEST"])
def test_unknown_role_cannot_open_any_menu(role: str | None) -> None:
    assert permissions.can_access_settings(role) is False
    assert permissions.can_access_menu(role, "transaksi") is False


def test_unknown_menu_key_is_denied() -> None:
    assert permissions.can_access_menu(permissions.ROLE_ADMIN, "pengaturan") is False
    assert permissions.can_access_menu(permissions.ROLE_ADMIN, None) is False
    assert permissions.menu_permission("pengaturan") is None
    assert permissions.menu_permission(None) is None


def test_menu_permission_returns_the_definition() -> None:
    menu = permissions.menu_permission("settings")

    assert menu is not None
    assert menu.label == "Settings"
    assert menu.is_allowed_for(permissions.ROLE_SUPERVISOR) is True
    assert menu.is_allowed_for(permissions.ROLE_OPERATOR) is False


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (permissions.ROLE_ADMIN, True),
        (permissions.ROLE_SUPERVISOR, True),
        (permissions.ROLE_OPERATOR, False),
        (None, False),
        ("", False),
    ],
)
def test_privileged_actions(role: str | None, allowed: bool) -> None:
    assert permissions.can_delete_master_data(role) is allowed
    assert permissions.can_void_ticket(role) is allowed


@pytest.mark.parametrize(
    ("role", "label"),
    [
        (permissions.ROLE_ADMIN, "Administrator"),
        (permissions.ROLE_SUPERVISOR, "Supervisor"),
        (permissions.ROLE_OPERATOR, "Operator"),
        ("GUEST", ""),
        (None, ""),
    ],
)
def test_role_label(role: str | None, label: str) -> None:
    assert permissions.role_label(role) == label


def test_module_stays_pure_python() -> None:
    source = Path(permissions.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "import sqlalchemy" not in source
    assert "from modules" not in source
