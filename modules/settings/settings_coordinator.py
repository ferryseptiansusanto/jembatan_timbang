"""Coordinator wiring the Settings View, State, Logic, and the app shell.

Responsibilities (``.cline/rules/02-architecture-mvvc.md``):

* receive events from :class:`modules.settings.settings_view.SettingsView`,
* run the blocking Logic calls inside ``asyncio.to_thread`` so the Flet single
  thread never freezes (``03-flet-ui.md``),
* update :class:`modules.settings.settings_state.SettingsState` and repaint,
* own the two new ``File`` menu actions: ``Ganti Password`` and
  ``Export Backup Data`` (``20-1-app-blueprint.md``),
* drive the account editor (Task 5.6.1): hashing runs in a worker thread and the
  signed in account id/role travel with every save/toggle call so the last
  active Administrator can never be locked out.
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
from modules.settings.settings_logic import (
    BackupResult,
    ScaleConnection,
    SettingsLogic,
)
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
RESTART_FAILED_MESSAGE: Final = (
    "Pengaturan tersimpan, tetapi pembaca indikator gagal dimuat ulang. Periksa "
    "Port COM, Baudrate, dan kabel indikator lalu simpan kembali."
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
CAMERA_LOAD_FAILED_MESSAGE: Final = (
    "Daftar kamera gagal dimuat dari database. Periksa koneksi server."
)
CAMERA_SAVE_FAILED_MESSAGE: Final = (
    "Data kamera gagal disimpan. Periksa kembali kode, peran, dan sumber gambar."
)
CAMERA_DELETE_FAILED_MESSAGE: Final = (
    "Kamera gagal dihapus. Muat ulang daftar kamera lalu coba lagi."
)
CAMERA_TEST_FAILED_MESSAGE: Final = (
    "Uji koneksi kamera gagal dijalankan. Periksa sumber gambar dan jaringan."
)
USER_LOAD_FAILED_MESSAGE: Final = (
    "Daftar pengguna gagal dimuat dari database. Periksa koneksi server."
)
USER_SAVE_FAILED_MESSAGE: Final = (
    "Data pengguna gagal disimpan. Periksa username, password, dan PIN."
)
USER_TOGGLE_FAILED_MESSAGE: Final = (
    "Status akun gagal diubah. Muat ulang daftar pengguna lalu coba lagi."
)
USER_SELECT_REQUIRED_MESSAGE: Final = (
    "Pilih salah satu pengguna pada daftar terlebih dahulu."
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

    @property
    def current_role(self) -> str:
        """Role of the signed in account (``""`` before login)."""
        return str(getattr(self.app.state, "user_role", "") or "")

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
        try:
            await asyncio.to_thread(self.logic.load_cameras)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Daftar kamera gagal dimuat: %s", exc.__class__.__name__
            )
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat daftar kamera")
        try:
            await asyncio.to_thread(self.logic.load_users)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Daftar pengguna gagal dimuat: %s", exc.__class__.__name__
            )
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception(
                "Kesalahan tak terduga saat memuat daftar pengguna"
            )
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
        saved = False
        try:
            saved = bool(
                await asyncio.to_thread(
                    self.logic.save_settings, self.current_user_id
                )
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
        if saved:
            await self.apply_scale_connection()
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Camera per role editor (Task 5.5.2)
    # ------------------------------------------------------------------
    def load_cameras(self) -> None:
        """Reload the ``cameras`` table in a worker thread."""
        self._run_background(self.perform_load_cameras)

    async def perform_load_cameras(self) -> None:
        """Read every stored camera without blocking the Flet thread."""
        try:
            await asyncio.to_thread(self.logic.load_cameras)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Daftar kamera gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or CAMERA_LOAD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat daftar kamera")
            self.state.error_message = CAMERA_LOAD_FAILED_MESSAGE
        self._refresh_ui()

    def select_camera(self, camera_id: int) -> None:
        """Open one stored camera in the editor form."""
        if self.state.is_camera_busy:
            return
        try:
            self.logic.open_camera(camera_id)
        except ValueError:
            logger.warning("Kamera id=%s tidak ditemukan", camera_id)
            return
        self.state.clear_camera_messages()
        self._refresh_ui()

    def new_camera(self) -> None:
        """Reset the editor to a blank ``Kamera Baru`` form."""
        if self.state.is_camera_busy:
            return
        self.logic.new_camera()
        self.state.clear_camera_messages()
        self._refresh_ui()

    def update_camera_input(self, name: str, value: str | None) -> None:
        """Store one camera form edit (no database access)."""
        try:
            self.state.set_camera_input(name, value)
        except ValueError:
            logger.warning("Kolom kamera tidak dikenal: %s", name)
            return
        self._refresh_ui()

    def update_camera_flag(self, name: str, enabled: bool) -> None:
        """Store the ``enabled``/``preview`` switch of the camera editor."""
        try:
            self.state.set_camera_flag(name, enabled)
        except ValueError:
            logger.warning("Pilihan kamera tidak dikenal: %s", name)
            return
        self._refresh_ui()

    def save_camera(self) -> None:
        """Persist the camera form in a worker thread."""
        if self.state.is_camera_busy:
            return
        self.state.is_camera_busy = True
        self.state.clear_camera_messages()
        self._refresh_ui()
        self._run_background(self.perform_save_camera)

    async def perform_save_camera(self) -> None:
        """Run ``SettingsLogic.save_camera`` without blocking the UI."""
        saved = False
        try:
            saved = bool(
                await asyncio.to_thread(
                    self.logic.save_camera, self.current_user_id
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Kamera gagal disimpan: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or CAMERA_SAVE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan kamera")
            self.state.error_message = CAMERA_SAVE_FAILED_MESSAGE
        finally:
            self.state.is_camera_busy = False
        if saved:
            await self.perform_load_cameras()
            return
        self._refresh_ui()

    def delete_camera(self) -> None:
        """Delete the selected camera in a worker thread."""
        if self.state.is_camera_busy:
            return
        self.state.is_camera_busy = True
        self.state.clear_camera_messages()
        self._refresh_ui()
        self._run_background(self.perform_delete_camera)

    async def perform_delete_camera(self) -> None:
        """Run ``SettingsLogic.delete_camera`` without blocking the UI."""
        removed = False
        try:
            removed = bool(
                await asyncio.to_thread(
                    self.logic.delete_camera, self.current_user_id
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Kamera gagal dihapus: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or CAMERA_DELETE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menghapus kamera")
            self.state.error_message = CAMERA_DELETE_FAILED_MESSAGE
        finally:
            self.state.is_camera_busy = False
        if removed:
            await self.perform_load_cameras()
            return
        self._refresh_ui()

    def test_camera_connection(self) -> None:
        """Grab one frame from the camera in the form (``Uji Koneksi``)."""
        if self.state.is_camera_busy:
            return
        self.state.is_camera_busy = True
        self.state.clear_camera_messages()
        self._refresh_ui()
        self._run_background(self.perform_test_camera)

    async def perform_test_camera(self) -> None:
        """Await the asynchronous camera check and repaint the result."""
        try:
            await self.logic.test_camera_connection()
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Uji koneksi kamera gagal: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or CAMERA_TEST_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menguji kamera")
            self.state.error_message = CAMERA_TEST_FAILED_MESSAGE
        finally:
            self.state.is_camera_busy = False
        self._refresh_ui()

    # ------------------------------------------------------------------
    # User management (Task 5.6.1)
    # ------------------------------------------------------------------
    def load_users(self) -> None:
        """Reload the ``users`` table in a worker thread."""
        self._run_background(self.perform_load_users)

    async def perform_load_users(self) -> None:
        """Read every account without blocking the Flet thread."""
        try:
            await asyncio.to_thread(self.logic.load_users)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Daftar pengguna gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or USER_LOAD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception(
                "Kesalahan tak terduga saat memuat daftar pengguna"
            )
            self.state.error_message = USER_LOAD_FAILED_MESSAGE
        self._refresh_ui()

    def select_user(self, user_id: int) -> None:
        """Open one stored account in the editor form."""
        if self.state.is_user_busy:
            return
        try:
            self.logic.open_user(user_id)
        except ValueError:
            logger.warning("Pengguna id=%s tidak ditemukan", user_id)
            return
        self._refresh_ui()

    def new_user(self) -> None:
        """Reset the editor to a blank ``Pengguna Baru`` form."""
        if self.state.is_user_busy:
            return
        self.logic.new_user()
        self._refresh_ui()

    def update_user_input(self, name: str, value: str | None) -> None:
        """Store one user form edit (no database access)."""
        try:
            self.state.set_user_input(name, value)
        except ValueError:
            logger.warning("Kolom pengguna tidak dikenal: %s", name)
            return
        self._refresh_ui()

    def update_user_active(self, enabled: bool) -> None:
        """Store the ``Aktif`` switch of the user editor."""
        self.state.set_user_active(enabled)
        self._refresh_ui()

    def save_user(self) -> None:
        """Persist the user form in a worker thread."""
        if self.state.is_user_busy:
            return
        self.state.is_user_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        self._run_background(self.perform_save_user)

    async def perform_save_user(self) -> None:
        """Run ``SettingsLogic.save_user`` without blocking the UI."""
        saved = False
        try:
            saved = bool(
                await asyncio.to_thread(
                    self.logic.save_user,
                    self.current_user_id,
                    actor_role=self.current_role,
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Akun gagal disimpan: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or USER_SAVE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan akun")
            self.state.error_message = USER_SAVE_FAILED_MESSAGE
        finally:
            self.state.is_user_busy = False
        if saved:
            await self.perform_load_users()
            return
        self._refresh_ui()

    def toggle_user_active(self) -> None:
        """Activate/deactivate the selected account in a worker thread."""
        if self.state.is_user_busy:
            return
        if self.state.selected_user_id is None:
            self.state.error_message = USER_SELECT_REQUIRED_MESSAGE
            self._refresh_ui()
            return
        self.state.is_user_busy = True
        self.state.clear_messages()
        self._refresh_ui()
        self._run_background(self.perform_toggle_user)

    async def perform_toggle_user(self) -> None:
        """Run ``SettingsLogic.toggle_user_active`` off the UI thread."""
        toggled = False
        try:
            toggled = bool(
                await asyncio.to_thread(
                    self.logic.toggle_user_active,
                    self.state.selected_user_id,
                    actor_id=self.current_user_id,
                    actor_role=self.current_role,
                )
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Status akun gagal diubah: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or USER_TOGGLE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception(
                "Kesalahan tak terduga saat mengubah status akun"
            )
            self.state.error_message = USER_TOGGLE_FAILED_MESSAGE
        finally:
            self.state.is_user_busy = False
        if toggled:
            await self.perform_load_users()
            return
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Indicator reader (Port COM / Baudrate) bootstrap & live reload
    # ------------------------------------------------------------------
    def bootstrap_scale_reader(self) -> None:
        """Start the indicator reader with the stored port (``main.py``).

        The ``scale_configs`` row wins over ``.env``; ``SCALE_COM_PORT`` and
        ``SCALE_BAUDRATE`` stay the fallback when the table is still empty. A
        database failure must never block the start up, so it falls back to the
        environment values (``20-1-app-blueprint.md``).
        """
        connection = self._read_connection_safely()
        try:
            self.app.restart_scale_reader(connection)
        except ValueError as exc:
            logger.warning(
                "Konfigurasi indikator tersimpan tidak valid (%s); memakai .env",
                exc,
            )
            self.app.restart_scale_reader(None)

    async def apply_scale_connection(self) -> None:
        """Reload the indicator reader from the just saved row (no app restart).

        Called right after a successful ``save_settings()``: the previous port is
        closed and the polling task is replaced, so the header indicator shows
        the new Port COM/Baudrate immediately (``.cline/rules/03-flet-ui.md``).
        """
        try:
            connection = await asyncio.to_thread(self.logic.read_connection)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Port indikator tersimpan gagal dibaca: %s",
                exc.__class__.__name__,
            )
            self.state.error_message = str(exc) or RESTART_FAILED_MESSAGE
            return
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat membaca port indikator")
            self.state.error_message = RESTART_FAILED_MESSAGE
            return
        try:
            await self.app.apply_scale_config(connection)
        except (WeighbridgeError, ValueError):
            logger.warning("Pembaca indikator gagal dimuat ulang")
            self.state.error_message = RESTART_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat ulang indikator")
            self.state.error_message = RESTART_FAILED_MESSAGE

    def _read_connection_safely(self) -> ScaleConnection | None:
        """Read the stored port, falling back to ``.env`` instead of raising."""
        try:
            return self.logic.read_connection()
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Konfigurasi port indikator gagal dibaca (%s); memakai .env",
                exc.__class__.__name__,
            )
        except Exception:  # noqa: BLE001 - start up must never crash
            logger.exception("Kesalahan tak terduga saat membaca port indikator")
        return None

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



