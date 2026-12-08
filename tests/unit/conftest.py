"""Fixtures shared by the unit test package (Task 0.2.1).

The headless Flet fakes live in ``tests/fakes.py`` so the unit, integration, and
e2e suites can reuse them; this module only exposes them as fixtures. Task 1.2.1
adds the Settings module state, Logic double, and coordinator fixtures.
"""

from __future__ import annotations

import pytest

from core.app_coordinator import AppCoordinator
from modules.auth.auth_coordinator import AuthCoordinator
from modules.auth.auth_state import AuthState
from modules.settings.settings_coordinator import SettingsCoordinator
from modules.settings.settings_state import SettingsState
from tests.fakes import FakePage, StubAuthLogic, StubSettingsLogic


@pytest.fixture
def fake_page() -> FakePage:
    """A fresh fake Flet page."""
    return FakePage()


@pytest.fixture
def app_coordinator(fake_page: FakePage) -> AppCoordinator:
    """Root shell mounted on :class:`FakePage`."""
    return AppCoordinator(fake_page)


@pytest.fixture
def auth_state() -> AuthState:
    """Empty authentication state."""
    return AuthState(app_version="0.1.0")


@pytest.fixture
def stub_logic(auth_state: AuthState) -> StubAuthLogic:
    """Stub Logic layer sharing the fixture state."""
    return StubAuthLogic(auth_state)


@pytest.fixture
def auth_coordinator(
    app_coordinator: AppCoordinator,
    auth_state: AuthState,
    stub_logic: StubAuthLogic,
) -> AuthCoordinator:
    """Auth coordinator wired to the fake shell and the stub Logic."""
    return AuthCoordinator(app_coordinator, state=auth_state, logic=stub_logic)


@pytest.fixture
def settings_state() -> SettingsState:
    """Empty Settings state."""
    return SettingsState()


@pytest.fixture
def stub_settings_logic(settings_state: SettingsState) -> StubSettingsLogic:
    """Stub Settings Logic sharing the fixture state."""
    return StubSettingsLogic(settings_state)


@pytest.fixture
def settings_coordinator(
    app_coordinator: AppCoordinator,
    settings_state: SettingsState,
    stub_settings_logic: StubSettingsLogic,
) -> SettingsCoordinator:
    """Settings coordinator wired to the fake shell and the stub Logic."""
    return SettingsCoordinator(
        app_coordinator,
        state=settings_state,
        logic=stub_settings_logic,
    )
