"""Unit tests for ``core.shell_state`` (Task 0.2.1).

Covers the happy path (session + menu resolution), the edge cases (empty role,
unknown status, rounding) and the negative case (Settings locked without a
privileged role).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from core import permissions, shell_state
from core.shell_state import MenuEntry, ShellState, format_weight_kg


@pytest.mark.parametrize(
    ("weight", "expected"),
    [
        (None, "----"),
        (Decimal("0"), "0,00"),
        (Decimal("1450"), "1.450,00"),
        (Decimal("12340.5"), "12.340,50"),
        (Decimal("1234567.891"), "1.234.567,89"),
        (Decimal("-10.005"), "-10,01"),
        (Decimal("0.004"), "0,00"),
    ],
)
def test_format_weight_kg_uses_indonesian_separators(
    weight: Decimal | None,
    expected: str,
) -> None:
    assert format_weight_kg(weight) == expected


def test_format_weight_kg_accepts_integers() -> None:
    assert format_weight_kg(15200) == "15.200,00"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("CONNECTED", "Indikator terhubung"),
        ("DISCONNECTED", "Indikator terputus"),
        ("SIMULATOR", "Mode simulator"),
        ("UNKNOWN", "UNKNOWN"),
        (None, "Indikator terputus"),
    ],
)
def test_scale_status_label(status: str | None, expected: str) -> None:
    assert shell_state.scale_status_label(status) == expected


def test_default_state_is_signed_out_with_locked_settings() -> None:
    state = ShellState()

    assert state.is_authenticated is False
    assert state.user_display == ""
    assert state.role_label == ""
    assert state.weight_display == shell_state.PLACEHOLDER_WEIGHT
    assert state.scale_status_label == "Indikator terputus"
    assert state.can_open(permissions.MENU_TRANSAKSI) is False
    assert state.can_open(permissions.MENU_SETTINGS) is False


def test_operator_sees_five_menus_but_settings_stays_locked() -> None:
    state = ShellState()
    state.sign_in(full_name="Operator Satu", role=permissions.ROLE_OPERATOR)

    entries = state.menu_entries()

    assert len(entries) == 5
    assert [entry.key for entry in entries] == [
        menu.key for menu in permissions.MAIN_MENUS
    ]
    assert state.is_authenticated is True
    assert state.user_display == "Operator Satu (Operator)"
    settings = state.menu_entry(permissions.MENU_SETTINGS)
    assert isinstance(settings, MenuEntry)
    assert settings.locked is True
    assert state.can_open(permissions.MENU_SETTINGS) is False
    assert state.can_open(permissions.MENU_TRANSAKSI) is True


@pytest.mark.parametrize("role", [permissions.ROLE_ADMIN, permissions.ROLE_SUPERVISOR])
def test_privileged_roles_unlock_settings(role: str) -> None:
    state = ShellState()
    state.sign_in(full_name="Supervisor", role=role)

    assert state.can_open(permissions.MENU_SETTINGS) is True
    assert state.role_label in {"Administrator", "Supervisor"}


def test_sign_out_locks_every_menu_again() -> None:
    state = ShellState()
    state.sign_in(full_name="Admin", role=permissions.ROLE_ADMIN)
    state.active_menu = permissions.MENU_SETTINGS

    state.sign_out()

    assert state.is_authenticated is False
    assert state.active_menu == permissions.MENU_TRANSAKSI
    assert state.can_open(permissions.MENU_SETTINGS) is False


def test_weight_indicator_tracks_stability_and_status() -> None:
    state = ShellState()
    state.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    state.set_weight(Decimal("12340.5"), stable=True)

    assert state.weight_display == "12.340,50"
    assert state.weight_stable is True
    assert state.scale_status_label == "Indikator terhubung"

    state.set_weight(Decimal("12400"), stable=False)

    assert state.weight_display == "12.400,00"
    assert state.weight_stable is False


def test_disconnect_clears_the_last_reading() -> None:
    state = ShellState()
    state.set_scale_status(shell_state.SCALE_STATUS_SIMULATOR)
    state.set_weight(Decimal("500"), stable=True)

    state.set_scale_status(shell_state.SCALE_STATUS_DISCONNECTED)

    assert state.weight_kg is None
    assert state.weight_stable is False
    assert state.weight_display == shell_state.PLACEHOLDER_WEIGHT


def test_menu_entry_lookup_rejects_unknown_keys() -> None:
    state = ShellState()

    assert state.menu_entry("tidak_ada") is None
    assert state.menu_entry(None) is None
    assert state.can_open("tidak_ada") is False


def test_user_display_without_a_known_role() -> None:
    state = ShellState()
    state.sign_in(full_name="Tanpa Peran", role="GUEST")

    assert state.user_display == "Tanpa Peran"
    assert state.role_label == ""
    assert state.is_authenticated is True


def test_module_stays_pure_python() -> None:
    source = Path(shell_state.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source
    assert "import sqlalchemy" not in source
