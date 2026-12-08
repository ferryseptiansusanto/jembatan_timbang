"""Pure Flet 1.x rendering of the Master Data CRUD screen (Task T2.1.1).

The view only reads :class:`modules.master_data.master_state.MasterDataState` and
delegates every user event to
:class:`modules.master_data.master_coordinator.MasterDataCoordinator`
(``.cline/rules/02-architecture-mvvc.md`` and ``03-flet-ui.md``):

* no ``sqlalchemy`` import, no database session, no business calculation,
* no ``update()`` call inside ``__init__`` (the coordinator repaints),
* only Flet >= 1.1.4 APIs (``ft.Button``, ``ft.Colors``, ``ft.Icons``, ...).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

import flet as ft

from core import theme
from modules.master_data.master_state import (
    ENTITY_LABELS,
    ENTITY_MATERIALS,
    ENTITY_ORDER,
    ENTITY_PARTNERS,
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    FIELD_MATERIAL_CODE,
    FIELD_MATERIAL_NAME,
    FIELD_MATERIAL_UNIT,
    FIELD_PARTNER_ADDRESS,
    FIELD_PARTNER_CODE,
    FIELD_PARTNER_NAME,
    FIELD_PARTNER_TYPE,
    FIELD_VEHICLE_PARTNER_ID,
    FIELD_VEHICLE_PLATE,
    FIELD_VEHICLE_TARE,
    FIELD_VEHICLE_TYPE_ID,
    FIELD_VEHICLE_TYPE_MAX_TARE,
    FIELD_VEHICLE_TYPE_MIN_TARE,
    FIELD_VEHICLE_TYPE_NAME,
    MasterDataState,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import
    from modules.master_data.master_coordinator import MasterDataCoordinator

__all__ = ["MasterDataView"]

SCREEN_TITLE: Final = "Master Data"
SCREEN_SUBTITLE: Final = (
    "Kelola data kendaraan, jenis armada, relasi customer/supplier, dan material. "
    "Penghapusan data hanya dapat dilakukan oleh Admin atau Supervisor."
)
ADD_LABEL: Final = "Tambah"
EDIT_LABEL: Final = "Ubah"
DELETE_LABEL: Final = "Hapus"
RELOAD_LABEL: Final = "Muat Ulang"
SAVE_LABEL: Final = "Simpan"
SAVING_LABEL: Final = "Menyimpan..."
CANCEL_LABEL: Final = "Batal"
DELETE_CONFIRM_TITLE: Final = "Hapus Data"
DELETE_CONFIRM_ACTION: Final = "Hapus"
PLATE_SEARCH_LABEL: Final = "Cari Nomor Polisi"
PLATE_SEARCH_HINT: Final = "Ketik awal plat, contoh L12 atau B9"
SUGGESTIONS_TITLE: Final = "Saran Plat Nomor (Master Data & Riwayat)"
EMPTY_TABLE_TEXT: Final = "Belum ada data. Klik Tambah untuk menambah data baru."
FORM_ERROR_FALLBACK: Final = "Periksa kembali data yang dimasukkan."

ENTITY_ICONS: Final[dict[str, str]] = {
    ENTITY_VEHICLES: "LOCAL_SHIPPING",
    ENTITY_VEHICLE_TYPES: "CATEGORY",
    ENTITY_PARTNERS: "HANDSHAKE",
    ENTITY_MATERIALS: "INVENTORY_2",
}

COLUMN_TITLES: Final[dict[str, tuple[str, ...]]] = {
    ENTITY_VEHICLES: (
        "No. Polisi",
        "Jenis Armada",
        "Tara Standar",
        "Relasi Default",
    ),
    ENTITY_VEHICLE_TYPES: ("Jenis Armada", "Rentang Berat Kosong"),
    ENTITY_PARTNERS: ("Kode", "Nama", "Jenis", "Alamat"),
    ENTITY_MATERIALS: ("Kode", "Nama", "Satuan"),
}

NUMERIC_FIELDS: Final[frozenset[str]] = frozenset(
    {
        FIELD_VEHICLE_TARE,
        FIELD_VEHICLE_TYPE_MIN_TARE,
        FIELD_VEHICLE_TYPE_MAX_TARE,
    }
)

TEXT_FIELD_SPECS: Final[dict[str, tuple[str, str, str, str]]] = {
    FIELD_VEHICLE_PLATE: (
        "Nomor Polisi",
        "L 1234 AB",
        "LOCAL_SHIPPING",
        ENTITY_VEHICLES,
    ),
    FIELD_VEHICLE_TARE: (
        "Berat Tara Standar (kg)",
        "8500",
        "SCALE",
        ENTITY_VEHICLES,
    ),
    FIELD_VEHICLE_TYPE_NAME: (
        "Nama Jenis Armada",
        "Tronton",
        "CATEGORY",
        ENTITY_VEHICLE_TYPES,
    ),
    FIELD_VEHICLE_TYPE_MIN_TARE: (
        "Batas Bawah Berat Kosong (kg)",
        "7000",
        "SCALE",
        ENTITY_VEHICLE_TYPES,
    ),
    FIELD_VEHICLE_TYPE_MAX_TARE: (
        "Batas Atas Berat Kosong (kg)",
        "12000",
        "SCALE",
        ENTITY_VEHICLE_TYPES,
    ),
    FIELD_PARTNER_CODE: ("Kode Relasi", "CUST-001", "QR_CODE", ENTITY_PARTNERS),
    FIELD_PARTNER_NAME: (
        "Nama Relasi",
        "PT Sumber Makmur",
        "BUSINESS",
        ENTITY_PARTNERS,
    ),
    FIELD_PARTNER_ADDRESS: (
        "Alamat (opsional)",
        "Jl. Raya 1",
        "PLACE",
        ENTITY_PARTNERS,
    ),
    FIELD_MATERIAL_CODE: ("Kode Material", "MTL-001", "QR_CODE", ENTITY_MATERIALS),
    FIELD_MATERIAL_NAME: ("Nama Material", "Pasir", "INVENTORY_2", ENTITY_MATERIALS),
    FIELD_MATERIAL_UNIT: ("Satuan", "kg", "STRAIGHTEN", ENTITY_MATERIALS),
}

DROPDOWN_SPECS: Final[dict[str, str]] = {
    FIELD_VEHICLE_TYPE_ID: "Jenis Armada",
    FIELD_VEHICLE_PARTNER_ID: "Relasi Default",
    FIELD_PARTNER_TYPE: "Jenis Relasi",
}


class MasterDataView:
    """Builds the Master Data panel, the editor dialog, and the delete dialog."""

    def __init__(
        self,
        state: MasterDataState,
        coordinator: MasterDataCoordinator,
    ) -> None:
        self.state = state
        self.coordinator = coordinator

        self._entity_buttons: dict[str, ft.Button] = {
            entity: ft.Button(
                content=ENTITY_LABELS[entity],
                icon=getattr(ft.Icons, ENTITY_ICONS[entity]),
                on_click=lambda event, key=entity: self._handle_entity_click(key),
            )
            for entity in ENTITY_ORDER
        }

        self._fields: dict[str, ft.TextField] = {}
        for name, (label, hint, icon_name, _entity) in TEXT_FIELD_SPECS.items():
            self._fields[name] = ft.TextField(
                label=label,
                hint_text=hint,
                border=ft.OutlineInputBorder(),
                prefix_icon=getattr(ft.Icons, icon_name),
                keyboard_type=(
                    ft.KeyboardType.NUMBER if name in NUMERIC_FIELDS else None
                ),
                on_change=lambda event, field=name: self._handle_form_input(field),
                expand=True,
            )

        self._dropdowns: dict[str, ft.Dropdown] = {
            name: ft.Dropdown(
                label=label,
                border=ft.OutlineInputBorder(),
                on_select=lambda event, field=name: self._handle_form_input(field),
                expand=True,
            )
            for name, label in DROPDOWN_SPECS.items()
        }

        self._plate_field = ft.TextField(
            label=PLATE_SEARCH_LABEL,
            hint_text=PLATE_SEARCH_HINT,
            border=ft.OutlineInputBorder(),
            prefix_icon=ft.Icons.SEARCH,
            on_change=lambda event: self._handle_plate_change(),
            width=320,
        )
        self._suggestions_row = ft.Row(
            controls=[],
            spacing=theme.SPACING_SM,
            wrap=True,
        )
        self._suggestions_title = ft.Text(
            SUGGESTIONS_TITLE,
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )

        self._table = ft.DataTable(
            columns=[],
            rows=[],
            heading_row_color=theme.HIGHLIGHT_BACKGROUND_COLOR,
            column_spacing=theme.SPACING_LG,
            expand=True,
        )
        self._table_host = ft.Container(content=self._table, expand=True)
        self._empty_text = ft.Text(
            EMPTY_TABLE_TEXT,
            size=theme.FONT_SIZE_BODY,
            color=theme.MUTED_TEXT_COLOR,
            visible=False,
        )

        self._add_button = ft.Button(
            content=ADD_LABEL,
            icon=ft.Icons.ADD,
            on_click=self._handle_add,
        )
        self._edit_button = ft.Button(
            content=EDIT_LABEL,
            icon=ft.Icons.EDIT,
            on_click=self._handle_edit,
        )
        self._delete_button = ft.Button(
            content=DELETE_LABEL,
            icon=ft.Icons.DELETE_OUTLINE,
            on_click=self._handle_delete,
        )
        self._reload_button = ft.Button(
            content=RELOAD_LABEL,
            icon=ft.Icons.REFRESH,
            on_click=self._handle_reload,
        )
        self._progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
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
        self._busy_hint = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.MUTED_TEXT_COLOR,
        )

        self._form_dialog: ft.AlertDialog | None = None
        self._form_error_text = ft.Text(
            "",
            size=theme.FONT_SIZE_CAPTION,
            color=theme.DANGER_COLOR,
            visible=False,
        )
        self._form_save_button = ft.Button(
            content=SAVE_LABEL,
            icon=ft.Icons.SAVE,
            on_click=self._handle_form_submit,
        )
        self._form_progress = ft.ProgressRing(
            width=16,
            height=16,
            stroke_width=2,
            visible=False,
        )
        self._delete_dialog: ft.AlertDialog | None = None
        self._root: ft.Control | None = None

    # ------------------------------------------------------------------
    # Controls exposed for the coordinator and the tests
    # ------------------------------------------------------------------
    @property
    def root(self) -> ft.Control | None:
        """The control returned by the last :meth:`build_panel` call."""
        return self._root

    @property
    def table(self) -> ft.DataTable:
        """The active entity table."""
        return self._table

    @property
    def add_button(self) -> ft.Button:
        """The ``Tambah`` button reflecting ``state.can_create``."""
        return self._add_button

    @property
    def edit_button(self) -> ft.Button:
        """The ``Ubah`` button reflecting ``state.can_edit``."""
        return self._edit_button

    @property
    def delete_button(self) -> ft.Button:
        """The ``Hapus`` button reflecting ``state.can_request_delete``."""
        return self._delete_button

    @property
    def reload_button(self) -> ft.Button:
        """The ``Muat Ulang`` button."""
        return self._reload_button

    @property
    def plate_field(self) -> ft.TextField:
        """The hybrid plate number search input."""
        return self._plate_field

    @property
    def suggestions_row(self) -> ft.Row:
        """The row holding one button per plate suggestion."""
        return self._suggestions_row

    @property
    def error_text(self) -> ft.Text:
        """The red error banner."""
        return self._error_text

    @property
    def form_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_form_dialog` call."""
        return self._form_dialog

    @property
    def delete_dialog(self) -> ft.AlertDialog | None:
        """The dialog returned by the last :meth:`build_delete_dialog` call."""
        return self._delete_dialog

    @property
    def form_save_button(self) -> ft.Button:
        """The submit button of the editor dialog."""
        return self._form_save_button

    def entity_button(self, entity: str) -> ft.Button:
        """Return the tab button of ``entity``."""
        return self._entity_buttons[entity]

    def form_field(self, name: str) -> ft.TextField:
        """Return one editor text input by field name."""
        return self._fields[name]

    def form_dropdown(self, name: str) -> ft.Dropdown:
        """Return one editor dropdown by field name."""
        return self._dropdowns[name]

    # ------------------------------------------------------------------
    # Panel builder
    # ------------------------------------------------------------------
    def build_panel(self) -> ft.Control:
        """Build the whole Master Data screen from the current state."""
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
                    self._build_entity_tabs(),
                    self._build_plate_search(),
                    self._build_table_section(),
                    self._build_actions(),
                ],
                spacing=theme.SPACING_MD,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )
        self.refresh()
        return self._root

    def _build_entity_tabs(self) -> ft.Control:
        """The four entity tabs rendered as one button per table."""
        return ft.Row(
            controls=[self._entity_buttons[entity] for entity in ENTITY_ORDER],
            spacing=theme.SPACING_SM,
            wrap=True,
        )

    def _build_plate_search(self) -> ft.Control:
        """Hybrid plate search plus its suggestion buttons."""
        return ft.Column(
            controls=[
                self._plate_field,
                self._suggestions_title,
                self._suggestions_row,
            ],
            spacing=theme.SPACING_XS,
        )

    def _build_table_section(self) -> ft.Control:
        """White card holding the data table of the active entity."""
        return ft.Container(
            bgcolor=theme.SURFACE_BACKGROUND_COLOR,
            border_radius=theme.RADIUS_MD,
            border=ft.Border.all(1, theme.BORDER_COLOR),
            padding=ft.Padding.all(theme.SPACING_MD),
            expand=True,
            content=ft.Column(
                controls=[self._table_host, self._empty_text],
                spacing=theme.SPACING_SM,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
        )

    def _build_actions(self) -> ft.Control:
        """Add / edit / delete / reload buttons plus the busy indicator."""
        return ft.Row(
            controls=[
                self._add_button,
                self._edit_button,
                self._delete_button,
                self._reload_button,
                self._progress,
                self._busy_hint,
            ],
            spacing=theme.SPACING_SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
        )


    # ------------------------------------------------------------------
    # State driven refresh (never calls update() itself)
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Repaint tabs, table, buttons, and messages from the state."""
        state = self.state
        for entity, button in self._entity_buttons.items():
            active = entity == state.active_entity
            button.disabled = state.is_busy
            button.icon = getattr(ft.Icons, "CHECK" if active else ENTITY_ICONS[entity])

        self._table.columns = [
            ft.DataColumn(ft.Text(title, weight=ft.FontWeight.BOLD))
            for title in COLUMN_TITLES[state.active_entity]
        ]
        self._table.rows = [self._build_row(row) for row in state.active_rows]
        self._empty_text.visible = state.active_row_count == 0
        self._empty_text.value = (
            f"Belum ada data {state.entity_label.lower()}. "
            "Klik Tambah untuk menambah data baru."
        )

        self._add_button.disabled = not state.can_create
        self._edit_button.disabled = not state.can_edit
        self._delete_button.disabled = not state.can_request_delete
        self._delete_button.tooltip = (
            DELETE_LABEL
            if state.can_delete
            else "Hanya Admin/Supervisor yang dapat menghapus data."
        )
        self._reload_button.disabled = state.is_busy
        self._progress.visible = state.is_busy
        self._busy_hint.value = (
            f"Memuat data {state.entity_label.lower()}..." if state.is_loading else ""
        )
        self._error_text.value = state.error_message
        self._error_text.visible = bool(state.error_message)
        self._success_text.value = state.success_message
        self._success_text.visible = bool(state.success_message)

        self._plate_field.visible = state.is_plate_suggest_visible
        self._plate_field.value = state.plate_query
        self._plate_field.disabled = state.is_busy
        self._suggestions_title.visible = state.has_suggestions
        self._suggestions_row.controls = [
            ft.Button(
                content=suggestion.label,
                icon=(
                    ft.Icons.HISTORY
                    if suggestion.is_from_history
                    else ft.Icons.LOCAL_SHIPPING
                ),
                on_click=lambda event, plate=suggestion.plate_number: (
                    self._handle_suggestion_click(plate)
                ),
            )
            for suggestion in state.plate_suggestions
        ]

    def _build_row(self, row: object) -> ft.DataRow:
        """Build one selectable ``DataRow`` from a state row dataclass."""
        entity = self.state.active_entity
        return ft.DataRow(
            cells=[
                ft.DataCell(ft.Text(text)) for text in self._row_cells(entity, row)
            ],
            selected=getattr(row, "id", None) == self.state.selected_id,
            on_select_change=lambda event, item=row: self._handle_row_select(
                getattr(item, "id", 0),
                str(getattr(item, "display_label", "")),
            ),
        )

    @staticmethod
    def _row_cells(entity: str, row: object) -> tuple[str, ...]:
        """Return the visible cell texts of ``row``."""
        if entity == ENTITY_VEHICLES:
            return (
                str(getattr(row, "plate_number", "")),
                str(getattr(row, "vehicle_type_display", "")),
                str(getattr(row, "tare_display", "")),
                str(getattr(row, "partner_name", "") or "-"),
            )
        if entity == ENTITY_VEHICLE_TYPES:
            return (
                str(getattr(row, "name", "")),
                str(getattr(row, "tare_range_display", "")),
            )
        if entity == ENTITY_PARTNERS:
            return (
                str(getattr(row, "code", "")),
                str(getattr(row, "name", "")),
                str(getattr(row, "partner_type_label", "")),
                str(getattr(row, "address", "") or "-"),
            )
        return (
            str(getattr(row, "code", "")),
            str(getattr(row, "name", "")),
            str(getattr(row, "unit", "")),
        )


    # ------------------------------------------------------------------
    # Editor dialog
    # ------------------------------------------------------------------
    def build_form_dialog(self) -> ft.AlertDialog:
        """Build the editor dialog of ``state.form_entity``."""
        state = self.state
        self._fill_form_controls(state.form_entity)
        self._form_dialog = ft.AlertDialog(
            modal=True,
            title=state.form_title,
            content=ft.Column(
                controls=[
                    *self._form_controls(state.form_entity),
                    self._form_error_text,
                ],
                spacing=theme.SPACING_SM,
                tight=True,
                width=460,
                scroll=ft.ScrollMode.AUTO,
            ),
            actions=[
                ft.Button(content=CANCEL_LABEL, on_click=self._handle_form_cancel),
                self._form_save_button,
                self._form_progress,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.refresh_form_dialog()
        return self._form_dialog

    @staticmethod
    def _form_field_names(entity: str) -> tuple[str, ...]:
        """Return the field keys rendered for ``entity``."""
        if entity == ENTITY_VEHICLES:
            return (
                FIELD_VEHICLE_PLATE,
                FIELD_VEHICLE_TYPE_ID,
                FIELD_VEHICLE_TARE,
                FIELD_VEHICLE_PARTNER_ID,
            )
        if entity == ENTITY_VEHICLE_TYPES:
            return (
                FIELD_VEHICLE_TYPE_NAME,
                FIELD_VEHICLE_TYPE_MIN_TARE,
                FIELD_VEHICLE_TYPE_MAX_TARE,
            )
        if entity == ENTITY_PARTNERS:
            return (
                FIELD_PARTNER_CODE,
                FIELD_PARTNER_NAME,
                FIELD_PARTNER_TYPE,
                FIELD_PARTNER_ADDRESS,
            )
        return (FIELD_MATERIAL_CODE, FIELD_MATERIAL_NAME, FIELD_MATERIAL_UNIT)

    def _form_controls(self, entity: str) -> list[ft.Control]:
        """Return the inputs of ``entity`` in form order."""
        return [
            self._input_control(name) for name in self._form_field_names(entity)
        ]

    def _input_control(self, name: str) -> ft.Control:
        """Return the text field or dropdown registered as ``name``."""
        if name in self._dropdowns:
            return self._dropdowns[name]
        return self._fields[name]

    def _fill_form_controls(self, entity: str) -> None:
        """Apply the dropdown options and the values of ``entity``."""
        state = self.state
        self._dropdowns[FIELD_VEHICLE_TYPE_ID].options = [
            ft.DropdownOption(key=choice.key, text=choice.label)
            for choice in state.vehicle_type_choices
        ]
        self._dropdowns[FIELD_VEHICLE_PARTNER_ID].options = [
            ft.DropdownOption(key=choice.key, text=choice.label)
            for choice in state.partner_choices
        ]
        self._dropdowns[FIELD_PARTNER_TYPE].options = [
            ft.DropdownOption(key=value, text=value)
            for value in ("CUSTOMER", "SUPPLIER", "BOTH")
        ]
        for name in self._form_field_names(entity):
            self._input_control(name).value = state.form_value(name)

    def refresh_form_dialog(self) -> None:
        """Repaint the editor dialog from the current state."""
        state = self.state
        self._form_save_button.disabled = state.is_saving
        self._form_save_button.content = (
            SAVING_LABEL if state.is_saving else SAVE_LABEL
        )
        self._form_progress.visible = state.is_saving
        for field in self._fields.values():
            field.disabled = state.is_saving
        for dropdown in self._dropdowns.values():
            dropdown.disabled = state.is_saving
        self._form_error_text.value = (
            state.form_error_message or FORM_ERROR_FALLBACK
        )
        self._form_error_text.visible = bool(state.form_error_message)

    # ------------------------------------------------------------------
    # Delete confirmation dialog
    # ------------------------------------------------------------------
    def build_delete_dialog(self) -> ft.AlertDialog:
        """Build the ``Hapus Data`` confirmation dialog."""
        state = self.state
        self._delete_dialog = ft.AlertDialog(
            modal=True,
            title=DELETE_CONFIRM_TITLE,
            content=ft.Text(
                "Yakin ingin menghapus "
                f"{state.pending_delete_label or 'data ini'}? "
                "Data yang sudah dihapus tidak dapat dikembalikan."
            ),
            actions=[
                ft.Button(content=CANCEL_LABEL, on_click=self._handle_delete_cancel),
                ft.Button(
                    content=DELETE_CONFIRM_ACTION,
                    icon=ft.Icons.DELETE_FOREVER,
                    on_click=self._handle_delete_confirm,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        return self._delete_dialog


    # ------------------------------------------------------------------
    # Event delegation to the coordinator
    # ------------------------------------------------------------------
    def _handle_entity_click(self, entity: str) -> None:
        """Delegate an entity tab click to the coordinator."""
        self.coordinator.select_entity(entity)

    def _handle_row_select(self, row_id: int, label: str) -> None:
        """Delegate a table row selection to the coordinator."""
        self.coordinator.select_row(row_id, label)

    def _handle_plate_change(self) -> None:
        """Delegate a plate number edit to the coordinator."""
        self.coordinator.update_plate_query(self._plate_field.value)

    def _handle_suggestion_click(self, plate_number: str) -> None:
        """Delegate a suggestion click to the coordinator."""
        self.coordinator.apply_plate_suggestion(plate_number)

    def _handle_add(self, event: object | None = None) -> None:
        """Delegate the ``Tambah`` click to the coordinator."""
        self.coordinator.open_create_form()

    def _handle_edit(self, event: object | None = None) -> None:
        """Delegate the ``Ubah`` click to the coordinator."""
        self.coordinator.open_edit_form()

    def _handle_delete(self, event: object | None = None) -> None:
        """Delegate the ``Hapus`` click to the coordinator."""
        self.coordinator.open_delete_dialog()

    def _handle_reload(self, event: object | None = None) -> None:
        """Delegate the ``Muat Ulang`` click to the coordinator."""
        self.coordinator.reload_data()

    def _handle_form_input(self, name: str) -> None:
        """Delegate one editor edit to the coordinator."""
        self.coordinator.update_form_input(name, self._input_control(name).value)

    def _handle_form_submit(self, event: object | None = None) -> None:
        """Delegate the editor submit to the coordinator."""
        self.coordinator.submit_form()

    def _handle_form_cancel(self, event: object | None = None) -> None:
        """Delegate the editor cancel to the coordinator."""
        self.coordinator.cancel_form()

    def _handle_delete_confirm(self, event: object | None = None) -> None:
        """Delegate the deletion confirmation to the coordinator."""
        self.coordinator.confirm_delete()

    def _handle_delete_cancel(self, event: object | None = None) -> None:
        """Delegate the deletion cancel to the coordinator."""
        self.coordinator.cancel_delete()
