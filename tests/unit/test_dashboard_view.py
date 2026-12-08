"""Unit tests for the Welcome Dashboard View (Task T3.1.1).

The view is driven by a recording coordinator double, so every assertion stays
about rendering and event delegation - no database, no Flet page
(``.cline/rules/03-flet-ui.md``).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from core import theme
from modules.dashboard.dashboard_state import (
    PLUGIN_CCTV,
    PLUGIN_GATE,
    SCALE_STATUS_CONNECTED,
    SCALE_STATUS_DISCONNECTED,
    SCALE_STATUS_SIMULATOR,
    DailySummary,
    DashboardState,
    PluginStatus,
)
from modules.dashboard.dashboard_view import (
    NO_PLUGIN_TEXT,
    NO_SESSION_TEXT,
    SESSION_TEXT,
    DashboardView,
)


class RecordingCoordinator:
    """Coordinator double recording every delegated event."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def open_weighing(self) -> None:
        """Record the ``F2`` quick action."""
        self.calls.append("open_weighing")

    def reload_summary(self) -> None:
        """Record the ``Muat ulang`` action."""
        self.calls.append("reload_summary")


@pytest.fixture
def dashboard_view_state() -> DashboardState:
    """Empty dashboard state."""
    return DashboardState()


@pytest.fixture
def recording_coordinator() -> RecordingCoordinator:
    """Coordinator double used by the view."""
    return RecordingCoordinator()


@pytest.fixture
def dashboard_view(
    dashboard_view_state: DashboardState,
    recording_coordinator: RecordingCoordinator,
) -> DashboardView:
    """View bound to the state and the recording coordinator."""
    return DashboardView(dashboard_view_state, recording_coordinator)


def test_view_does_not_build_on_construction(dashboard_view: DashboardView) -> None:
    assert dashboard_view.root is None


def test_build_panel_returns_the_root(
    dashboard_view: DashboardView,
) -> None:
    root = dashboard_view.build_panel()

    assert root is dashboard_view.root
    assert root.expand is True


