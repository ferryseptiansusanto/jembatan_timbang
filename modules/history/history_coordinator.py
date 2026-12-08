"""Coordinator wiring the Laporan screen (Task T5.1.1).

Responsibilities (``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* register :meth:`HistoryCoordinator.open_history` as the ``Laporan`` menu view
  and guard it with the role based menu permission,
* run every blocking :class:`modules.history.history_logic.HistoryLogic` call
  (filtered ticket queries, recap aggregation, receipt PDF writing, Excel/PDF
  export) inside ``asyncio.to_thread`` so the single Flet thread never freezes,
* publish the outcome on
  :class:`modules.history.history_state.HistoryState` and repaint through
  :meth:`modules.history.history_view.HistoryView.refresh`,
* own the Surat Jalan / CCTV photo preview modal: the relative path stored in
  the database is resolved against ``BASE_IMAGE_URL`` and the modal is only
  opened once the source exists.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Final

import flet as ft

from core import permissions
from core.app_coordinator import LOCKED_MENU_MESSAGE, LOCKED_MENU_TITLE, AppCoordinator
from core.exceptions import WeighbridgeError
from modules.history.history_logic import HistoryLogic
from modules.history.history_state import (
    EXPORT_XLSX,
    PHOTO_KIND_DO,
    HistoryState,
)
from modules.history.history_view import HistoryView

logger = logging.getLogger(__name__)

__all__ = ["FILTER_FIELDS", "HistoryCoordinator"]

#: Maps the filter input key emitted by the view onto a ``HistoryState`` field.
FILTER_FIELDS: Final[dict[str, str]] = {
    "date_from": "date_from_text",
    "date_to": "date_to_text",
    "plate": "plate_text",
    "status": "status_filter",
    "partner": "partner_key",
    "material": "material_key",
}

LOAD_FAILED_MESSAGE: Final = (
    "Gagal memuat riwayat tiket. Periksa koneksi ke server."
)
GROUP_FAILED_MESSAGE: Final = (
    "Rekapitulasi gagal dihitung. Periksa kembali filter yang dipilih."
)
REPRINT_FAILED_MESSAGE: Final = (
    "Struk tiket gagal dicetak. Periksa folder tujuan cetak."
)
PHOTO_FAILED_MESSAGE: Final = (
    "Foto Surat Jalan / CCTV gagal dibuka. Periksa folder gambar bersama."
)
EXPORT_FAILED_MESSAGE: Final = (
    "Rekapitulasi gagal diekspor. Periksa folder tujuan ekspor."
)


class HistoryCoordinator:
    """Drives the ticket history, the photo preview, and the recap report."""

    def __init__(
        self,
        app: AppCoordinator,
        *,
        state: HistoryState | None = None,
        logic: HistoryLogic | None = None,
    ) -> None:
        self.app = app
        self.state = state if state is not None else HistoryState()
        self.logic = logic if logic is not None else HistoryLogic(self.state)
        self.view = HistoryView(self.state, self)
        self._photo_dialog_open = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Register the Laporan menu renderer."""
        self.app.register_menu_view(permissions.MENU_LAPORAN, self.open_history)

    @property
    def current_user_id(self) -> int | None:
        """Id of the signed in account (``None`` before login)."""
        return self.app.state.user_id

    @property
    def current_role(self) -> str | None:
        """Role code of the signed in account."""
        return self.app.state.user_role or None

    def open_history(self) -> ft.Control:
        """Build the panel and load the history plus the recap in background."""
        if not self.app.state.can_open(permissions.MENU_LAPORAN):
            self.app.show_message(LOCKED_MENU_TITLE, LOCKED_MENU_MESSAGE)
            return ft.Container(expand=True)
        self.logic.attach_user(self.current_user_id, self.current_role or "")
        root = self.view.build_panel()
        self._run_background(self.load_data)
        return root

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------
    async def load_data(self) -> None:
        """Load the reference dropdowns, the history table, and the recap."""
        if self.state.is_busy:
            return
        loaded = False
        with self._busy():
            try:
                loaded = await asyncio.to_thread(self.logic.refresh)
            except (WeighbridgeError, ValueError) as exc:
                logger.warning("Laporan gagal dimuat: %s", exc.__class__.__name__)
                self.state.show_error(str(exc) or LOAD_FAILED_MESSAGE)
            except Exception:  # noqa: BLE001 - the UI must never crash
                logger.exception("Kesalahan tak terduga saat memuat laporan")
                self.state.show_error(LOAD_FAILED_MESSAGE)
            if not loaded and not self.state.error_message:
                self.state.show_error(LOAD_FAILED_MESSAGE)

    def apply_filters(self) -> None:
        """Reload both tabs with the filters held by the state."""
        if self.state.is_busy:
            return
        self.state.clear_messages()
        self._run_background(self.load_data)

    def reload_data(self) -> None:
        """Reload the reference data, the history, and the recap."""
        self.apply_filters()

    def reset_filters(self) -> None:
        """Clear the filter form and reload both tabs."""
        if self.state.is_busy:
            return
        self.state.reset_filters()
        self.state.clear_messages()
        self._run_background(self.load_data)

    def update_filter(self, field: str, value: str) -> None:
        """Store one filter input of the form (validated on ``Tampilkan``)."""
        attribute = FILTER_FIELDS.get(field)
        if attribute is None:
            logger.warning("Input filter laporan tidak dikenal: %s", field)
            return
        setattr(self.state, attribute, value or "")
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Tabs, selection, and grouping
    # ------------------------------------------------------------------
    def switch_tab(self, tab: str) -> None:
        """Show the ``history`` or the ``recap`` tab."""
        try:
            self.state.switch_tab(tab)
        except ValueError:
            logger.warning("Tab laporan tidak dikenal: %s", tab)
            return
        self.state.clear_messages()
        self._refresh_ui()

    def select_ticket(self, ticket_id: int | None) -> None:
        """Select a history row (a second click on the same row clears it)."""
        target = None if ticket_id == self.state.selected_ticket_id else ticket_id
        try:
            selected = self.logic.select_ticket(target)
        except ValueError:
            logger.warning("Tiket laporan tidak ditemukan: %s", target)
            selected = False
        if not selected:
            self.state.show_error(
                "Tiket yang dipilih tidak ditemukan pada daftar riwayat."
            )
        self._refresh_ui()

    def change_group(self, group_by: str) -> None:
        """Recalculate the recap for another grouping."""
        if self.state.is_busy:
            return
        self._run_background(partial(self.perform_change_group, group_by))

    # ------------------------------------------------------------------
    # Ticket actions
    # ------------------------------------------------------------------
    def reprint_receipt(self) -> None:
        """Write the PDF receipt of the selected ticket and report its path."""
        if self.state.is_busy:
            return
        self._run_background(self.perform_reprint)

    def preview_photo(self, kind: str = PHOTO_KIND_DO) -> None:
        """Resolve the photo of the selected ticket and open the modal."""
        if self.state.is_busy:
            return
        self._run_background(partial(self.perform_preview_photo, kind))

    def close_photo_preview(self) -> None:
        """Clear the photo preview state and close the modal."""
        self.state.close_photo_preview()
        if not self._close_dialog():
            self.view.refresh_photo_dialog()
        self._refresh_ui()

    def export_recap(self, export_format: str = EXPORT_XLSX) -> None:
        """Export the current recap as an ``.xlsx`` workbook or a PDF."""
        if self.state.is_busy:
            return
        self._run_background(partial(self.perform_export, export_format))

    # ------------------------------------------------------------------
    # Background operations (always scheduled through ``page.run_task``)
    # ------------------------------------------------------------------
    async def perform_change_group(self, group_by: str) -> None:
        """Aggregate the recap for ``group_by`` without blocking the UI."""
        with self._busy():
            try:
                await asyncio.to_thread(self.logic.change_group, group_by)
            except (WeighbridgeError, ValueError) as exc:
                logger.warning("Rekap gagal: %s", exc.__class__.__name__)
                self.state.show_error(str(exc) or GROUP_FAILED_MESSAGE)
            except Exception:  # noqa: BLE001 - the UI must never crash
                logger.exception("Kesalahan tak terduga saat menghitung rekap")
                self.state.show_error(GROUP_FAILED_MESSAGE)

    async def perform_reprint(self) -> None:
        """Write the receipt PDF of the selected ticket in a worker thread."""
        with self._busy():
            try:
                written = await asyncio.to_thread(self.logic.reprint_receipt)
            except (WeighbridgeError, ValueError) as exc:
                logger.warning("Cetak struk gagal: %s", exc.__class__.__name__)
                written = None
                self.state.show_error(str(exc) or REPRINT_FAILED_MESSAGE)
            except Exception:  # noqa: BLE001 - the UI must never crash
                logger.exception("Kesalahan tak terduga saat mencetak struk")
                written = None
                self.state.show_error(REPRINT_FAILED_MESSAGE)
            if written is None and not self.state.error_message:
                self.state.show_error(REPRINT_FAILED_MESSAGE)

    async def perform_preview_photo(self, kind: str) -> None:
        """Resolve the photo ``kind`` of the selected ticket and show it."""
        with self._busy():
            try:
                preview = await asyncio.to_thread(
                    self.logic.preview_photo, None, kind
                )
            except (WeighbridgeError, ValueError) as exc:
                logger.warning("Pratinjau foto gagal: %s", exc.__class__.__name__)
                preview = None
                self.state.show_error(str(exc) or PHOTO_FAILED_MESSAGE)
            except Exception:  # noqa: BLE001 - the UI must never crash
                logger.exception("Kesalahan tak terduga saat membuka foto")
                preview = None
                self.state.show_error(PHOTO_FAILED_MESSAGE)
            if preview is None and not self.state.error_message:
                self.state.show_error(PHOTO_FAILED_MESSAGE)
        if preview is not None and self.state.photo_preview is not None:
            self.app.page.show_dialog(self.view.build_photo_dialog())
            self._photo_dialog_open = True

    async def perform_export(self, export_format: str) -> None:
        """Write the recap export file in a worker thread."""
        with self._busy():
            try:
                written = await asyncio.to_thread(
                    self.logic.export_recap, export_format
                )
            except (WeighbridgeError, ValueError) as exc:
                logger.warning("Ekspor rekap gagal: %s", exc.__class__.__name__)
                written = None
                self.state.show_error(str(exc) or EXPORT_FAILED_MESSAGE)
            except Exception:  # noqa: BLE001 - the UI must never crash
                logger.exception("Kesalahan tak terduga saat mengekspor rekap")
                written = None
                self.state.show_error(EXPORT_FAILED_MESSAGE)
            if written is None and not self.state.error_message:
                self.state.show_error(EXPORT_FAILED_MESSAGE)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @contextmanager
    def _busy(self) -> Iterator[None]:
        """Show the progress ring while a Logic call runs, then repaint."""
        self.state.is_busy = True
        self._refresh_ui()
        try:
            yield
        finally:
            self.state.is_busy = False
            self._refresh_ui()

    def _run_background(self, handler: Callable[[], Awaitable[None]]) -> None:
        """Schedule ``handler`` on the Flet task runner (or run it directly)."""
        run_task = getattr(self.app.page, "run_task", None)
        if callable(run_task):
            run_task(handler)
            return
        asyncio.run(handler())  # pragma: no cover - host without task support

    def _refresh_ui(self) -> None:
        """Repaint the Laporan panel."""
        self.view.refresh()
        self.app.page.update()

    def _refresh_photo_dialog(self) -> None:
        """Repaint the photo modal when it is currently shown."""
        self.view.refresh_photo_dialog()
        self.app.page.update()

    def _close_dialog(self) -> bool:
        """Pop the photo modal from the page and report whether it closed."""
        if not self._photo_dialog_open:
            return False
        pop_dialog = getattr(self.app.page, "pop_dialog", None)
        if not callable(pop_dialog):  # pragma: no cover - minimal page double
            return False
        pop_dialog()
        self._photo_dialog_open = False
        return True
