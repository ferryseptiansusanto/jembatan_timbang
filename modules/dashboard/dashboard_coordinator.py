"""Coordinator wiring the Welcome Dashboard View, State, Logic, and the shell.

Responsibilities (``.cline/rules/02-architecture-mvvc.md``):

* register :meth:`DashboardCoordinator.open_dashboard` as the landing view the
  shell renders right after a successful login (``20-1-app-blueprint.md``),
* mirror the live weight, stability, and connection status of the shell state
  onto :class:`modules.dashboard.dashboard_state.DashboardState`,
* run the blocking daily aggregation inside ``asyncio.to_thread`` so the Flet
  single thread never freezes (``03-flet-ui.md``),
* own the ``F2`` quick action that jumps to the ``Transaksi`` menu,
* stop the refresh task when the window closes.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Final

import flet as ft

from core.app_coordinator import AppCoordinator
from core.exceptions import WeighbridgeError
from modules.dashboard.dashboard_logic import DashboardLogic
from modules.dashboard.dashboard_state import (
    SHORTCUT_OPEN_WEIGHING,
    DashboardState,
)
from modules.dashboard.dashboard_view import DashboardView

logger = logging.getLogger(__name__)

__all__ = ["DashboardCoordinator"]

SUMMARY_FAILED_MESSAGE: Final = (
    "Gagal memuat ringkasan penimbangan hari ini. Periksa koneksi server."
)
LIVE_INTERVAL_S: Final = 0.25
SUMMARY_REFRESH_EVERY_POLLS: Final = 120


class DashboardCoordinator:
    """Drives the Welcome Dashboard and the ``F2`` quick action."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: DashboardState | None = None,
        logic: DashboardLogic | None = None,
        live_interval_s: float = LIVE_INTERVAL_S,
        summary_refresh_every: int = SUMMARY_REFRESH_EVERY_POLLS,
    ) -> None:
        self.app = app
        self.state = state if state is not None else DashboardState()
        self.logic = logic if logic is not None else DashboardLogic(self.state)
        self.view = DashboardView(self.state, self)
        self.live_interval_s = live_interval_s
        self.summary_refresh_every = max(1, summary_refresh_every)
        self._live_running = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Register the landing view, the ``F2`` handler, and the shutdown hook."""
        self.app.set_home_view(self.open_dashboard)
        self._bind_keyboard_handler()
        self.app.add_close_handler(self.handle_close)

    @property
    def is_live_running(self) -> bool:
        """``True`` while the refresh task is scheduled."""
        return self._live_running

    # ------------------------------------------------------------------
    # Landing view
    # ------------------------------------------------------------------
    def open_dashboard(self) -> ft.Control:
        """Build the dashboard panel and load the daily summary in the background."""
        self.sync_session()
        self.sync_live()
        root = self.view.build_panel()
        self.start_live_sync()
        self._run_background(self.perform_refresh)
        return root

    def sync_session(self) -> None:
        """Copy the signed in operator and role from the shell state."""
        shell = self.app.state
        self.state.sync_session(shell.user_full_name, shell.role_label)

    def sync_live(self) -> None:
        """Mirror the live scale snapshot and repaint only when it changed."""
        shell = self.app.state
        before = self.state.signature()
        self.state.apply_scale(
            shell.weight_kg,
            stable=shell.weight_stable,
            status=shell.scale_status,
        )
        if self.state.signature() == before:
            return
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Daily summary
    # ------------------------------------------------------------------
    def reload_summary(self) -> None:
        """Reload the counters (``Muat Ulang`` / periodic refresh)."""
        if self.state.is_loading:
            return
        self._run_background(self.perform_refresh)

    async def perform_refresh(self) -> None:
        """Aggregate today's tickets without blocking the UI thread."""
        if self.state.is_loading:
            return
        self.state.is_loading = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.refresh)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Ringkasan dashboard gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or SUMMARY_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat ringkasan")
            self.state.error_message = SUMMARY_FAILED_MESSAGE
        finally:
            self.state.is_loading = False
        self._refresh_ui()

    # ------------------------------------------------------------------
    # F2 quick action
    # ------------------------------------------------------------------
    def open_weighing(self) -> None:
        """Open the ``Transaksi`` menu (``F2``)."""
        menu_key = self.logic.shortcut_target(SHORTCUT_OPEN_WEIGHING)
        if menu_key is None:  # pragma: no cover - defensive
            logger.warning("Pintasan %s belum dipetakan", SHORTCUT_OPEN_WEIGHING)
            return
        self.app.open_menu(menu_key)

    def handle_key(self, event: object | None = None) -> bool:
        """Handle ``page.on_keyboard_event``; ``True`` when the key was consumed."""
        key = getattr(event, "key", None)
        menu_key = self.logic.shortcut_target(key if isinstance(key, str) else None)
        if menu_key is None:
            return False
        self.app.open_menu(menu_key)
        return True

    # ------------------------------------------------------------------
    # Live refresh task
    # ------------------------------------------------------------------
    def start_live_sync(self) -> None:
        """Schedule the polling task that keeps the dashboard current."""
        if self._live_running:
            return
        run_task = getattr(self.app.page, "run_task", None)
        if not callable(run_task):
            logger.warning(
                "page.run_task tidak tersedia; sinkronisasi dashboard dilewati"
            )
            return
        self._live_running = True
        run_task(self._live_loop)

    def stop_live_sync(self) -> None:
        """Stop the polling task (idempotent)."""
        self._live_running = False

    async def _live_loop(self) -> None:
        """Mirror the weight often and refresh the counters every N polls."""
        polls = 0
        try:
            while self._live_running and not self.app.is_closing:
                self.sync_live()
                polls += 1
                if polls % self.summary_refresh_every == 0:
                    await self.perform_refresh()
                await asyncio.sleep(self.live_interval_s)
        except asyncio.CancelledError:
            logger.info("Task sinkronisasi dashboard dibatalkan")
            raise
        finally:
            self._live_running = False

    def handle_close(self) -> None:
        """Stop the polling task when the window closes."""
        self.stop_live_sync()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _bind_keyboard_handler(self) -> None:
        """Attach :meth:`handle_key` to ``page.on_keyboard_event`` when present."""
        page = self.app.page
        if not hasattr(page, "on_keyboard_event"):
            logger.debug("Halaman tanpa on_keyboard_event; F2 lewat tombol saja")
            return
        page.on_keyboard_event = self.handle_key

    def _refresh_ui(self) -> None:
        """Repaint the dashboard panel when it is already mounted."""
        if self.view.root is None:
            return
        self.view.refresh()
        self.app.page.update()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule ``handler`` on the Flet task runner (or run it directly)."""
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(handler)
            return
        asyncio.run(handler())  # pragma: no cover - host without task support