def test_build_panel_renders_the_active_session(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.sync_session("Ferry", "Administrator")

    dashboard_view.build_panel()

    assert dashboard_view.welcome_text.value == "Selamat datang, Ferry"
    assert dashboard_view.role_text.value == SESSION_TEXT.format(
        role="Administrator"
    )


def test_build_panel_without_session_shows_the_placeholder(
    dashboard_view: DashboardView,
) -> None:
    dashboard_view.build_panel()

    assert dashboard_view.welcome_text.value == "Selamat datang"
    assert dashboard_view.role_text.value == NO_SESSION_TEXT


# -----------------------------------------------------------------------------
# Live weight card
# -----------------------------------------------------------------------------
def test_refresh_renders_the_live_weight(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.apply_scale(
        Decimal("12340.5"),
        stable=True,
        status=SCALE_STATUS_CONNECTED,
    )

    dashboard_view.build_panel()

    assert dashboard_view.weight_text.value == "12.340,50"
    assert dashboard_view.weight_text.color == theme.BRAND_SEED_COLOR
    assert dashboard_view.status_text.value == "Indikator terhubung"
    assert dashboard_view.status_text.color == theme.SUCCESS_COLOR
    assert dashboard_view.stability_text.value == "Stabilitas: Stabil"
    assert dashboard_view.stability_text.color == theme.SUCCESS_COLOR


def test_refresh_renders_a_missing_reading(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.apply_scale(None, status=SCALE_STATUS_DISCONNECTED)

    dashboard_view.build_panel()

    assert dashboard_view.weight_text.value == "----"
    assert dashboard_view.weight_text.color == theme.MUTED_TEXT_COLOR
    assert dashboard_view.status_text.value == "Indikator terputus"
    assert dashboard_view.status_text.color == theme.DANGER_COLOR
    assert dashboard_view.stability_text.value == "Stabilitas: -"


def test_refresh_renders_the_simulator_in_warning_colour(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.apply_scale(Decimal("500"), status=SCALE_STATUS_SIMULATOR)

    dashboard_view.build_panel()

    assert dashboard_view.status_text.value == "Mode simulator"
    assert dashboard_view.status_text.color == theme.WARNING_COLOR


# -----------------------------------------------------------------------------
# Counters & tonnage
# -----------------------------------------------------------------------------
def test_refresh_renders_the_daily_cards(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.set_summary(
        DailySummary(
            open_count=3,
            closed_count=7,
            void_count=1,
            net_tonnage_kg=Decimal("12340.00"),
        )
    )

    dashboard_view.build_panel()

    assert dashboard_view.open_value.value == "3"
    assert dashboard_view.closed_value.value == "7"
    assert dashboard_view.tonnage_value.value == "12,34 ton"


def test_refresh_renders_zero_cards_without_a_summary(
    dashboard_view: DashboardView,
) -> None:
    dashboard_view.build_panel()

    assert dashboard_view.open_value.value == "0"
    assert dashboard_view.closed_value.value == "0"
    assert dashboard_view.tonnage_value.value == "0,00 ton"



# -----------------------------------------------------------------------------
# Plugin chips & messages
# -----------------------------------------------------------------------------
def test_refresh_renders_one_chip_per_plugin(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.set_plugins(
        [
            PluginStatus(key=PLUGIN_CCTV, label="CCTV", enabled=True),
            PluginStatus(key=PLUGIN_GATE, label="Barrier Gate", enabled=False),
        ]
    )

    dashboard_view.build_panel()

    assert len(dashboard_view.plugin_row.controls) == 2
    assert dashboard_view.plugin_row.controls[0].content.controls[1].controls[
        1
    ].value == "Aktif"
    assert dashboard_view.plugin_row.controls[1].content.controls[1].controls[
        1
    ].value == "Nonaktif"


def test_refresh_renders_the_plugin_placeholder(
    dashboard_view: DashboardView,
) -> None:
    dashboard_view.build_panel()

    assert len(dashboard_view.plugin_row.controls) == 1
    assert dashboard_view.plugin_row.controls[0].value == NO_PLUGIN_TEXT


def test_refresh_renders_the_error_banner(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view_state.error_message = "Koneksi terputus."

    dashboard_view.build_panel()

    assert dashboard_view.error_text.value == "Koneksi terputus."
    assert dashboard_view.error_text.visible is True


def test_refresh_hides_the_error_banner(
    dashboard_view: DashboardView,
) -> None:
    dashboard_view.build_panel()

    assert dashboard_view.error_text.value == ""
    assert dashboard_view.error_text.visible is False


def test_refresh_repaints_an_already_built_panel(
    dashboard_view: DashboardView,
    dashboard_view_state: DashboardState,
) -> None:
    dashboard_view.build_panel()

    dashboard_view_state.apply_scale(
        Decimal("780"),
        stable=False,
        status=SCALE_STATUS_CONNECTED,
    )
    dashboard_view_state.set_summary(DailySummary(open_count=5))
    dashboard_view.refresh()

    assert dashboard_view.weight_text.value == "780,00"
    assert dashboard_view.stability_text.value == "Stabilitas: Tidak stabil"
    assert dashboard_view.stability_text.color == theme.MUTED_TEXT_COLOR
    assert dashboard_view.open_value.value == "5"


# -----------------------------------------------------------------------------
# Event delegation
# -----------------------------------------------------------------------------
def test_shortcut_button_delegates_to_the_coordinator(
    dashboard_view: DashboardView,
    recording_coordinator: RecordingCoordinator,
) -> None:
    dashboard_view.build_panel()

    dashboard_view.shortcut_button.on_click(None)

    assert recording_coordinator.calls == ["open_weighing"]


def test_reload_button_delegates_to_the_coordinator(
    dashboard_view: DashboardView,
    recording_coordinator: RecordingCoordinator,
) -> None:
    dashboard_view.build_panel()

    dashboard_view.reload_button.on_click(None)

    assert recording_coordinator.calls == ["reload_summary"]

