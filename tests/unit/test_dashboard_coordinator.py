"""Unit tests for ``DashboardCoordinator`` (Task T3.1.1).

``RecordingPage`` schedules the short tasks synchronously (so the full
event -> Logic -> state -> repaint cycle runs headless) but only records the long
running ``_live_loop``; the loop itself is exercised explicitly with
``asyncio.run`` (``.cline/rules/02-architecture-mvvc.md``, ``03-flet-ui.md``).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest

from core import permissions, shell_state
from core.app_coordinator import AppCoordinator
from core.exceptions import DatabaseError
from modules.dashboard.dashboard_coordinator import (
    SUMMARY_FAILED_MESSAGE,
    DashboardCoordinator,
)
from modules.dashboard.dashboard_state import (
    WEIGHING_MENU_KEY,
    DashboardState,
)
from tests.fakes import RecordingPage, StubDashboardLogic


@dataclass
class FakeKeyEvent:
    """Stand-in for the Flet keyboard event object."""

    key: str | None = None


@pytest.fixture
def dashboard_page() -> RecordingPage:
    """A fake Flet page that records (but does not run) the live loop."""
    return RecordingPage()


@pytest.fixture
def app_coordinator(dashboard_page: RecordingPage) -> AppCoordinator:
    """Root shell mounted on :class:`RecordingPage`."""
    return AppCoordinator(dashboard_page)


@pytest.fixture
def dashboard_state() -> DashboardState:
    """Empty dashboard state."""
    return DashboardState()


@pytest.fixture
def stub_dashboard_logic(dashboard_state: DashboardState) -> StubDashboardLogic:
    """Stub Logic layer sharing the fixture state."""
    return StubDashboardLogic(dashboard_state)


@pytest.fixture
def coordinator(
    app_coordinator: AppCoordinator,
    dashboard_state: DashboardState,
    stub_dashboard_logic: StubDashboardLogic,
) -> DashboardCoordinator:
    """Coordinator wired to the fake shell and the stub Logic."""
    return DashboardCoordinator(
        app_coordinator,
        state=dashboard_state,
        logic=stub_dashboard_logic,
        live_interval_s=0,
        summary_refresh_every=2,
    )


def sign_in(app: AppCoordinator, role: str = permissions.ROLE_ADMIN) -> None:
    """Authenticate the fake shell with ``role``."""
    app.show_shell(full_name="Ferry", role=role, user_id=1)



# -----------------------------------------------------------------------------
# Lifecycle wiring
# -----------------------------------------------------------------------------
def test_start_registers_the_keyboard_and_close_hooks(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    dashboard_page: RecordingPage,
) -> None:
    coordinator.start()

    assert dashboard_page.on_keyboard_event == coordinator.handle_key
    coordinator.start_live_sync()
    assert coordinator.is_live_running is True

    app_coordinator.handle_close()

    assert coordinator.is_live_running is False


def test_start_makes_the_dashboard_the_landing_view(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    coordinator.start()

    sign_in(app_coordinator, permissions.ROLE_OPERATOR)

    assert coordinator.view.root is app_coordinator.shell_control.controls[3].content
    assert stub_dashboard_logic.refresh_calls == 1
    assert coordinator.state.greeting == "Selamat datang, Ferry"
    assert coordinator.state.role_label == "Operator"


def test_open_dashboard_schedules_the_live_sync_and_the_summary(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
    dashboard_page: RecordingPage,
) -> None:
    root = coordinator.open_dashboard()

    assert root is coordinator.view.root
    assert "_live_loop" in dashboard_page.tasks
    assert "perform_refresh" in dashboard_page.tasks
    assert stub_dashboard_logic.refresh_calls == 1
    assert coordinator.is_live_running is True
    assert coordinator.state.is_loading is False


def test_open_dashboard_mirrors_the_shell_weight_and_plugins(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    app_coordinator.set_weight(Decimal("12340.5"), stable=True)
    app_coordinator.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)

    coordinator.open_dashboard()

    state = coordinator.state
    assert state.weight_display == "12.340,50"
    assert state.weight_stable is True
    assert state.scale_status_display == "Indikator terhubung"
    assert state.summary.open_count == 2
    assert state.active_plugin_labels == "CCTV, RFID / ANPR"
    assert coordinator.view.tonnage_value.value == "12,34 ton"


def test_sync_live_repaints_only_when_the_reading_changed(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    dashboard_page: RecordingPage,
) -> None:
    coordinator.open_dashboard()
    before = dashboard_page.updates

    coordinator.sync_live()
    assert dashboard_page.updates == before

    app_coordinator.set_weight(Decimal("2500"), stable=True)
    coordinator.sync_live()

    assert dashboard_page.updates > before
    assert coordinator.view.weight_text.value == "2.500,00"


def test_start_live_sync_is_idempotent(
    coordinator: DashboardCoordinator,
    dashboard_page: RecordingPage,
) -> None:
    coordinator.start_live_sync()
    coordinator.start_live_sync()

    assert dashboard_page.tasks.count("_live_loop") == 1


# -----------------------------------------------------------------------------
# F2 quick action
# -----------------------------------------------------------------------------
def test_handle_key_consumes_f2(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    sign_in(app_coordinator)

    consumed = coordinator.handle_key(FakeKeyEvent(key="F2"))

    assert consumed is True
    assert stub_dashboard_logic.shortcut_keys == ["F2"]
    assert app_coordinator.state.active_menu == WEIGHING_MENU_KEY


def test_handle_key_ignores_other_keys(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    sign_in(app_coordinator)
    before = app_coordinator.state.active_menu

    assert coordinator.handle_key(FakeKeyEvent(key="F5")) is False
    assert app_coordinator.state.active_menu == before


def test_handle_key_without_event(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    sign_in(app_coordinator)

    assert coordinator.handle_key(None) is False
    assert stub_dashboard_logic.shortcut_keys == [None]


def test_handle_key_ignores_non_string_keys(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    sign_in(app_coordinator)

    assert coordinator.handle_key(FakeKeyEvent(key=None)) is False
    assert stub_dashboard_logic.shortcut_keys == [None]


def test_open_weighing_without_a_mapping_does_nothing(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in(app_coordinator)
    before = app_coordinator.state.active_menu
    monkeypatch.setattr(
        stub_dashboard_logic, "shortcut_target", lambda key: None
    )

    coordinator.open_weighing()

    assert app_coordinator.state.active_menu == before


# -----------------------------------------------------------------------------
# Summary refresh
# -----------------------------------------------------------------------------
def test_perform_refresh_publishes_the_logic_error(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    stub_dashboard_logic.refresh_error = DatabaseError("Koneksi terputus.")

    asyncio.run(coordinator.perform_refresh())

    assert coordinator.state.error_message == "Koneksi terputus."
    assert coordinator.state.is_loading is False


def test_perform_refresh_falls_back_for_unexpected_errors(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    stub_dashboard_logic.refresh_error = RuntimeError("boom")

    asyncio.run(coordinator.perform_refresh())

    assert coordinator.state.error_message == SUMMARY_FAILED_MESSAGE
    assert coordinator.state.is_loading is False


def test_perform_refresh_is_skipped_while_loading(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    coordinator.state.is_loading = True

    asyncio.run(coordinator.perform_refresh())

    assert stub_dashboard_logic.refresh_calls == 0


def test_reload_summary_schedules_a_refresh(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
    dashboard_page: RecordingPage,
) -> None:
    coordinator.reload_summary()

    assert dashboard_page.tasks == ["perform_refresh"]
    assert stub_dashboard_logic.refresh_calls == 1


def test_reload_summary_is_skipped_while_loading(
    coordinator: DashboardCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
    dashboard_page: RecordingPage,
) -> None:
    coordinator.state.is_loading = True

    coordinator.reload_summary()

    assert dashboard_page.tasks == []
    assert stub_dashboard_logic.refresh_calls == 0



# -----------------------------------------------------------------------------
# Live polling loop
# -----------------------------------------------------------------------------
def test_live_loop_exits_when_the_window_is_closing(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    coordinator.start_live_sync()
    app_coordinator.handle_close()

    asyncio.run(coordinator._live_loop())

    assert coordinator.is_live_running is False


def test_live_loop_mirrors_the_weight_and_refreshes_periodically(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_coordinator.set_weight(Decimal("900"), stable=True)
    calls: list[str] = []

    def refresh_once(day: Any = None) -> Any:
        calls.append("refresh")
        coordinator.stop_live_sync()
        return stub_dashboard_logic.summary

    monkeypatch.setattr(stub_dashboard_logic, "refresh", refresh_once)
    coordinator.start_live_sync()

    asyncio.run(coordinator._live_loop())

    assert calls == ["refresh"]
    assert coordinator.state.weight_kg == Decimal("900")
    assert coordinator.is_live_running is False


def test_live_loop_reports_cancellation(
    coordinator: DashboardCoordinator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def cancel(_delay: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", cancel)
    coordinator.start_live_sync()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(coordinator._live_loop())

    assert coordinator.is_live_running is False


def test_handle_close_is_idempotent(coordinator: DashboardCoordinator) -> None:
    coordinator.start_live_sync()

    coordinator.handle_close()
    coordinator.handle_close()

    assert coordinator.is_live_running is False



# -----------------------------------------------------------------------------
# Hosts without the optional page APIs
# -----------------------------------------------------------------------------
def test_open_weighing_opens_the_transaksi_menu(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    stub_dashboard_logic: StubDashboardLogic,
) -> None:
    sign_in(app_coordinator)

    coordinator.open_weighing()

    assert stub_dashboard_logic.shortcut_keys == ["F2"]
    assert app_coordinator.state.active_menu == WEIGHING_MENU_KEY


def test_start_live_sync_without_task_support_is_skipped(
    coordinator: DashboardCoordinator,
    dashboard_page: RecordingPage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dashboard_page, "run_task", None, raising=False)

    coordinator.start_live_sync()

    assert coordinator.is_live_running is False


def test_start_without_keyboard_support_still_registers_the_view(
    coordinator: DashboardCoordinator,
    app_coordinator: AppCoordinator,
    dashboard_page: RecordingPage,
) -> None:
    del dashboard_page.on_keyboard_event

    coordinator.start()
    sign_in(app_coordinator)

    assert not hasattr(dashboard_page, "on_keyboard_event")
    assert coordinator.view.root is not None

