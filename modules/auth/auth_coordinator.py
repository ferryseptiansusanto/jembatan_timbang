"""Coordinator wiring the auth View, State, Logic, and the application shell.

Responsibilities (``.cline/rules/02-architecture-mvvc.md``):

* receive events from :class:`modules.auth.auth_view.AuthView`,
* run the blocking Logic calls inside ``asyncio.to_thread`` so the Flet single
  thread never freezes (``03-flet-ui.md``),
* update :class:`modules.auth.auth_state.AuthState`,
* repaint the view and hand the authenticated session to
  :class:`core.app_coordinator.AppCoordinator`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Final

from core.app_coordinator import (
    FILE_ACTION_EXIT,
    FILE_ACTION_LOCK,
    FILE_ACTION_LOGOUT,
    AppCoordinator,
)
from core.config import get_settings
from core.exceptions import WeighbridgeError
from modules.auth.auth_logic import AuthLogic
from modules.auth.auth_state import AuthState, OperatorOption
from modules.auth.auth_view import AuthView

logger = logging.getLogger(__name__)

__all__ = ["AuthCoordinator"]

LOGIN_FAILED_MESSAGE: Final = "Login gagal. Silakan coba lagi."
LOAD_FAILED_MESSAGE: Final = "Gagal memuat daftar operator dari database."
UNEXPECTED_ERROR: Final = "Terjadi kesalahan tak terduga saat memproses login."
NOT_AUTHENTICATED_TITLE: Final = "Belum ada sesi"
NOT_AUTHENTICATED_MESSAGE: Final = "Silakan login terlebih dahulu."


class AuthCoordinator:
    """Drives the login and lock screens of the authentication module."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: AuthState | None = None,
        logic: AuthLogic | None = None,
    ) -> None:
        self.app = app
        self.state = state if state is not None else AuthState()
        self.logic = logic if logic is not None else AuthLogic(self.state)
        self.view = AuthView(self.state, self)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Show the login screen and load the operator directory."""
        if not self.state.app_version:
            self.state.app_version = (
                self.app.state.app_version or get_settings().app_version
            )
        self.app.set_menu_handler(self.handle_menu_selected)
        self.app.set_file_action_handler(self.handle_file_action)
        self.app.add_close_handler(self.handle_close)
        self.app.show_login(self.view.build_login_screen())
        self._run_background(self.load_operators)

    async def load_operators(self) -> None:
        """Load the quick selection list in a worker thread."""
        try:
            await asyncio.to_thread(self.logic.load_operator_options)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Daftar operator gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or LOAD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat daftar operator")
            self.state.error_message = LOAD_FAILED_MESSAGE
        self._refresh_ui()

    # ------------------------------------------------------------------
    # View events
    # ------------------------------------------------------------------
    def select_operator(self, user_id: int) -> None:
        """Handle a click on one of the quick operator tiles."""
        self.state.select_operator(user_id)
        self._refresh_ui()

    def update_password(self, value: str | None) -> None:
        """Handle a password edit (the value is never logged)."""
        self.state.update_password(value)
        self._refresh_ui()

    def submit_login(self, password: str | None = None) -> None:
        """Handle the submit button or the Enter key in the password field."""
        if self.state.is_authenticating:
            return
        if password is not None:
            self.state.update_password(password)
        self.state.error_message = ""
        self.state.is_authenticating = True
        self._refresh_ui()
        self._run_background(self.perform_login)

    async def perform_login(self) -> None:
        """Verify the credentials in a worker thread and open the shell."""
        state = self.state
        operator_id = state.selected_operator_id
        secret = state.password_input
        try:
            account = await asyncio.to_thread(
                self.logic.authenticate, operator_id, secret
            )
        except (ValueError, WeighbridgeError) as exc:
            logger.info("Login ditolak: %s", exc.__class__.__name__)
            state.is_authenticating = False
            state.register_failure(str(exc) or LOGIN_FAILED_MESSAGE)
            self._refresh_ui()
            return
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memverifikasi login")
            state.is_authenticating = False
            state.register_failure(UNEXPECTED_ERROR)
            self._refresh_ui()
            return
        self._on_authenticated(account)

    # ------------------------------------------------------------------
    # File menu actions
    # ------------------------------------------------------------------
    def lock(self) -> None:
        """Lock the screen while keeping the serial port open (shift change)."""
        if not self.state.is_authenticated:
            self.app.show_message(
                NOT_AUTHENTICATED_TITLE, NOT_AUTHENTICATED_MESSAGE
            )
            return
        user_id = self.state.current_user_id
        self.state.lock()
        self.app.show_login(self.view.build_lock_screen())
        self._run_background(partial(self._audit_lock, user_id))

    def logout(self) -> None:
        """Sign the operator out and return to the login screen."""
        user_id = self.state.current_user_id if self.state.is_authenticated else None
        self.state.sign_out()
        self.app.show_login(self.view.build_login_screen())
        if user_id is not None:
            self._run_background(partial(self._audit_logout, user_id))

    def handle_menu_selected(self, menu_key: str) -> None:
        """Forward a main menu selection to the shell."""
        self.app.open_menu(menu_key)

    def handle_file_action(self, action: str) -> None:
        """Forward one ``File`` menu action."""
        if action == FILE_ACTION_LOCK:
            self.lock()
            return
        if action == FILE_ACTION_LOGOUT:
            self.logout()
            return
        if action == FILE_ACTION_EXIT:
            self.app.confirm_and_close()
            return
        logger.warning("Aksi menu File tidak dikenal: %s", action)

    def handle_close(self) -> None:
        """Wipe credentials when the window is closing."""
        self.state.clear_password()
        logger.info("Sesi autentikasi dibersihkan saat aplikasi ditutup")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _on_authenticated(self, account: OperatorOption) -> None:
        """Store the session and mount the authenticated shell."""
        self.state.sign_in(
            user_id=account.user_id,
            username=account.username,
            full_name=account.full_name,
            role=account.role,
        )
        self.app.show_shell(
            full_name=account.full_name,
            role=account.role,
            user_id=account.user_id,
        )
        self.view.refresh()
        logger.info(
            "Operator id=%s login sebagai %s", account.user_id, account.role
        )

    async def _audit_lock(self, user_id: int | None) -> None:
        """Record the lock event without blocking the UI thread."""
        await self._audit(self.logic.record_lock, user_id, "LOCK_SCREEN")

    async def _audit_logout(self, user_id: int | None) -> None:
        """Record the logout event without blocking the UI thread."""
        await self._audit(self.logic.record_logout, user_id, "LOGOUT")

    async def _audit(
        self,
        recorder: Callable[[int | None], None],
        user_id: int | None,
        action: str,
    ) -> None:
        """Run an audit writer in a worker thread."""
        try:
            await asyncio.to_thread(recorder, user_id)
        except Exception:  # noqa: BLE001 - audit failures stay non blocking
            logger.exception("Audit '%s' gagal dicatat", action)

    def _refresh_ui(self) -> None:
        """Repaint the auth view and the shell header."""
        self.view.refresh()
        self.app.refresh()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule ``handler`` on the Flet task runner (or run it directly)."""
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(handler)
            return
        asyncio.run(handler())  # pragma: no cover - host without task support

