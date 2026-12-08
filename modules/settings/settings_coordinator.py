"""Coordinator wiring the Settings View, State, Logic, and the app shell.

Responsibilities (``.cline/rules/02-architecture-mvvc.md``):

* receive events from :class:`modules.settings.settings_view.SettingsView`,
* run the blocking Logic calls inside ``asyncio.to_thread`` so the Flet single
  thread never freezes (``03-flet-ui.md``),
* update :class:`modules.settings.settings_state.SettingsState` and repaint,
* own the two new ``File`` menu actions: ``Ganti Password`` and
  ``Export Backup Data`` (``20-1-app-blueprint.md``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Final

import flet as ft

from core import permissions
from core.app_coordinator import (
    FILE_ACTION_CHANGE_PASSWORD,
    FILE_ACTION_EXPORT_BACKUP,
    LOCKED_MENU_MESSAGE,
    LOCKED_MENU_TITLE,
    AppCoordinator,
)
from core.exceptions import BackupError, WeighbridgeError
from modules.settings.settings_logic import BackupResult, SettingsLogic
from modules.settings.settings_state import SettingsState
from modules.settings.settings_view import SettingsView

logger = logging.getLogger(__name__)

__all__ = ["SettingsCoordinator"]

LOAD_FAILED_MESSAGE: Final = (
    "Gagal memuat konfigurasi timbangan dari database. Periksa koneksi server."
)
SAVE_FAILED_MESSAGE: Final = (
    "Pengaturan timbangan gagal disimpan. Periksa kembali data yang dimasukkan."
)
BACKUP_FAILED_MESSAGE: Final = (
    "Backup data gagal dibuat. Periksa folder tujuan backup dan izin aksesnya."
)
BACKUP_SUCCESS_TITLE: Final = "Backup Data"
PASSWORD_FAILED_MESSAGE: Final = "Password gagal diganti. Silakan coba lagi."
PASSWORD_SUCCESS_TITLE: Final = "Ganti Password"
PASSWORD_SUCCESS_MESSAGE: Final = (
    "Password berhasil diganti. Gunakan password baru pada login berikutnya."
)
NOT_LOGGED_IN_TITLE: Final = "Belum ada sesi"
NOT_LOGGED_IN_MESSAGE: Final = (
    "Silakan login terlebih dahulu untuk membuka menu ini."
)


class SettingsCoordinator:
    """Drives the Settings screen and the File menu account actions."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: SettingsState | None = None,
        logic: SettingsLogic | None = None,
    ) -> None:
        self.app = app
        self.state = state if state is not None else SettingsState()
        self.logic = logic if logic is not None else SettingsLogic(self.state)
        self.view = SettingsView(self.state, self)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Register the Settings menu renderer and the File menu actions."""
        self.app.register_menu_view(
            permissions.MENU_SETTINGS, self.open_settings
        )
        self.app.add_file_action_handler(self.handle_file_action)
        self.app.add_close_handler(self.handle_close)

    @property
    def current_user_id(self) -> int | None:
        """Id of the signed in account (``None`` before login)."""
        return self.app.state.user_id

    # ------------------------------------------------------------------
    # Settings screen
    # ------------------------------------------------------------------
    def open_settings(self) -> ft.Control:
        """Build (or rebuild) the panel and load the stored configuration."""
        if not self.app.state.can_open(permissions.MENU_SETTINGS):
            self.app.show_message(LOCKED_MENU_TITLE, LOCKED_MENU_MESSAGE)
            return ft.Container(expand=True)
        root = self.view.build_panel()
        self._run_background(self.load_settings)
        return root

    async def load_settings(self) -> None:
        """Load ``scale_configs`` in a worker thread."""
        if self.state.is_loading:
            return
        self.state.is_loading = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.load_config)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Konfigurasi timbangan gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or LOAD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat konfigurasi")
            self.state.error_message = LOAD_FAILED_MESSAGE
        finally:
            self.state.is_loading = False
        self._refresh_ui()

    def reload_settings(self) -> None:
        """Reload the stored configuration (``Muat Ulang``)."""
        if self.state.is_busy:
            return
        self._run_background(self.load_settings)

    # ------------------------------------------------------------------
    # Form events
    # ------------------------------------------------------------------
    def update_input(self, name: str, value: str | None) -> None:
        """Store one form edit and re-run the read-only summary."""
        try:
            self.state.set_input(name, value)
        except ValueError:
            logger.warning("Kolom pengaturan tidak dikenal: %s", name)
            return
        self.logic.preview_thresholds()
        self._refresh_ui()

    def update_toggle(self, name: str, enabled: bool) -> None:
        """Store one hardware plugin switch (Task T4.1.1) and repaint."""
        try:
            self.state.set_toggle(name, enabled)
        except ValueError:
            logger.warning("Plugin pengaturan tidak dikenal: %s", name)
            return
        self._refresh_ui()

    def save_settings(self) -> None:
        """Validate and persist the form in a worker thread."""
        if self.state.is_busy:
            return
        self.state.is_saving = True
        self.state.clear_messages()
        self._refresh_ui()
        self._run_background(self.perform_save)

    async def perform_save(self) -> None:
        """Run ``SettingsLogic.save_settings`` without blocking the UI."""
        try:
            await asyncio.to_thread(
                self.logic.save_settings, self.current_user_id
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Pengaturan gagal disimpan: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or SAVE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan pengaturan")
            self.state.error_message = SAVE_FAILED_MESSAGE
        finally:
            self.state.is_saving = False
        self._refresh_ui()

    # ------------------------------------------------------------------
    # File > Export Backup Data
    # ------------------------------------------------------------------
    def export_backup(self) -> None:
        """Run the one click backup export in a worker thread."""
        if self.state.is_backing_up:
            return
        self.state.is_backing_up = True
        self.state.clear_messages()
        self._refresh_ui()
        self._run_background(self.perform_backup)

    async def perform_backup(self) -> None:
        """Write the JSON backup and report the resulting file name."""
        result: BackupResult | None = None
        try:
            result = await asyncio.to_thread(
                self.logic.export_backup,
                None,
                user_id=self.current_user_id,
            )
        except BackupError as exc:
            logger.warning("Berkas backup gagal dibuat: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or BACKUP_FAILED_MESSAGE
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Backup data gagal: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or BACKUP_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat membuat backup")
            self.state.error_message = BACKUP_FAILED_MESSAGE
        finally:
            self.state.is_backing_up = False
        if result is not None:
            self.app.show_message(
                BACKUP_SUCCESS_TITLE,
                f"Backup data berhasil dibuat:\n{result.path}",
            )
        self._refresh_ui()

    # ------------------------------------------------------------------
    # File > Ganti Password
    # ------------------------------------------------------------------
    def open_change_password(self) -> None:
        """Open the ``Ganti Password`` dialog for the signed in account."""
        if self.current_user_id is None:
            self.app.show_message(NOT_LOGGED_IN_TITLE, NOT_LOGGED_IN_MESSAGE)
            return
        self.state.open_password_dialog()
        self.app.page.show_dialog(self.view.build_password_dialog())

    def cancel_change_password(self) -> None:
        """Close the dialog and wipe every typed secret."""
        self.state.close_password_dialog()
        self._close_password_dialog()

    def update_password_input(self, name: str, value: str | None) -> None:
        """Store one password dialog edit."""
        try:
            self.state.set_password_input(name, value)
        except ValueError:
            logger.warning("Kolom password tidak dikenal: %s", name)
            return
        self._refresh_dialog()

    def submit_change_password(self) -> None:
        """Validate the dialog in a worker thread."""
        if self.state.is_changing_password:
            return
        self.state.is_changing_password = True
        self.state.clear_password_messages()
        self._refresh_dialog()
        self._run_background(self.perform_change_password)

    async def perform_change_password(self) -> None:
        """Run ``SettingsLogic.change_password`` without blocking the UI."""
        state = self.state
        try:
            changed = await asyncio.to_thread(
                self.logic.change_password,
                self.current_user_id,
                state.current_password_input,
                state.new_password_input,
                state.confirm_password_input,
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Ganti password gagal: %s", exc.__class__.__name__)
            changed = False
            state.password_error_message = str(exc) or PASSWORD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat mengganti password")
            changed = False
            state.password_error_message = PASSWORD_FAILED_MESSAGE
        state.is_changing_password = False
        self._refresh_dialog()
        if changed:
            self.app.show_message(PASSWORD_SUCCESS_TITLE, PASSWORD_SUCCESS_MESSAGE)

    # ------------------------------------------------------------------
    # File action dispatch
    # ------------------------------------------------------------------
    def handle_file_action(self, action: str) -> bool:
        """Handle the File actions owned by this module; ``True`` when handled."""
        if action == FILE_ACTION_CHANGE_PASSWORD:
            self.open_change_password()
            return True
        if action == FILE_ACTION_EXPORT_BACKUP:
            self.export_backup()
            return True
        return False

    def handle_close(self) -> None:
        """Wipe every typed secret when the window is closing."""
        self.state.clear_password_secrets()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _refresh_ui(self) -> None:
        """Repaint the Settings panel."""
        self.view.refresh()
        self.app.page.update()

    def _refresh_dialog(self) -> None:
        """Repaint the password dialog when it is open."""
        if not self.state.is_password_dialog_open:
            return
        self.view.refresh_password_dialog()
        self.app.page.update()

    def _close_password_dialog(self) -> None:
        """Pop the password dialog from the page when the host supports it."""
        pop_dialog = getattr(self.app.page, "pop_dialog", None)
        if callable(pop_dialog):
            pop_dialog()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule ``handler`` on the Flet task runner (or run it directly)."""
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(handler)
            return
        asyncio.run(handler())  # pragma: no cover - host without task support



