"""Coordinator wiring the Master Data View, State, and Logic (Task T2.1.1).

Responsibilities (``.cline/rules/02-architecture-mvvc.md``):

* receive every event of :class:`modules.master_data.master_view.MasterDataView`,
* run the blocking Logic calls inside ``asyncio.to_thread`` so the single Flet
  thread never freezes (``03-flet-ui.md``),
* update :class:`modules.master_data.master_state.MasterDataState` and repaint,
* gate the ``Hapus`` action to Admin/Supervisor through ``core.permissions``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Final

import flet as ft

from core import permissions
from core.app_coordinator import LOCKED_MENU_MESSAGE, LOCKED_MENU_TITLE, AppCoordinator
from core.exceptions import WeighbridgeError
from modules.master_data.master_logic import ERROR_ROW_NOT_FOUND, MasterDataLogic
from modules.master_data.master_state import MasterDataState
from modules.master_data.master_view import MasterDataView

logger = logging.getLogger(__name__)

__all__ = ["MasterDataCoordinator"]

LOAD_FAILED_MESSAGE: Final = (
    "Gagal memuat data master dari database. Periksa koneksi ke server."
)
SAVE_FAILED_MESSAGE: Final = (
    "Data master gagal disimpan. Periksa kembali data yang dimasukkan."
)
DELETE_FAILED_MESSAGE: Final = (
    "Data master gagal dihapus. Periksa kembali data yang dipilih."
)
SUGGEST_FAILED_MESSAGE: Final = (
    "Saran nomor polisi gagal dimuat. Periksa koneksi ke server."
)
DELETE_FORBIDDEN_TITLE: Final = "Akses ditolak"
DELETE_FORBIDDEN_MESSAGE: Final = (
    "Penghapusan data master hanya dapat dilakukan oleh Admin atau Supervisor."
)


class MasterDataCoordinator:
    """Drives the Master Data screen from user events to Logic calls."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: MasterDataState | None = None,
        logic: MasterDataLogic | None = None,
    ) -> None:
        self.app = app
        self.state = state if state is not None else MasterDataState()
        self.logic = logic if logic is not None else MasterDataLogic(self.state)
        self.view = MasterDataView(self.state, self)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Register the Master Data menu renderer."""
        self.app.register_menu_view(
            permissions.MENU_MASTER_DATA, self.open_master_data
        )

    @property
    def current_user_id(self) -> int | None:
        """Id of the signed in account (``None`` before login)."""
        return self.app.state.user_id

    @property
    def current_role(self) -> str | None:
        """Role code of the signed in account."""
        return self.app.state.user_role or None

    def open_master_data(self) -> ft.Control:
        """Build the panel and load the four master tables."""
        if not self.app.state.can_open(permissions.MENU_MASTER_DATA):
            self.app.show_message(LOCKED_MENU_TITLE, LOCKED_MENU_MESSAGE)
            return ft.Container(expand=True)
        self.logic.apply_role(self.current_role, self.current_user_id)
        root = self.view.build_panel()
        self._run_background(self.load_data)
        return root

    async def load_data(self) -> None:
        """Load every master table in a worker thread."""
        if self.state.is_loading:
            return
        self.state.is_loading = True
        self.state.clear_messages()
        self._refresh_ui()
        try:
            await asyncio.to_thread(self.logic.load_all)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Data master gagal dimuat: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or LOAD_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat memuat data master")
            self.state.error_message = LOAD_FAILED_MESSAGE
        finally:
            self.state.is_loading = False
        self._refresh_ui()

    def reload_data(self) -> None:
        """Reload every master table (``Muat Ulang``)."""
        if self.state.is_busy:
            return
        self.state.clear_messages()
        self._run_background(self.load_data)


    # ------------------------------------------------------------------
    # List events
    # ------------------------------------------------------------------
    def select_entity(self, entity: str) -> None:
        """Switch the active entity tab."""
        try:
            self.state.select_entity(entity)
        except ValueError:
            logger.warning("Jenis data master tidak dikenal: %s", entity)
            return
        self._refresh_ui()

    def select_row(self, row_id: int | None, label: str = "") -> None:
        """Select one row of the active table."""
        self.state.select_row(row_id, label)
        self._refresh_ui()

    def update_plate_query(self, query: str | None) -> None:
        """Store the plate fragment and refresh the hybrid suggestions."""
        self.state.set_plate_query(query or "")
        try:
            self.logic.suggest_plate_numbers(query)
        except (WeighbridgeError, ValueError) as exc:
            logger.warning(
                "Saran plat nomor gagal dimuat: %s", exc.__class__.__name__
            )
            self.state.error_message = str(exc) or SUGGEST_FAILED_MESSAGE
        self._refresh_ui()

    def apply_plate_suggestion(self, plate_number: str) -> None:
        """Fill the search box and select the matching master row."""
        self.state.set_plate_query(plate_number)
        self.state.clear_plate_suggestions()
        row = self._find_vehicle_row(plate_number)
        if row is not None:
            self.state.select_row(row.id, row.display_label)
        self._refresh_ui()

    def _find_vehicle_row(self, plate_number: str) -> object | None:
        """Return the loaded vehicle row with ``plate_number``, if any."""
        for row in self.state.vehicles:
            if row.plate_number == plate_number:
                return row
        return None

    # ------------------------------------------------------------------
    # Editor form events
    # ------------------------------------------------------------------
    def open_create_form(self) -> None:
        """Open the editor with the default values of the active entity."""
        if not self.state.can_create:
            return
        self.state.clear_messages()
        self.state.open_form(self.state.active_entity)
        self._show_form()

    def open_edit_form(self) -> None:
        """Open the editor prefilled with the selected row."""
        if not self.state.can_edit:
            return
        row = self.state.find_row(self.state.active_entity, self.state.selected_id)
        if row is None:
            self.state.error_message = ERROR_ROW_NOT_FOUND
            self._refresh_ui()
            return
        self.state.clear_messages()
        self.state.open_form(
            self.state.active_entity,
            row.as_form_values(),
            entity_id=row.id,
            label=row.display_label,
        )
        self._show_form()

    def update_form_input(self, name: str, value: str | None) -> None:
        """Store one editor edit."""
        try:
            self.state.set_form_input(name, value)
        except ValueError:
            logger.warning("Kolom master data tidak dikenal: %s", name)
            return
        self._refresh_form()

    def submit_form(self) -> None:
        """Validate and persist the open form in a worker thread."""
        if self.state.is_saving:
            return
        entity = self.state.form_entity
        entity_id = self.state.form_entity_id
        payload = self.state.form_inputs()
        self.state.is_saving = True
        self.state.form_error_message = ""
        self._refresh_form()
        self._run_background(
            lambda: self.perform_save(entity, payload, entity_id)
        )

    async def perform_save(
        self,
        entity: str,
        payload: Mapping[str, str],
        entity_id: int | None,
    ) -> None:
        """Run ``MasterDataLogic.save_entity`` without blocking the UI."""
        saved = False
        try:
            saved = await asyncio.to_thread(
                self.logic.save_entity,
                entity,
                payload,
                entity_id=entity_id,
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Data master gagal disimpan: %s", exc.__class__.__name__)
            self.state.form_error_message = str(exc) or SAVE_FAILED_MESSAGE
            self.state.error_message = self.state.form_error_message
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menyimpan data master")
            self.state.form_error_message = SAVE_FAILED_MESSAGE
            self.state.error_message = SAVE_FAILED_MESSAGE
        finally:
            self.state.is_saving = False
        if saved:
            self.state.close_form()
            self._close_form_dialog()
            await self.load_data()
            return
        self._refresh_ui()
        self._refresh_form()

    def cancel_form(self) -> None:
        """Close the editor without saving."""
        self.state.close_form()
        self._close_form_dialog()
        self._refresh_ui()


    # ------------------------------------------------------------------
    # Delete flow (Admin/Supervisor only)
    # ------------------------------------------------------------------
    def open_delete_dialog(self) -> None:
        """Ask for confirmation before deleting the selected row."""
        if not self.state.can_delete:
            self.app.show_message(DELETE_FORBIDDEN_TITLE, DELETE_FORBIDDEN_MESSAGE)
            return
        if not self.state.can_request_delete:
            return
        row = self.state.find_row(self.state.active_entity, self.state.selected_id)
        if row is None:
            self.state.error_message = ERROR_ROW_NOT_FOUND
            self._refresh_ui()
            return
        self.state.clear_messages()
        self.state.open_delete_dialog(row.id, row.display_label)
        self.app.page.show_dialog(self.view.build_delete_dialog())

    def cancel_delete(self) -> None:
        """Close the confirmation dialog without deleting anything."""
        self.state.close_delete_dialog()
        self._close_dialog()
        self._refresh_ui()

    def confirm_delete(self) -> None:
        """Delete the pending row in a worker thread."""
        entity_id = self.state.pending_delete_id
        if entity_id is None or self.state.is_deleting:
            return
        entity = self.state.active_entity
        self.state.is_deleting = True
        self._refresh_ui()
        self._run_background(lambda: self.perform_delete(entity, entity_id))

    async def perform_delete(self, entity: str, entity_id: int) -> None:
        """Run ``MasterDataLogic.delete_entity`` without blocking the UI."""
        deleted = False
        try:
            deleted = await asyncio.to_thread(
                self.logic.delete_entity, entity, entity_id
            )
        except (WeighbridgeError, ValueError) as exc:
            logger.warning("Data master gagal dihapus: %s", exc.__class__.__name__)
            self.state.error_message = str(exc) or DELETE_FAILED_MESSAGE
        except Exception:  # noqa: BLE001 - the UI must never crash
            logger.exception("Kesalahan tak terduga saat menghapus data master")
            self.state.error_message = DELETE_FAILED_MESSAGE
        finally:
            self.state.is_deleting = False
            self.state.close_delete_dialog()
        self._close_dialog()
        if deleted:
            await self.load_data()
            return
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _show_form(self) -> None:
        """Show the editor dialog built from the current state."""
        self.app.page.show_dialog(self.view.build_form_dialog())

    def _close_form_dialog(self) -> None:
        """Pop the editor dialog from the page when the host supports it."""
        if self.state.is_form_open:
            return
        self._close_dialog()

    def _close_dialog(self) -> None:
        """Pop the current dialog from the page when the host supports it."""
        pop_dialog = getattr(self.app.page, "pop_dialog", None)
        if callable(pop_dialog):
            pop_dialog()

    def _refresh_ui(self) -> None:
        """Repaint the Master Data panel."""
        self.view.refresh()
        self.app.page.update()

    def _refresh_form(self) -> None:
        """Repaint the editor dialog when it is open."""
        if not self.state.is_form_open:
            return
        self.view.refresh_form_dialog()
        self.app.page.update()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule the coroutine factory ``handler`` on the Flet task runner.

        Flet 1.x ``page.run_task`` only accepts *coroutine functions* and raises
        ``TypeError("handler must be a coroutine function")`` for a plain
        callable such as ``lambda: self.perform_save(...)``. The handler is
        therefore wrapped in a real coroutine before scheduling so both
        ``async def`` methods and lambdas/partials work (``03-flet-ui.md``).
        """

        async def runner() -> None:
            await handler()

        runner.__name__ = getattr(handler, "__name__", "run_background")
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(runner)
            return
        asyncio.run(runner())  # pragma: no cover - host without task support
