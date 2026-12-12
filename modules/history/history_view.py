"""Pure Flet 1.x rendering of the Laporan screen (Task T5.1.1).

The view only reads :class:`modules.history.history_state.HistoryState` and
delegates every user event to
:class:`modules.history.history_coordinator.HistoryCoordinator`
(``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no business calculation,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...).

Scope: the filterable ticket history table, the PDF receipt reprint and photo
preview actions, the photo preview modal, and the recap tab with its Excel/PDF
export buttons.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING, Final

import flet as ft

from core import theme
from modules.history.history_state import (
    EXPORT_FORMAT_LABELS,
    EXPORT_PDF,
    EXPORT_XLSX,
    FILTER_STATUS_ALL,
    GROUP_LABELS,
    GROUP_PERIOD,
    PHOTO_KIND_DO,
    PHOTO_KIND_LABELS,
    PHOTO_KIND_LOAD_IN,
    PHOTO_KIND_LOAD_OUT,
    PHOTO_KIND_PLATE_IN,
    PHOTO_KIND_PLATE_OUT,
    STATUS_LABELS,
    TAB_HISTORY,
    TAB_LABELS,
    TAB_RECAP,
    HistoryState,
    PhotoPreview,
    RecapRow,
    TicketRow,
)


if TYPE_CHECKING:  # pragma: no cover - import cycle guard for type checkers
    from modules.history.history_coordinator import HistoryCoordinator

__all__ = ["HistoryView"]

SCREEN_TITLE: Final = "Laporan Penimbangan"
SCREEN_SUBTITLE: Final = (
    "Riwayat tiket, cetak ulang struk PDF, pratinjau foto Surat Jalan & CCTV, "
    "serta rekapitulasi per periode, material, dan relasi."
)

DATE_FROM_LABEL: Final = "Tanggal awal"
DATE_TO_LABEL: Final = "Tanggal akhir"
DATE_HINT: Final = "DD/MM/YYYY"
PLATE_LABEL: Final = "Nomor polisi"
PLATE_HINT: Final = "Contoh: B 1234 CD"
STATUS_FILTER_LABEL: Final = "Status tiket"
PARTNER_FILTER_LABEL: Final = "Relasi"
MATERIAL_FILTER_LABEL: Final = "Material"
ALL_STATUS_LABEL: Final = "Semua status"
ALL_PARTNER_LABEL: Final = "Semua relasi"
ALL_MATERIAL_LABEL: Final = "Semua material"
GROUP_FILTER_LABEL: Final = "Kelompokkan"

APPLY_LABEL: Final = "Tampilkan"
RESET_LABEL: Final = "Reset Filter"
RELOAD_LABEL: Final = "Muat Ulang"
REPRINT_LABEL: Final = "Cetak Ulang Struk"
CLOSE_LABEL: Final = "Tutup"
EXPORT_BUTTON_LABELS: Final[dict[str, str]] = {
    EXPORT_XLSX: f"Ekspor {EXPORT_FORMAT_LABELS[EXPORT_XLSX]}",
    EXPORT_PDF: f"Ekspor {EXPORT_FORMAT_LABELS[EXPORT_PDF]}",
}
EXPORT_BUTTON_ICONS: Final[dict[str, str]] = {
    EXPORT_XLSX: "TABLE_VIEW",
    EXPORT_PDF: "PICTURE_AS_PDF",
}

PHOTO_BUTTON_LABELS: Final[dict[str, str]] = {
    PHOTO_KIND_DO: "Surat Jalan",
    PHOTO_KIND_PLATE_IN: "Plat 1",
    PHOTO_KIND_PLATE_OUT: "Plat 2",
    PHOTO_KIND_LOAD_IN: "Muatan 1",
    PHOTO_KIND_LOAD_OUT: "Muatan 2",
}
PHOTO_BUTTON_ICONS: Final[dict[str, str]] = {
    PHOTO_KIND_DO: "DESCRIPTION_OUTLINED",
    PHOTO_KIND_PLATE_IN: "PHOTO_CAMERA_FRONT",
    PHOTO_KIND_PLATE_OUT: "PHOTO_CAMERA_BACK",
    PHOTO_KIND_LOAD_IN: "IMAGE_OUTLINED",
    PHOTO_KIND_LOAD_OUT: "IMAGE_OUTLINED",
}

HISTORY_COLUMNS: Final[tuple[str, ...]] = (
    "Tiket",
    "Waktu",
    "Plat",
    "Relasi",
    "Material",
    "No. DO",
    "Bruto",
    "Tara",
    "Netto",
    "Selisih DO",
    "Status",
    "Tanda",
)
RECAP_COLUMNS: Final[tuple[str, ...]] = (
    "Kelompok",
    "Jumlah Tiket",
    "Netto",
    "Berat DO",
    "Selisih DO",
    "Zero-Net",
)

EMPTY_HISTORY_TEXT: Final = (
    "Belum ada tiket yang sesuai filter. Ubah periode atau tekan Reset Filter."
)
EMPTY_RECAP_TEXT: Final = (
    "Belum ada tiket selesai pada filter ini untuk direkapitulasi."
)
SELECTION_HINT: Final = (
    "Pilih satu baris riwayat untuk mencetak struk atau melihat foto."
)
NO_FILTER_TEXT: Final = "Semua tiket"

PHOTO_DIALOG_TITLE: Final = "Pratinjau Foto"
PHOTO_MISSING_TEXT: Final = (
    "Berkas foto tidak ditemukan pada folder gambar bersama (BASE_IMAGE_URL)."
)
PHOTO_UNAVAILABLE_TEXT: Final = "Foto belum tersedia untuk tiket ini."
PHOTO_LOAD_FAILED_TEXT: Final = "Berkas foto tidak dapat dibaca dari penyimpanan."
PHOTO_IMAGE_WIDTH: Final = 760
PHOTO_IMAGE_HEIGHT: Final = 460
DIALOG_WIDTH: Final = 820


class HistoryView:
    """Builds the Laporan panel, its recap tab, and the photo preview modal."""

    def __init__(
        self,
        state: HistoryState,
        coordinator: HistoryCoordinator,
    ) -> None:
        self.state = state
        self.coordinator = coordinator

        # --- Filter form ----------------------------------------------------
        self._date_from_field = self._build_date_field(DATE_FROM_LABEL, "date_from")
        self._date_to_field = self._build_date_field(DATE_TO_LABEL, "date_to")
        self._plate_field = ft.TextField(
            label=PLATE_LABEL,
            hint_text=PLATE_HINT,
            border=ft.OutlineInputBorder(),
            prefix_icon=ft.Icons.LOCAL_SHIPPING_OUTLINED,
            width=200,
            on_change=lambda event: self._handle_filter_input(
                "plate", event.control.value
            ),
        )
        self._status_dropdown = ft.Dropdown(
            label=STATUS_FILTER_LABEL,
            border=ft.OutlineInputBorder(),
            width=200,
            on_select=lambda event: self._handle_filter_input(
                "status", event.control.value
            ),
        )
        self._partner_dropdown = ft.Dropdown(
            label=PARTNER_FILTER_LABEL,
            border=ft.OutlineInputBorder(),
            width=240,
            on_select=lambda event: self._handle_filter_input(
                "partner", event.control.value
            ),
        )
        self._material_dropdown = ft.Dropdown(
            label=MATERIAL_FILTER_LABEL,
            border=ft.OutlineInputBorder(),
            width=240,
            on_select=lambda event: self._handle_filter_input(
                "material", event.control.value
            ),
        )
        self._group_dropdown = ft.Dropdown(
            label=GROUP_FILTER_LABEL,
            border=ft.OutlineInputBorder(),
            width=220,
            on_select=lambda event: self._handle_group_change(
                event.control.value
            ),
        )

        self._apply_button = ft.Button(
            content=APPLY_LABEL,
            icon=ft.Icons.FILTER_ALT,
            on_click=self._handle_apply,
        )
        self._reset_button = ft.Button(
            content=RESET_LABEL,
            icon=ft.Icons.FILTER_ALT_OFF,
            on_click=self._handle_reset,
        )
        self._reload_button = ft.Button(
            content=RELOAD_LABEL,
            icon=ft.Icons.REFRESH,
            on_click=self._handle_reload,
        )

        # --- Tabs and ticket actions ---------------------------------------
        self._tab_buttons: dict[str, ft.Button] = {
            tab: ft.Button(
                content=label,
                icon=ft.Icons.HISTORY if tab == TAB_HISTORY else ft.Icons.SUMMARIZE,
                on_click=lambda event, key=tab: self._handle_tab(key),
            )
            for tab, label in TAB_LABELS.items()
        }
        self._reprint_button = ft.Button(
            content=REPRINT_LABEL,
            icon=ft.Icons.PRINT_OUTLINED,
            on_click=self._handle_reprint,
        )
        self._photo_buttons: dict[str, ft.Button] = {
            kind: ft.Button(
                content=PHOTO_BUTTON_LABELS[kind],
                icon=getattr(ft.Icons, PHOTO_BUTTON_ICONS[kind]),
                on_click=lambda event, photo=kind: self._handle_photo(photo),
                tooltip=PHOTO_KIND_LABELS[kind],
            )
            for kind in PHOTO_BUTTON_LABELS
        }
        self._export_buttons: dict[str, ft.Button] = {
            export_format: ft.Button(
                content=label,
                icon=getattr(ft.Icons, EXPORT_BUTTON_ICONS[export_format]),
                on_click=lambda event, fmt=export_format: self._handle_export(fmt),
            )
            for export_format, label in EXPORT_BUTTON_LABELS.items()
        }

        # --- Tables ---------------------------------------------------------
        self._history_table = ft.DataTable(
            columns=[],
            rows=[],
            show_checkbox_column=True,
            heading_row_color=theme.HIGHLIGHT_BACKGROUND_COLOR,
            column_spacing=theme.SPACING_MD,
        )
        self._recap_table = ft.DataTable(
            columns=[],
            rows=[],
            heading_row_color=theme.HIGHLIGHT_BACKGROUND_COLOR,
            column_spacing=theme.SPACING_MD,
        )
        self._empty_history_text = ft.Text(
            EMPTY_HISTORY_TEXT,
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )
        self._empty_recap_text = ft.Text(
            EMPTY_RECAP_TEXT,
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )

        # --- Status lines and banners --------------------------------------
        self._ticket_summary_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._filter_summary_text = ft.Text(
            NO_FILTER_TEXT,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._recap_summary_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._selection_hint_text = ft.Text(
            SELECTION_HINT,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._error_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._success_text = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.SUCCESS_COLOR,
            visible=False,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._busy_hint = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )

        # --- Tab containers -------------------------------------------------
        self._history_section = ft.Column(
            controls=[],
            spacing=theme.SPACING_MD,
            expand=True,
        )
        self._recap_section = ft.Column(
            controls=[],
            spacing=theme.SPACING_MD,
            expand=True,
        )

        # --- Photo preview modal --------------------------------------------
        self._photo_dialog: ft.AlertDialog | None = None
        self._photo_image = ft.Image(
            src=b"",
            fit=ft.BoxFit.CONTAIN,
            width=PHOTO_IMAGE_WIDTH,
            height=PHOTO_IMAGE_HEIGHT,
            visible=False,
        )
        self._photo_caption = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )
        self._photo_note = ft.Text(
            "",
            size=theme.FONT_SIZE_BODY,
            color=theme.WARNING_COLOR,
            visible=False,
        )
        self._photo_close_button = ft.Button(
            content=CLOSE_LABEL,
            icon=ft.Icons.CLOSE,
            on_click=self._handle_close_photo,
        )
        self._photo_src_cache: tuple[tuple[str, str, str], str | bytes] | None = None

        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last :meth:`build_panel` call."""
        return self._root

    @property
    def history_table(self) -> ft.DataTable:
        """The ticket history table."""
        return self._history_table

    @property
    def recap_table(self) -> ft.DataTable:
        """The recap aggregation table."""
        return self._recap_table

    @property
    def apply_button(self) -> ft.Button:
        """The ``Tampilkan`` filter button."""
        return self._apply_button

    @property
    def reset_button(self) -> ft.Button:
        """The ``Reset Filter`` button."""
        return self._reset_button

    @property
    def reload_button(self) -> ft.Button:
        """The ``Muat Ulang`` button."""
        return self._reload_button

    @property
    def reprint_button(self) -> ft.Button:
        """The ``Cetak Ulang Struk`` button."""
        return self._reprint_button

    @property
    def error_text(self) -> ft.Text:
        """The red error banner."""
        return self._error_text

    @property
    def success_text(self) -> ft.Text:
        """The green success banner."""
        return self._success_text

    @property
    def photo_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_photo_dialog` call."""
        return self._photo_dialog

    @property
    def photo_image(self) -> ft.Image:
        """The image control of the photo preview modal."""
        return self._photo_image

    @property
    def status_dropdown(self) -> ft.Dropdown:
        """The ticket status filter dropdown."""
        return self._status_dropdown

    @property
    def partner_dropdown(self) -> ft.Dropdown:
        """The partner filter dropdown."""
        return self._partner_dropdown

    @property
    def material_dropdown(self) -> ft.Dropdown:
        """The material filter dropdown."""
        return self._material_dropdown

    @property
    def group_dropdown(self) -> ft.Dropdown:
        """The recap grouping dropdown."""
        return self._group_dropdown

    def tab_button(self, tab: str) -> ft.Button:
        """Return the ``Riwayat Tiket`` / ``Rekapitulasi`` tab button."""
        return self._tab_buttons[tab]

    def photo_button(self, kind: str) -> ft.Button:
        """Return the surat jalan / CCTV preview button of ``kind``."""
        return self._photo_buttons[kind]

    def export_button(self, export_format: str) -> ft.Button:
        """Return the Excel or PDF export button."""
        return self._export_buttons[export_format]

    # ------------------------------------------------------------------
    # Panel builder
    # ------------------------------------------------------------------
    def build_panel(self) -> ft.Control:
        """Build the whole Laporan screen from the current state."""
        self._history_section.controls = [
            self._ticket_summary_text,
            self._selection_hint_text,
            self._build_card([self._history_table, self._empty_history_text]),
            self._build_ticket_actions(),
        ]
        self._recap_section.controls = [
            self._recap_summary_text,
            self._build_recap_controls(),
            self._build_card([self._recap_table, self._empty_recap_text]),
        ]
        self._root = ft.Container(
            expand=True,
            bgcolor=theme.APP_BACKGROUND_COLOR,
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Text(
                        SCREEN_TITLE,
                        size=theme.FONT_SIZE_HEADLINE,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        SCREEN_SUBTITLE,
                        size=theme.FONT_SIZE_BODY,
                        color=theme.MUTED_TEXT_COLOR,
                    ),
                    self._error_text,
                    self._success_text,
                    self._build_filters(),
                    self._build_tabs(),
                    self._history_section,
                    self._recap_section,
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def _build_date_field(self, label: str, field: str) -> ft.TextField:
        """Build one ``DD/MM/YYYY`` filter input wired to the coordinator."""
        return ft.TextField(
            label=label,
            hint_text=DATE_HINT,
            border=ft.OutlineInputBorder(),
            prefix_icon=ft.Icons.CALENDAR_MONTH,
            width=170,
            on_change=lambda event: self._handle_filter_input(
                field, event.control.value
            ),
        )

    def _build_filters(self) -> ft.Control:
        """The filter card holding the period, plate, and dropdowns."""
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            self._date_from_field,
                            self._date_to_field,
                            self._plate_field,
                            self._status_dropdown,
                        ],
                        spacing=theme.SPACING_SM,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        controls=[
                            self._partner_dropdown,
                            self._material_dropdown,
                            self._apply_button,
                            self._reset_button,
                            self._reload_button,
                            self._progress,
                            self._busy_hint,
                        ],
                        spacing=theme.SPACING_SM,
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._filter_summary_text,
                ],
                spacing=theme.SPACING_SM,
            ),
        )

    def _build_tabs(self) -> ft.Control:
        """The ``Riwayat Tiket`` / ``Rekapitulasi`` tab buttons."""
        return ft.Row(
            controls=[self._tab_buttons[tab] for tab in TAB_LABELS],
            spacing=theme.SPACING_SM,
            wrap=True,
        )

    def _build_ticket_actions(self) -> ft.Control:
        """Reprint and photo preview buttons of the selected ticket."""
        return ft.Row(
            controls=[self._reprint_button, *self._photo_buttons.values()],
            spacing=theme.SPACING_SM,
            wrap=True,
        )

    def _build_recap_controls(self) -> ft.Control:
        """Grouping dropdown plus the Excel and PDF export buttons."""
        return ft.Row(
            controls=[self._group_dropdown, *self._export_buttons.values()],
            spacing=theme.SPACING_SM,
            wrap=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    @staticmethod
    def _build_card(controls: list[ft.Control]) -> ft.Control:
        """White card wrapping a table section."""
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            padding=ft.Padding.all(theme.SPACING_MD),
            content=ft.Column(
                controls=controls,
                spacing=theme.SPACING_SM,
                scroll=ft.ScrollMode.AUTO,
            ),
        )

    # ------------------------------------------------------------------
    # State driven refresh (never calls update() itself)
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Repaint filters, tables, tabs, buttons, and banners from the state."""
        self._sync_filter_controls()
        self._render_history_table()
        self._render_recap_table()
        self._render_tabs()
        self._render_status()

    def _sync_filter_controls(self) -> None:
        """Push the state filter values into the inputs and dropdowns."""
        state = self.state
        self._set_text(self._date_from_field, state.date_from_text)
        self._set_text(self._date_to_field, state.date_to_text)
        self._set_text(self._plate_field, state.plate_text)
        self._status_dropdown.options = [
            ft.DropdownOption(key=FILTER_STATUS_ALL, text=ALL_STATUS_LABEL),
            *(
                ft.DropdownOption(key=key, text=label)
                for key, label in STATUS_LABELS.items()
            ),
        ]
        self._set_dropdown(self._status_dropdown, state.status_filter)
        self._partner_dropdown.options = [
            ft.DropdownOption(key="", text=ALL_PARTNER_LABEL),
            *(
                ft.DropdownOption(key=str(option.value), text=option.label)
                for option in state.partner_options
            ),
        ]
        self._set_dropdown(self._partner_dropdown, state.partner_key)
        self._material_dropdown.options = [
            ft.DropdownOption(key="", text=ALL_MATERIAL_LABEL),
            *(
                ft.DropdownOption(key=str(option.value), text=option.label)
                for option in state.material_options
            ),
        ]
        self._set_dropdown(self._material_dropdown, state.material_key)
        self._group_dropdown.options = [
            ft.DropdownOption(key=key, text=label)
            for key, label in GROUP_LABELS.items()
        ]
        self._set_dropdown(self._group_dropdown, state.group_by)

    @staticmethod
    def _set_text(field: ft.TextField, value: str) -> None:
        """Assign ``value`` only when it differs (keeps the caret in place)."""
        if field.value != value:
            field.value = value

    @staticmethod
    def _set_dropdown(dropdown: ft.Dropdown, value: str) -> None:
        """Assign ``value`` only when it differs to avoid a needless repaint."""
        if dropdown.value != value:
            dropdown.value = value

    def _render_history_table(self) -> None:
        """Rebuild the ticket history table."""
        self._history_table.columns = [
            ft.DataColumn(ft.Text(title, weight=ft.FontWeight.BOLD))
            for title in HISTORY_COLUMNS
        ]
        self._history_table.rows = [
            self._build_history_row(row) for row in self.state.tickets
        ]
        has_rows = bool(self.state.tickets)
        self._history_table.visible = has_rows
        self._empty_history_text.visible = not has_rows

    def _build_history_row(self, row: TicketRow) -> ft.DataRow:
        """Build one selectable history row."""
        return ft.DataRow(
            selected=self.state.selected_ticket_id == row.ticket_id,
            on_select_change=lambda event, ticket_id=row.ticket_id: (
                self._handle_row_select(ticket_id)
            ),
            cells=[
                self._build_cell(row.ticket_no),
                self._build_cell(row.moment_display),
                self._build_cell(row.plate_number),
                self._build_cell(row.partner_display),
                self._build_cell(row.material_display),
                self._build_cell(row.do_number_display),
                self._build_cell(row.gross_display),
                self._build_cell(row.tare_display),
                self._build_cell(row.net_display),
                self._build_cell(row.variance_display),
                self._build_cell(row.status_display),
                self._build_cell(row.markers_display),
            ],
        )

    @staticmethod
    def _build_cell(value: str) -> ft.DataCell:
        """Build one compact table cell."""
        return ft.DataCell(content=ft.Text(value, size=theme.FONT_SIZE_CAPTION))

    def _render_recap_table(self) -> None:
        """Rebuild the recap table including the ``TOTAL`` line."""
        recap = self.state.recap
        rows: list[RecapRow] = list(recap.rows) if recap is not None else []
        if rows:
            rows.append(recap.total_row)
        self._recap_table.columns = [
            ft.DataColumn(ft.Text(title, weight=ft.FontWeight.BOLD))
            for title in RECAP_COLUMNS
        ]
        self._recap_table.rows = [
            ft.DataRow(
                cells=[
                    self._build_cell(row.label),
                    self._build_cell(row.ticket_count_display),
                    self._build_cell(row.net_display),
                    self._build_cell(row.supplier_weight_display),
                    self._build_cell(row.variance_display),
                    self._build_cell(str(row.zero_net_count)),
                ]
            )
            for row in rows
        ]
        self._recap_table.visible = bool(rows)
        self._empty_recap_text.visible = not rows

    def _render_tabs(self) -> None:
        """Highlight the active tab and show only its section."""
        active = self.state.active_tab
        for tab, button in self._tab_buttons.items():
            is_active = tab == active
            button.bgcolor = (
                theme.BRAND_SEED_COLOR if is_active else theme.MUTED_BACKGROUND_COLOR
            )
            button.color = ft.Colors.WHITE if is_active else ft.Colors.BLACK_87
        self._history_section.visible = active == TAB_HISTORY
        self._recap_section.visible = active == TAB_RECAP

    def _render_status(self) -> None:
        """Repaint the banners, busy indicator, and button enablement."""
        state = self.state
        selected = state.selected_ticket
        self._ticket_summary_text.value = state.ticket_summary
        self._filter_summary_text.value = state.filter_summary
        self._recap_summary_text.value = state.recap_summary
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)
        self._success_text.value = state.success_message
        self._success_text.visible = bool(state.success_message)
        self._progress.visible = state.is_busy
        self._busy_hint.value = "Memuat data ..." if state.is_busy else ""
        self._selection_hint_text.value = (
            f"Tiket terpilih: {selected.ticket_no} ({selected.plate_number})"
            if selected is not None
            else SELECTION_HINT
        )

        busy = state.is_busy
        self._apply_button.disabled = busy
        self._reset_button.disabled = busy
        self._reload_button.disabled = busy
        self._group_dropdown.disabled = busy
        for field in (
            self._date_from_field,
            self._date_to_field,
            self._plate_field,
        ):
            field.disabled = busy
        for dropdown in (
            self._status_dropdown,
            self._partner_dropdown,
            self._material_dropdown,
        ):
            dropdown.disabled = busy
        self._reprint_button.disabled = busy or selected is None
        for kind, button in self._photo_buttons.items():
            button.disabled = (
                busy or selected is None or not selected.photo_path(kind)
            )
        for button in self._export_buttons.values():
            button.disabled = not state.can_export

    # ------------------------------------------------------------------
    # Photo preview modal
    # ------------------------------------------------------------------
    def build_photo_dialog(self) -> ft.AlertDialog:
        """Build the surat jalan / CCTV snapshot preview modal."""
        self._photo_dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(PHOTO_DIALOG_TITLE, size=theme.FONT_SIZE_TITLE),
            content=ft.Column(
                controls=[
                    self._photo_image,
                    self._photo_caption,
                    self._photo_note,
                ],
                spacing=theme.SPACING_SM,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                width=DIALOG_WIDTH,
            ),
            actions=[self._photo_close_button],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.refresh_photo_dialog()
        return self._photo_dialog

    def refresh_photo_dialog(self) -> None:
        """Repaint the preview modal from ``state.photo_preview``."""
        preview = self.state.photo_preview
        if self._photo_dialog is not None:
            self._photo_dialog.title = ft.Text(
                preview.dialog_title if preview else PHOTO_DIALOG_TITLE,
                size=theme.FONT_SIZE_TITLE,
            )
        if preview is None:
            self._photo_image.src = b""
            self._photo_image.visible = False
            self._photo_caption.value = ""
            self._photo_note.value = ""
            self._photo_note.visible = False
            return

        note = ""
        if preview.is_missing:
            note = PHOTO_MISSING_TEXT
        else:
            try:
                self._photo_image.src = self._resolve_photo_source(preview)
            except OSError:
                note = PHOTO_LOAD_FAILED_TEXT
        self._photo_image.visible = not note
        self._photo_caption.value = preview.caption
        self._photo_note.value = note
        self._photo_note.visible = bool(note)

    def _resolve_photo_source(self, preview: PhotoPreview) -> str | bytes:
        """Return a remote URL or a ``data:`` URI of the local snapshot."""
        cache_key = (preview.ticket_no, preview.kind, preview.source)
        if self._photo_src_cache is not None and self._photo_src_cache[0] == cache_key:
            return self._photo_src_cache[1]
        if preview.is_remote:
            source: str | bytes = preview.source
        else:
            payload = Path(preview.source).read_bytes()
            encoded = base64.b64encode(payload).decode("ascii")
            source = f"data:{_guess_mime_type(preview.relative_path)};base64,{encoded}"
        self._photo_src_cache = (cache_key, source)
        return source

    # ------------------------------------------------------------------
    # Event delegation to the coordinator
    # ------------------------------------------------------------------
    def _handle_filter_input(self, field: str, value: str | None) -> None:
        """Delegate a filter input change to the coordinator."""
        self.coordinator.update_filter(field, value or "")

    def _handle_group_change(self, value: str | None) -> None:
        """Delegate a recap grouping change to the coordinator."""
        self.coordinator.change_group(value or GROUP_PERIOD)

    def _handle_apply(self, event: ft.Event[ft.Button]) -> None:
        """Delegate the ``Tampilkan`` click to the coordinator."""
        self.coordinator.apply_filters()

    def _handle_reset(self, event: ft.Event[ft.Button]) -> None:
        """Delegate the ``Reset Filter`` click to the coordinator."""
        self.coordinator.reset_filters()

    def _handle_reload(self, event: ft.Event[ft.Button]) -> None:
        """Delegate the ``Muat Ulang`` click to the coordinator."""
        self.coordinator.reload_data()

    def _handle_tab(self, tab: str) -> None:
        """Delegate a tab switch to the coordinator."""
        self.coordinator.switch_tab(tab)

    def _handle_row_select(self, ticket_id: int) -> None:
        """Delegate a history row selection to the coordinator."""
        self.coordinator.select_ticket(ticket_id)

    def _handle_reprint(self, event: ft.Event[ft.Button]) -> None:
        """Delegate the ``Cetak Ulang Struk`` click to the coordinator."""
        self.coordinator.reprint_receipt()

    def _handle_photo(self, kind: str) -> None:
        """Delegate a photo preview request to the coordinator."""
        self.coordinator.preview_photo(kind)

    def _handle_close_photo(self, event: object | None = None) -> None:
        """Delegate the preview modal dismissal to the coordinator."""
        self.coordinator.close_photo_preview()

    def _handle_export(self, export_format: str) -> None:
        """Delegate an Excel / PDF export request to the coordinator."""
        self.coordinator.export_recap(export_format)


def _guess_mime_type(relative_path: str) -> str:
    """Return the image MIME type of ``relative_path`` (JPEG as fallback)."""
    suffix = Path(relative_path).suffix.lower()
    return {
        ".png": "image/png",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(suffix, "image/jpeg")
