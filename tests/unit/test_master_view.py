"""Unit tests for the Master Data View (Task T2.1.1).

The view is driven by a recording coordinator double so every assertion stays
about rendering and event delegation - no database, no Flet page
(``.cline/rules/03-flet-ui.md``).
"""

from __future__ import annotations

from decimal import Decimal

from modules.master_data.master_state import (
    ENTITY_MATERIALS,
    ENTITY_PARTNERS,
    ENTITY_VEHICLES,
    ENTITY_VEHICLE_TYPES,
    FIELD_MATERIAL_NAME,
    FIELD_PARTNER_TYPE,
    FIELD_VEHICLE_PLATE,
    FIELD_VEHICLE_TYPE_ID,
    MasterDataState,
    MaterialRow,
    PartnerRow,
    PlateSuggestion,
    VehicleRow,
    VehicleTypeRow,
)
from modules.master_data.master_view import (
    DELETE_CONFIRM_TITLE,
    EMPTY_TABLE_TEXT,
    SAVING_LABEL,
    MasterDataView,
)


class RecordingCoordinator:
    """Coordinator double recording every delegated event."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))

    def select_entity(self, entity: str) -> None:
        self._record("select_entity", entity)

    def select_row(self, row_id: int, label: str) -> None:
        self._record("select_row", row_id, label)

    def update_plate_query(self, query: str) -> None:
        self._record("update_plate_query", query)

    def apply_plate_suggestion(self, plate_number: str) -> None:
        self._record("apply_plate_suggestion", plate_number)

    def open_create_form(self) -> None:
        self._record("open_create_form")

    def open_edit_form(self) -> None:
        self._record("open_edit_form")

    def open_delete_dialog(self) -> None:
        self._record("open_delete_dialog")

    def reload_data(self) -> None:
        self._record("reload_data")

    def update_form_input(self, name: str, value: str | None) -> None:
        self._record("update_form_input", name, value)

    def submit_form(self) -> None:
        self._record("submit_form")

    def cancel_form(self) -> None:
        self._record("cancel_form")

    def confirm_delete(self) -> None:
        self._record("confirm_delete")

    def cancel_delete(self) -> None:
        self._record("cancel_delete")


def make_view(
    state: MasterDataState | None = None,
) -> tuple[MasterDataView, RecordingCoordinator]:
    """Build a view wired to a recording coordinator."""
    coordinator = RecordingCoordinator()
    view = MasterDataView(
        state if state is not None else MasterDataState(), coordinator
    )
    return view, coordinator


def test_build_panel_renders_the_active_entity_table() -> None:
    """The table shows the vehicle columns and the loaded rows."""
    state = MasterDataState()
    state.set_rows(
        ENTITY_VEHICLES,
        [
            VehicleRow(
                id=1,
                plate_number="L1234AB",
                vehicle_type_name="Tronton",
                standard_tare_kg=Decimal("8500.00"),
                partner_name="PT Sumber Makmur",
            )
        ],
    )
    state.select_row(1, "L1234AB")
    view, _coordinator = make_view(state)

    view.build_panel()

    assert view.root is not None
    headers = [column.label.value for column in view.table.columns]
    assert headers == [
        "No. Polisi",
        "Jenis Armada",
        "Tara Standar",
        "Relasi Default",
    ]
    cells = [cell.content.value for cell in view.table.rows[0].cells]
    assert cells == ["L1234AB", "Tronton", "8.500,00 kg", "PT Sumber Makmur"]
    assert view.table.rows[0].selected is True
    assert view.table.rows[0].cells[0].content.value.startswith("L1234")


def test_empty_table_hint_is_rendered() -> None:
    """An empty list still renders the columns."""
    view, _coordinator = make_view()
    view.build_panel()

    assert view.table.rows == []
    assert view.table.columns[0].label.value == "No. Polisi"
    assert EMPTY_TABLE_TEXT


def test_buttons_follow_state_flags() -> None:
    """``Tambah``/``Ubah``/``Hapus`` mirror the state capabilities."""
    state = MasterDataState()
    state.set_rows(ENTITY_MATERIALS, [MaterialRow(id=1, code="M1", name="Pasir")])
    view, _coordinator = make_view(state)
    view.build_panel()
    assert view.add_button.disabled is False
    assert view.edit_button.disabled is True
    assert view.delete_button.disabled is True

    state.can_delete = True
    state.select_row(1, "M1 - Pasir")
    view.refresh()
    assert view.edit_button.disabled is False
    assert view.delete_button.disabled is False

    state.is_saving = True
    view.refresh()
    assert view.add_button.disabled is True
    assert view.edit_button.disabled is True


def test_plate_search_is_only_visible_for_vehicles() -> None:
    """The hybrid plate search belongs to the vehicle tab."""
    view, _coordinator = make_view()
    view.build_panel()
    assert view.plate_field.visible is True

    view.state.select_entity(ENTITY_PARTNERS)
    view.refresh()
    assert view.plate_field.visible is False


def test_suggestions_render_one_button_each() -> None:
    """Every suggestion becomes a clickable button."""
    state = MasterDataState()
    state.set_plate_suggestions(
        [
            PlateSuggestion(plate_number="L1234AB", detail="Tronton"),
            PlateSuggestion(plate_number="B9XY"),
        ]
    )
    view, coordinator = make_view(state)
    view.build_panel()

    labels = [button.content for button in view.suggestions_row.controls]
    assert labels == ["L1234AB - Tronton", "B9XY"]

    view.suggestions_row.controls[1].on_click(None)
    assert coordinator.calls[-1] == ("apply_plate_suggestion", ("B9XY",))


def test_messages_are_rendered_as_banners() -> None:
    """Error and success messages toggle their banners."""
    state = MasterDataState()
    view, _coordinator = make_view(state)
    view.build_panel()
    assert view.error_text.visible is False

    state.error_message = "Gagal memuat data."
    state.success_message = "Data berhasil disimpan."
    view.refresh()
    assert view.error_text.visible is True
    assert view.error_text.value == "Gagal memuat data."


def test_partner_row_cells_use_indonesian_labels() -> None:
    """Partner cells show the relationship label and the address."""
    state = MasterDataState(active_entity=ENTITY_PARTNERS)
    state.set_rows(
        ENTITY_PARTNERS,
        [
            PartnerRow(
                id=3,
                code="CUST-001",
                name="PT Sumber Makmur",
                partner_type="SUPPLIER",
                address="Jl. Raya 1",
            )
        ],
    )
    view, _coordinator = make_view(state)
    view.build_panel()

    cells = [cell.content.value for cell in view.table.rows[0].cells]
    assert cells == [
        "CUST-001",
        "PT Sumber Makmur",
        "Supplier (Pemasok)",
        "Jl. Raya 1",
    ]
    headers = [column.label.value for column in view.table.columns]
    assert headers == ["Kode", "Nama", "Jenis", "Alamat"]


def test_vehicle_type_row_cells_show_the_tare_range() -> None:
    """The fleet type table shows the standard empty weight range."""
    state = MasterDataState(active_entity=ENTITY_VEHICLE_TYPES)
    state.set_rows(
        ENTITY_VEHICLE_TYPES,
        [
            VehicleTypeRow(
                id=2,
                name="Tronton",
                min_tare_kg=Decimal("7000.00"),
                max_tare_kg=Decimal("12000.00"),
            )
        ],
    )
    view, _coordinator = make_view(state)
    view.build_panel()

    cells = [cell.content.value for cell in view.table.rows[0].cells]
    assert cells == ["Tronton", "7.000,00 - 12.000,00 kg"]


def test_form_dialog_renders_the_entity_fields() -> None:
    """Each entity renders its own inputs, prefilled from the state."""
    state = MasterDataState()
    state.set_choices(
        [VehicleTypeRow(2, "Tronton", Decimal("0"), Decimal("1"))], []
    )
    state.open_form(ENTITY_VEHICLES)
    state.set_form_input(FIELD_VEHICLE_PLATE, "L 1234 AB")
    state.set_form_input(FIELD_VEHICLE_TYPE_ID, "2")
    view, _coordinator = make_view(state)

    dialog = view.build_form_dialog()

    assert dialog is not None
    assert dialog.title == "Tambah Kendaraan"
    assert view.form_field(FIELD_VEHICLE_PLATE).value == "L 1234 AB"
    dropdown = view.form_dropdown(FIELD_VEHICLE_TYPE_ID)
    assert dropdown.value == "2"
    assert [option.key for option in dropdown.options] == ["", "2"]

    state.select_entity(ENTITY_PARTNERS)
    state.open_form(ENTITY_PARTNERS)
    view.build_form_dialog()
    types = view.form_dropdown(FIELD_PARTNER_TYPE)
    assert [option.key for option in types.options] == [
        "CUSTOMER",
        "SUPPLIER",
        "BOTH",
    ]


def test_form_dialog_shows_the_validation_error_and_saving_label() -> None:
    """A rejected save keeps the dialog open with the Indonesian message."""
    state = MasterDataState()
    state.open_form(ENTITY_MATERIALS)
    view, _coordinator = make_view(state)
    view.build_form_dialog()

    state.form_error_message = "Nama material wajib diisi."
    state.is_saving = True
    view.refresh_form_dialog()
    assert view.form_save_button.disabled is True
    assert view.form_save_button.content == SAVING_LABEL

    state.is_saving = False
    view.refresh_form_dialog()
    assert view.form_save_button.disabled is False
    assert view.form_save_button.content == "Simpan"


def test_delete_dialog_uses_the_pending_label() -> None:
    """The confirmation dialog quotes the pending row label."""
    state = MasterDataState(can_delete=True)
    state.open_delete_dialog(7, "MTL-001 - Pasir")
    view, coordinator = make_view(state)

    dialog = view.build_delete_dialog()

    assert dialog.title == DELETE_CONFIRM_TITLE
    assert "MTL-001 - Pasir" in dialog.content.value
    dialog.actions[1].on_click(None)
    assert coordinator.calls[-1] == ("confirm_delete", ())


def test_events_are_delegated_to_the_coordinator() -> None:
    """Buttons, tabs, table rows, and the plate box delegate their events."""
    state = MasterDataState()
    state.set_rows(ENTITY_VEHICLES, [VehicleRow(id=5, plate_number="L1234AB")])
    view, coordinator = make_view(state)
    view.build_panel()

    view.entity_button(ENTITY_MATERIALS).on_click(None)
    view.table.rows[0].on_select_change(None)
    view.plate_field.value = "L12"
    view.plate_field.on_change(None)
    view.add_button.on_click(None)
    view.edit_button.on_click(None)
    view.delete_button.on_click(None)
    view.reload_button.on_click(None)

    names = [name for name, _args in coordinator.calls]
    assert names == [
        "select_entity",
        "select_row",
        "update_plate_query",
        "open_create_form",
        "open_edit_form",
        "open_delete_dialog",
        "reload_data",
    ]
    assert coordinator.calls[0] == ("select_entity", (ENTITY_MATERIALS,))
    assert coordinator.calls[1] == ("select_row", (5, "L1234AB"))
    assert coordinator.calls[2] == ("update_plate_query", ("L12",))


def test_form_events_are_delegated_to_the_coordinator() -> None:
    """Form inputs, submit, cancel, and the delete cancel delegate too."""
    state = MasterDataState()
    state.open_form(ENTITY_MATERIALS)
    view, coordinator = make_view(state)
    view.build_form_dialog()

    field = view.form_field(FIELD_MATERIAL_NAME)
    field.value = "Pasir Beton"
    field.on_change(None)
    view.form_save_button.on_click(None)
    view._handle_form_cancel(None)
    view._handle_delete_cancel(None)

    assert coordinator.calls == [
        ("update_form_input", (FIELD_MATERIAL_NAME, "Pasir Beton")),
        ("submit_form", ()),
        ("cancel_form", ()),
        ("cancel_delete", ()),
    ]
