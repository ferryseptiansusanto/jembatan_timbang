"""Unit tests for the ``main.py`` entry point (Task 0.2.1).

The entry point must stay tiny, call ``ft.run(main)``, and wire the root shell to
the settings, master data, weighing, history, dashboard, and authentication
coordinators (Task T3.2.1 added the weighing module, Task T5.1.1 the reporting
module, so the line budget grew to 30 lines). The indicator reader is now started
by ``SettingsCoordinator.bootstrap_scale_reader()`` so the saved ``scale_configs``
Port COM wins over the ``.env`` bootstrap values.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import pytest

import main as main_module

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAIN_FILE = PROJECT_ROOT / "main.py"
MAX_MAIN_LINES = 34


def test_main_file_exists() -> None:
    assert MAIN_FILE.is_file()


def test_main_stays_compact() -> None:
    lines = MAIN_FILE.read_text(encoding="utf-8").splitlines()

    assert len(lines) <= MAX_MAIN_LINES, f"main.py memiliki {len(lines)} baris"


def test_main_uses_ft_run_and_not_ft_app() -> None:
    source = MAIN_FILE.read_text(encoding="utf-8")

    assert "ft.run(main)" in source
    assert "ft.app(" not in source
    assert "__main__" in source


def test_main_signature_accepts_a_page() -> None:
    signature = inspect.signature(main_module.main)

    assert list(signature.parameters) == ["page"]
    assert signature.return_annotation in {None, "None"}


def test_main_exposes_the_bootstrap_function() -> None:
    module_members = vars(main_module)

    assert "AppCoordinator" in module_members
    assert "AuthCoordinator" in module_members
    assert "DashboardCoordinator" in module_members
    assert "HistoryCoordinator" in module_members
    assert "MasterDataCoordinator" in module_members
    assert "SettingsCoordinator" in module_members
    assert "WeighingCoordinator" in module_members
    assert callable(module_members["main"])


def test_main_wires_the_root_settings_master_weighing_history_dashboard_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Any]] = []

    class FakeAppCoordinator:
        def __init__(self, page: Any) -> None:
            calls.append(("app", page))

        def guard_schema_revision(self) -> bool:
            calls.append(("schema_guard", None))
            return True

    class FakeAuthCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("auth", app))

        def start(self) -> None:
            calls.append(("auth_start", None))

    class FakeSettingsCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("settings", app))

        def start(self) -> None:
            calls.append(("settings_start", None))

        def bootstrap_scale_reader(self) -> None:
            calls.append(("settings_scale_reader", None))

    class FakeMasterDataCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("master_data", app))

        def start(self) -> None:
            calls.append(("master_data_start", None))

    class FakeDashboardCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("dashboard", app))

        def start(self) -> None:
            calls.append(("dashboard_start", None))

    class FakeWeighingCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("weighing", app))

        def start(self) -> None:
            calls.append(("weighing_start", None))

    class FakeHistoryCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append(("history", app))

        def start(self) -> None:
            calls.append(("history_start", None))

    monkeypatch.setattr(main_module, "AppCoordinator", FakeAppCoordinator)
    monkeypatch.setattr(main_module, "AuthCoordinator", FakeAuthCoordinator)
    monkeypatch.setattr(main_module, "SettingsCoordinator", FakeSettingsCoordinator)
    monkeypatch.setattr(
        main_module, "MasterDataCoordinator", FakeMasterDataCoordinator
    )
    monkeypatch.setattr(
        main_module, "DashboardCoordinator", FakeDashboardCoordinator
    )
    monkeypatch.setattr(main_module, "WeighingCoordinator", FakeWeighingCoordinator)
    monkeypatch.setattr(main_module, "HistoryCoordinator", FakeHistoryCoordinator)
    page = object()

    main_module.main(page)

    assert calls[0] == ("app", page)
    assert calls[1] == ("schema_guard", None)
    assert isinstance(calls[2][1], FakeAppCoordinator)
    assert calls[3] == ("settings_start", None)
    assert calls[4] == ("settings_scale_reader", None)
    assert isinstance(calls[5][1], FakeAppCoordinator)
    assert calls[6] == ("master_data_start", None)
    assert isinstance(calls[7][1], FakeAppCoordinator)
    assert calls[8] == ("weighing_start", None)
    assert isinstance(calls[9][1], FakeAppCoordinator)
    assert calls[10] == ("history_start", None)
    assert isinstance(calls[11][1], FakeAppCoordinator)
    assert calls[12] == ("dashboard_start", None)
    assert isinstance(calls[13][1], FakeAppCoordinator)
    assert calls[14] == ("auth_start", None)


def test_main_stops_when_the_schema_guard_rejects_the_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stale database schema must block every coordinator from starting."""
    calls: list[str] = []

    class FakeAppCoordinator:
        def __init__(self, page: Any) -> None:
            calls.append("app")

        def guard_schema_revision(self) -> bool:
            calls.append("schema_guard")
            return False

    class NeverUsedCoordinator:
        def __init__(self, app: Any) -> None:
            calls.append("coordinator")

        def start(self) -> None:
            calls.append("start")

        def bootstrap_scale_reader(self) -> None:
            calls.append("scale_reader")

    monkeypatch.setattr(main_module, "AppCoordinator", FakeAppCoordinator)
    for name in (
        "AuthCoordinator",
        "DashboardCoordinator",
        "HistoryCoordinator",
        "MasterDataCoordinator",
        "SettingsCoordinator",
        "WeighingCoordinator",
    ):
        monkeypatch.setattr(main_module, name, NeverUsedCoordinator)

    main_module.main(object())

    assert calls == ["app", "schema_guard"]


def test_main_registers_the_history_coordinator_before_the_dashboard() -> None:
    """The Laporan menu view must exist before the dashboard shortcuts it."""
    source = MAIN_FILE.read_text(encoding="utf-8")

    assert source.index("HistoryCoordinator(app).start()") < source.index(
        "DashboardCoordinator(app).start()"
    )


def test_main_registers_the_dashboard_before_the_auth_coordinator() -> None:
    source = MAIN_FILE.read_text(encoding="utf-8")

    assert source.index("DashboardCoordinator(app).start()") < source.index(
        "AuthCoordinator(app).start()"
    )


def test_main_registers_the_weighing_coordinator_before_the_dashboard() -> None:
    """The weighing menu view must exist before the dashboard shortcuts it."""
    source = MAIN_FILE.read_text(encoding="utf-8")

    assert source.index("WeighingCoordinator(app).start()") < source.index(
        "DashboardCoordinator(app).start()"
    )
