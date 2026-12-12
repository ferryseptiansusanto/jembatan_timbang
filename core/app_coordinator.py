"""Root coordinator owning the application shell.

Responsibilities (``.cline/rules/02-architecture-mvvc.md``,
``20-1-app-blueprint.md``):

* paint the header with the mini weight indicator and the current operator,
* paint the five main menus (``File``, ``Master Data``, ``Transaksi``,
  ``Laporan``, ``Settings``) and keep ``Settings`` locked for ``OPERATOR``,
* swap the content area between the login screen and the menu shell,
* expose hooks for the ``modules`` coordinators (menu selection, per-menu view
  renderers, File actions) and shut background resources down cleanly when the
  window closes.

This module deliberately imports neither ``modules.*`` nor ``sqlalchemy``: the
authentication coordinator drives it through :meth:`AppCoordinator.show_login`
and :meth:`AppCoordinator.show_shell`, which keeps the dependency direction
``modules -> core`` only.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from decimal import Decimal
from functools import partial
from typing import Final

import flet as ft

from core import database as database_impl
from core import permissions, shell_state, theme
from core.config import get_settings
from core.exceptions import WeighbridgeError
from core.shell_state import MenuEntry, ShellState
from hardware.serial_reader import ScaleReader, ScaleReaderConfig, ScaleReading

logger = logging.getLogger(__name__)

SCHEMA_GUARD_TITLE: Final = "Skema Database Tidak Sesuai"

__all__ = [
    "FILE_ACTION_CHANGE_PASSWORD",
    "FILE_ACTION_EXIT",
    "FILE_ACTION_EXPORT_BACKUP",
    "FILE_ACTION_LOCK",
    "FILE_ACTION_LOGOUT",
    "AppCoordinator",
]

FILE_ACTION_CHANGE_PASSWORD: Final = "change_password"
FILE_ACTION_EXPORT_BACKUP: Final = "export_backup"
FILE_ACTION_LOCK: Final = "lock"
FILE_ACTION_LOGOUT: Final = "logout"
FILE_ACTION_EXIT: Final = "exit"

CLOSE_EVENT_DATA: Final = "close"
LOCKED_MENU_TOOLTIP: Final = "Hanya Admin/Supervisor yang dapat membuka menu ini."
LOCKED_MENU_TITLE: Final = "Akses ditolak"
LOCKED_MENU_MESSAGE: Final = (
    "Menu Settings hanya dapat dibuka oleh Admin atau Supervisor."
)
PLACEHOLDER_NOTE: Final = "Modul ini dilengkapi pada fase pengembangan berikutnya."
NO_OPERATOR_TEXT: Final = "Belum ada operator aktif"



class AppCoordinator:
    """Owns the application shell and the five main menus."""

    def __init__(self, page: ft.Page, *, app_version: str = "") -> None:
        self.page = page
        self.state = ShellState(app_version=app_version or get_settings().app_version)
        theme.configure_page(page)

        self._weight_value = ft.Text(
            self.state.weight_display,
            size=theme.FONT_SIZE_HEADLINE,
            weight=ft.FontWeight.BOLD,
        )
        self._weight_status = ft.Text(
            self.state.scale_status_label,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._user_text = ft.Text(
            NO_OPERATOR_TEXT,
            size=theme.FONT_SIZE_BODY,
            weight=ft.FontWeight.BOLD,
        )
        self._role_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._content = ft.Container(
            expand=True,
            padding=ft.Padding.all(theme.SPACING_LG),
        )
        self._menu_controls: dict[str, ft.Control] = {}
        self._menu_handler: Callable[[str], None] | None = None
        self._menu_renderers: dict[str, Callable[[], ft.Control]] = {}
        self._home_builder: Callable[[], ft.Control] | None = None
        self._file_action_handler: Callable[[str], None] | None = None
        self._file_action_handlers: list[Callable[[str], bool]] = []
        self._close_handlers: list[Callable[[], None]] = []
        self._closing = False
        self._scale_reader: ScaleReader | None = None
        self._scale_running = False
        self._scale_generation = 0
        self._last_scale_signature: tuple[str, Decimal | None, bool] | None = None

        self._shell = self._build_shell()
        self._register_lifecycle_handlers()
        self.add_close_handler(self.stop_scale_reader)

    # ------------------------------------------------------------------
    # Public API used by the module coordinators
    # ------------------------------------------------------------------
    @property
    def shell_control(self) -> ft.Control:
        """The mounted shell column (header + menus + content)."""
        return self._shell

    def set_menu_handler(self, handler: Callable[[str], None] | None) -> None:
        """Register the callback invoked when a main menu is selected."""
        self._menu_handler = handler

    def set_file_action_handler(
        self,
        handler: Callable[[str], None] | None,
    ) -> None:
        """Register the callback invoked for the ``File`` menu actions."""
        self._file_action_handler = handler

    def add_file_action_handler(self, handler: Callable[[str], bool]) -> None:
        """Register an extra ``File`` handler returning ``True`` when handled.

        Extra handlers are consulted before :meth:`set_file_action_handler`, so a
        feature module (for example ``modules/settings`` for ``Export Backup``)
        can claim its own action without replacing the auth handler.
        """
        self._file_action_handlers.append(handler)

    def register_menu_view(
        self,
        menu_key: str,
        builder: Callable[[], ft.Control],
    ) -> None:
        """Register the control builder rendered for ``menu_key``."""
        self._menu_renderers[menu_key] = builder

    def set_home_view(self, builder: Callable[[], ft.Control] | None) -> None:
        """Register the welcome screen rendered right after a successful login.

        A feature module (``modules/dashboard``) owns the landing view; passing
        ``None`` restores the per-menu placeholder. The callback is only stored
        here, so ``core`` never imports ``modules`` and the dependency direction
        stays intact (``.cline/rules/02-architecture-mvvc.md``).
        """
        self._home_builder = builder

    def add_close_handler(self, handler: Callable[[], None]) -> None:
        """Register a callback executed when the window is closing."""
        self._close_handlers.append(handler)

    def show_login(self, control: ft.Control) -> None:
        """Replace the whole window content with a login / lock screen."""
        self.state.sign_out()
        self._mount(control)

    def show_shell(
        self,
        full_name: str,
        role: str,
        user_id: int | None = None,
    ) -> None:
        """Mount the authenticated shell for ``full_name`` with ``role``."""
        self.state.sign_in(full_name=full_name, role=role, user_id=user_id)
        self.state.active_menu = permissions.MENU_TRANSAKSI
        if self._home_builder is not None:
            self.set_content(self._home_builder())
        else:
            entry = self.state.menu_entry(self.state.active_menu)
            if entry is not None:
                self.set_content(self.build_placeholder(entry))
        self._mount(self._shell)

    def set_content(self, control: ft.Control) -> None:
        """Replace the content area below the main menus."""
        self._content.content = control

    def open_menu(self, menu_key: str) -> None:
        """Open ``menu_key`` when the current role is allowed to."""
        entry = self.state.menu_entry(menu_key)
        if entry is None:
            logger.warning("Menu tidak dikenal diminta: %s", menu_key)
            return
        if not entry.enabled:
            self.show_message(LOCKED_MENU_TITLE, LOCKED_MENU_MESSAGE)
            return
        self.state.active_menu = entry.key
        self.set_content(self._render_menu(entry))
        self.refresh()

    def _render_menu(self, entry: MenuEntry) -> ft.Control:
        """Render ``entry`` through its registered builder, or a placeholder."""
        builder = self._menu_renderers.get(entry.key)
        if builder is None:
            return self.build_placeholder(entry)
        return builder()

    def set_weight(
        self,
        weight_kg: Decimal | None,
        *,
        stable: bool | None = None,
    ) -> None:
        """Update the mini weight indicator (used by the scale reader)."""
        self.state.set_weight(weight_kg, stable=stable)
        self.refresh()

    def set_scale_status(self, status: str) -> None:
        """Update the scale connection status shown next to the weight."""
        self.state.set_scale_status(status)
        self.refresh()

    # ------------------------------------------------------------------
    # Scale reader lifecycle (``hardware/serial_reader.py``)
    # ------------------------------------------------------------------
    @property
    def scale_reader(self) -> ScaleReader | None:
        """The attached indicator reader, or ``None`` before it was started."""
        return self._scale_reader

    @property
    def is_scale_polling(self) -> bool:
        """``True`` while the background polling task is active."""
        return self._scale_running

    def start_scale_reader(self, reader: ScaleReader | None = None) -> None:
        """Start the background indicator polling task exactly once.

        ``read_once`` blocks on the serial port, so it runs inside
        ``asyncio.to_thread`` from a ``page.run_task`` task; the Flet UI thread
        therefore never freezes (``.cline/rules/03-flet-ui.md``).
        """
        if self._scale_running:
            logger.debug("Polling timbangan sudah berjalan")
            return
        self._scale_reader = reader or ScaleReader(ScaleReaderConfig.from_settings())
        if not self._scale_reader.open():
            logger.warning(
                "Pembaca timbangan belum siap; percobaan koneksi diulang otomatis"
            )
        self._scale_running = True
        self._scale_generation += 1
        generation = self._scale_generation
        run_task = getattr(self.page, "run_task", None)
        if not callable(run_task):
            logger.warning("page.run_task tidak tersedia; polling timbangan dilewati")
            return
        run_task(self._poll_scale_loop, generation)

    def stop_scale_reader(self) -> None:
        """Stop the polling loop and release the serial port (idempotent)."""
        self._scale_running = False
        self._scale_generation += 1
        reader, self._scale_reader = self._scale_reader, None
        self._last_scale_signature = None
        if reader is None:
            return
        try:
            reader.close()
        except Exception:  # noqa: BLE001 - shutdown must never crash
            logger.exception("Gagal menutup port indikator timbangan")
        self.state.set_scale_status(shell_state.SCALE_STATUS_DISCONNECTED)
        if not self._closing:
            self.refresh()

    def restart_scale_reader(self, stored: object | None = None) -> ScaleReaderConfig:
        """Rebuild the indicator reader from the saved configuration.

        ``stored`` is the ``scale_configs`` row (or any object exposing
        ``com_port``/``baudrate``); ``None`` falls back to the ``SCALE_*`` values
        of the ``.env`` file. Used at startup, where blocking on the port is
        acceptable because the window is not painted yet.
        """
        config = ScaleReaderConfig.from_scale_config(stored)
        self.stop_scale_reader()
        self.start_scale_reader(ScaleReader(config))
        logger.info("Pembaca timbangan dimuat untuk %s", config.serial_label)
        return config

    async def apply_scale_config(
        self,
        stored: object | None = None,
    ) -> ScaleReaderConfig:
        """Switch the indicator reader to the saved port without a restart.

        The previous port is closed first (a serial port has a single owner),
        then the blocking ``open()`` runs inside ``asyncio.to_thread`` and the
        polling task is replaced. The header therefore keeps updating while the
        operator stays on the Settings screen (``.cline/rules/03-flet-ui.md``).
        """
        config = ScaleReaderConfig.from_scale_config(stored)
        reader = ScaleReader(config)
        self.stop_scale_reader()
        await asyncio.to_thread(reader.open)
        if self._closing:
            await asyncio.to_thread(reader.close)
            return config
        self.start_scale_reader(reader)
        logger.info("Pembaca timbangan dimuat ulang ke %s", config.serial_label)
        return config

    async def _poll_scale_loop(self, generation: int | None = None) -> None:
        """Read the indicator until the task stops, the window closes, or the
        reader is replaced by a newer configuration (``apply_scale_config``).
        """
        reader = self._scale_reader
        if reader is None:
            return
        expected = self._scale_generation if generation is None else generation
        try:
            while (
                self._scale_running
                and not self._closing
                and expected == self._scale_generation
            ):
                try:
                    reading = await asyncio.to_thread(reader.read_once)
                except Exception:  # noqa: BLE001 - reader must not kill the loop
                    logger.exception("Pembacaan indikator timbangan gagal")
                    cooldown = reader.reconnect_interval_s
                    await asyncio.sleep(cooldown if cooldown > 0 else 0.5)
                    continue
                if expected != self._scale_generation or self._closing:
                    logger.info("Polling timbangan lama dihentikan")
                    break
                self._apply_scale_reading(reading, reader)
                await asyncio.sleep(reader.poll_interval_s)
        except asyncio.CancelledError:
            logger.info("Task polling timbangan dibatalkan")
            raise
        finally:
            if expected == self._scale_generation:
                self._scale_running = False
            logger.info("Polling timbangan berhenti")

    def _apply_scale_reading(
        self,
        reading: ScaleReading,
        reader: ScaleReader,
    ) -> None:
        """Push ``reading`` onto the header indicator when it changed."""
        if self._closing:
            return
        if reader.is_simulator:
            status = shell_state.SCALE_STATUS_SIMULATOR
        elif reading.is_connected:
            status = shell_state.SCALE_STATUS_CONNECTED
        else:
            status = shell_state.SCALE_STATUS_DISCONNECTED
        weight = reading.weight_kg if reading.is_connected else None
        signature = (status, weight, reading.is_stable)
        if signature == self._last_scale_signature:
            return
        self._last_scale_signature = signature
        self.state.set_scale_status(status)
        self.state.set_weight(weight, stable=reading.is_stable)
        self.refresh()

    def refresh(self) -> None:
        """Push the current :class:`ShellState` onto the shell controls."""
        self._weight_value.value = self.state.weight_display
        self._weight_status.value = self.state.scale_status_label
        self._user_text.value = self.state.user_display or NO_OPERATOR_TEXT
        self._role_text.value = self.state.role_label
        self._sync_menu_controls()
        self.page.update()

    # ------------------------------------------------------------------
    # Shell composition
    # ------------------------------------------------------------------
    def _mount(self, control: ft.Control) -> None:
        """Replace every page control with ``control`` and repaint."""
        self.page.controls.clear()
        self.page.controls.append(control)
        self.refresh()

    def _build_shell(self) -> ft.Control:
        """Build the header, the menu bar, and the content container."""
        return ft.Column(
            controls=[
                self._build_header(),
                self._build_menu_bar(),
                ft.Divider(height=1, color=theme.BORDER_COLOR),
                self._content,
            ],
            spacing=0,
            expand=True,
        )

    def _build_header(self) -> ft.Control:
        """Header row: brand, mini weight indicator, and operator chip."""
        brand = ft.Row(
            controls=[
                ft.Icon(
                    ft.Icons.SCALE,
                    size=theme.FONT_SIZE_HEADLINE,
                    color=theme.BRAND_SEED_COLOR,
                ),
                ft.Text(
                    theme.APP_TITLE,
                    size=theme.FONT_SIZE_TITLE,
                    weight=ft.FontWeight.BOLD,
                ),
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        weight_indicator = ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(ft.Icons.SCALE, color=theme.BRAND_SEED_COLOR),
                    ft.Column(
                        controls=[self._weight_value, self._weight_status],
                        spacing=0,
                        tight=True,
                    ),
                    ft.Text(
                        "kg",
                        size=theme.FONT_SIZE_BODY,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                ],
                spacing=theme.SPACING_SM,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(
                horizontal=theme.SPACING_MD,
                vertical=theme.SPACING_XS,
            ),
            bgcolor=theme.HIGHLIGHT_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
        )
        operator_chip = ft.Row(
            controls=[
                ft.Icon(ft.Icons.PERSON_OUTLINE, color=theme.MUTED_TEXT_COLOR),
                ft.Column(
                    controls=[self._user_text, self._role_text],
                    spacing=0,
                    tight=True,
                ),
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        return ft.Container(
            content=ft.Row(
                controls=[brand, weight_indicator, operator_chip],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(
                horizontal=theme.SPACING_MD,
                vertical=theme.SPACING_SM,
            ),
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
        )

    def _build_menu_bar(self) -> ft.Control:
        """Build the five main menus in blueprint order."""
        controls: list[ft.Control] = []
        for entry in self.state.menu_entries():
            control = self._build_menu_control(entry)
            self._menu_controls[entry.key] = control
            controls.append(control)
        return ft.Container(
            content=ft.Row(controls=controls, spacing=theme.SPACING_SM),
            padding=ft.Padding.symmetric(
                horizontal=theme.SPACING_MD,
                vertical=theme.SPACING_XS,
            ),
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
        )

    def _build_menu_control(self, entry: MenuEntry) -> ft.Control:
        """Build one menu control for a resolved :class:`MenuEntry`."""
        if entry.key == permissions.MENU_FILE:
            return ft.PopupMenuButton(
                content=ft.Text(
                    entry.label,
                    size=theme.FONT_SIZE_BODY,
                    weight=ft.FontWeight.BOLD,
                ),
                icon=ft.Icons.FOLDER_OPEN,
                tooltip=entry.description,
                items=[
                    ft.PopupMenuItem(
                        content="Ganti Password",
                        icon=ft.Icons.KEY,
                        on_click=partial(
                            self._on_file_action, FILE_ACTION_CHANGE_PASSWORD
                        ),
                    ),
                    ft.PopupMenuItem(
                        content="Export Backup Data",
                        icon=ft.Icons.BACKUP,
                        on_click=partial(
                            self._on_file_action, FILE_ACTION_EXPORT_BACKUP
                        ),
                    ),
                    ft.PopupMenuItem(
                        content="Ganti Operator (Lock)",
                        icon=ft.Icons.LOCK,
                        on_click=partial(self._on_file_action, FILE_ACTION_LOCK),
                    ),
                    ft.PopupMenuItem(
                        content="Keluar Akun (Logout)",
                        icon=ft.Icons.LOGOUT,
                        on_click=partial(
                            self._on_file_action, FILE_ACTION_LOGOUT
                        ),
                    ),
                    ft.PopupMenuItem(
                        content="Keluar Aplikasi",
                        icon=ft.Icons.POWER_SETTINGS_NEW,
                        on_click=partial(self._on_file_action, FILE_ACTION_EXIT),
                    ),
                ],
            )
        return ft.Button(
            content=entry.label,
            icon=getattr(ft.Icons, entry.icon_name),
            disabled=not entry.enabled,
            tooltip=entry.description if entry.enabled else LOCKED_MENU_TOOLTIP,
            on_click=partial(self._on_menu_click, entry.key),
        )

    def _sync_menu_controls(self) -> None:
        """Enable/disable menu buttons according to the active role."""
        for entry in self.state.menu_entries():
            control = self._menu_controls.get(entry.key)
            if isinstance(control, ft.Button):
                control.disabled = not entry.enabled
                control.tooltip = (
                    entry.description if entry.enabled else LOCKED_MENU_TOOLTIP
                )

    def _on_menu_click(self, menu_key: str, event: object | None = None) -> None:
        """Forward a main menu click to the registered handler."""
        if self._menu_handler is not None:
            self._menu_handler(menu_key)
            return
        self.open_menu(menu_key)

    def _on_file_action(self, action: str, event: object | None = None) -> None:
        """Forward a ``File`` menu action to the registered handler."""
        for handler in list(self._file_action_handlers):
            try:
                if handler(action):
                    return
            except Exception:  # noqa: BLE001 - one handler must not break others
                logger.exception("Handler menu File gagal: %s", action)
        if self._file_action_handler is not None:
            self._file_action_handler(action)
            return
        logger.warning("Aksi menu File belum memiliki handler: %s", action)

    def build_placeholder(self, entry: MenuEntry) -> ft.Control:
        """Build the placeholder page shown until a module is implemented."""
        return ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                controls=[
                    ft.Icon(
                        getattr(ft.Icons, entry.icon_name),
                        size=theme.FONT_SIZE_DISPLAY,
                        color=theme.BRAND_SEED_COLOR,
                    ),
                    ft.Text(
                        entry.label,
                        size=theme.FONT_SIZE_HEADLINE,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        entry.description,
                        size=theme.FONT_SIZE_BODY,
                        color=theme.MUTED_TEXT_COLOR,
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        PLACEHOLDER_NOTE,
                        size=theme.FONT_SIZE_CAPTION,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                ],
                spacing=theme.SPACING_MD,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )


    # ------------------------------------------------------------------
    # Dialogs
    # ------------------------------------------------------------------
    def guard_schema_revision(self) -> bool:
        """Block the startup when the database schema is not at code head.

        Task 5.5.2 runs the role based camera code only on top of the matching
        Alembic revision; ``False`` means the caller must stop the bootstrap.
        """
        try:
            database_impl.verify_schema_revision()
        except WeighbridgeError as exc:
            logger.warning(
                "Schema guard rejected the startup: %s", exc.__class__.__name__
            )
            self.show_message(SCHEMA_GUARD_TITLE, str(exc))
            return False
        return True

    def show_message(self, title: str, message: str) -> None:
        """Show a modal information dialog with a single ``Tutup`` action."""
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=title,
                content=ft.Text(message),
                actions=[
                    ft.Button(content="Tutup", on_click=self._dismiss_dialog),
                ],
            )
        )

    def confirm_and_close(self) -> None:
        """Ask for confirmation before closing the application window."""
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title="Keluar Aplikasi",
                content=ft.Text("Yakin ingin menutup aplikasi Jembatan Timbang?"),
                actions=[
                    ft.Button(content="Batal", on_click=self._dismiss_dialog),
                    ft.Button(
                        content="Keluar",
                        icon=ft.Icons.POWER_SETTINGS_NEW,
                        on_click=self._confirm_exit,
                    ),
                ],
            )
        )

    def _dismiss_dialog(self, event: object | None = None) -> None:
        """Close the dialog currently displayed on the page."""
        self.page.pop_dialog()

    def _confirm_exit(self, event: object | None = None) -> None:
        """Close the confirmation dialog and terminate the window."""
        self.page.pop_dialog()
        self.close_window()

    def close_window(self) -> None:
        """Close the desktop window, falling back to the close lifecycle."""
        window = getattr(self.page, "window", None)
        if window is not None and hasattr(window, "close"):
            window.close()
            return
        self.handle_close()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _register_lifecycle_handlers(self) -> None:
        """Attach the window and page close handlers."""
        window = getattr(self.page, "window", None)
        if window is not None and hasattr(window, "on_event"):
            window.on_event = self._on_window_event
        self.page.on_close = self._on_page_close

    def _on_window_event(self, event: object | None) -> None:
        """Handle ``page.window.on_event`` notifications."""
        data = getattr(event, "data", None)
        if data == CLOSE_EVENT_DATA:
            self.handle_close()

    def _on_page_close(self, event: object | None = None) -> None:
        """Handle the ``page.on_close`` notification."""
        self.handle_close()

    def handle_close(self) -> None:
        """Release external resources exactly once when the window closes."""
        if self._closing:
            return
        self._closing = True
        logger.info("Aplikasi ditutup; menjalankan %d handler penutupan",
                    len(self._close_handlers))
        for handler in list(self._close_handlers):
            try:
                handler()
            except Exception:  # noqa: BLE001 - shutdown must never crash
                logger.exception("Handler penutupan gagal dijalankan")

    @property
    def is_closing(self) -> bool:
        """``True`` once the shutdown sequence has started."""
        return self._closing

