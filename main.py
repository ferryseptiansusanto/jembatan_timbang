"""Application entry point: bootstrap the shell, scale reader, modules, and auth."""

from __future__ import annotations

import flet as ft

from core.app_coordinator import AppCoordinator
from modules.auth.auth_coordinator import AuthCoordinator
from modules.dashboard.dashboard_coordinator import DashboardCoordinator
from modules.history.history_coordinator import HistoryCoordinator
from modules.master_data.master_coordinator import MasterDataCoordinator
from modules.settings.settings_coordinator import SettingsCoordinator
from modules.weighing.weighing_coordinator import WeighingCoordinator


def main(page: ft.Page) -> None:
    """Start the weighbridge desktop application on ``page``."""
    app = AppCoordinator(page)
    if not app.guard_schema_revision():
        return
    settings = SettingsCoordinator(app)
    settings.start()
    settings.bootstrap_scale_reader()
    MasterDataCoordinator(app).start()
    WeighingCoordinator(app).start()
    HistoryCoordinator(app).start()
    DashboardCoordinator(app).start()
    AuthCoordinator(app).start()


if __name__ == "__main__":
    ft.run(main)
