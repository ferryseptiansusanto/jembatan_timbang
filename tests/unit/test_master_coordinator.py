"""Unit tests for ``MasterDataCoordinator`` (Task T2.1.1).

``FakePage`` runs every scheduled task synchronously, so these cases exercise
the full event -> Logic -> state -> repaint cycle without a real window and
without a database (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from core import permissions
from core.app_coordinator import AppCoordinator
from core.exceptions import DatabaseError
from modules.master_data.master_coordinator import (
    DELETE_FORBIDDEN_MESSAGE,
    LOAD_FAILED_MESSAGE,
    SAVE_FAILED_MESSAGE,
    MasterDataCoordinator,
)
from modules.master_data.master_state import (
    ENTITY_VEHICLES,
    FIELD_VEHICLE_PLATE,
    MasterDataState,
    PlateSuggestion,
    VehicleRow,
)
from tests.fakes import FakePage


class StubMasterLogic:
    """Duck typed replacement for ``MasterDataLogic``."""

    def __init__(self, state: MasterDataState) -> None:
        self.state = state
        self.load_calls = 0
        self.save_calls: list[tuple[str, dict[str, str], int | None]] = []
        self.delete_calls: list[tuple[str, int]] = []
        self.suggest_calls: list[str | None] = []
        self.role: str | None = None
        self.user_id: int | None = None
        self.save_result = True
        self.save_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.load_error: Exception | None = None

    def apply_role(self, role: str | None, user_id: int | None = None) -> None:
        self.role = role
        self.user_id = user_id
        self.state.can_delete = permissions.can_delete_master_data(role)

    def load_all(self) -> None:
        self.load_calls += 1
        if self.load_error is not None:
            raise self.load_error
        self.state.set_rows(
            ENTITY_VEHICLES, [VehicleRow(id=1, plate_number="L1234AB")]
        )
        self.state.set_choices([], [])

    def suggest_plate_numbers(self, query: str | None) -> list[PlateSuggestion]:
        self.suggest_calls.append(query)
        suggestions = (
            [PlateSuggestion(plate_number="L1234AB")]
            if (query or "").strip()
            else []
        )
        self.state.set_plate_suggestions(suggestions)
        return suggestions

    def save_entity(
        self,
        entity: str,
        payload: dict[str, str],
        *,
        entity_id: int | None = None,
    ) -> bool:
        if self.save_error is not None:
            raise self.save_error
        self.save_calls.append((entity, dict(payload), entity_id))
        return self.save_result

    def delete_entity(self, entity: str, entity_id: int) -> bool:
        if self.delete_error is not None:
            raise self.delete_error
        self.delete_calls.append((entity, entity_id))
        return True

    def find_vehicle(self, plate_number: str | None) -> None:
        return None


@pytest.fixture
def master_state() -> MasterDataState:
    """Empty Master Data state."""
    return MasterDataState()


@pytest.fixture
def stub_master_logic(master_state: MasterDataState) -> StubMasterLogic:
    """Stub Logic layer sharing the fixture state."""
    return StubMasterLogic(master_state)


@pytest.fixture
def coordinator(
    app_coordinator: AppCoordinator,
    master_state: MasterDataState,
    stub_master_logic: StubMasterLogic,
) -> MasterDataCoordinator:
    """Coordinator wired to the fake shell and the stub Logic."""
    return MasterDataCoordinator(
        app_coordinator,
        state=master_state,
        logic=stub_master_logic,
    )


def sign_in(app: AppCoordinator, role: str) -> None:
    """Authenticate the fake shell with ``role``."""
    app.show_shell(full_name="Ferry", role=role, user_id=1)


def test_start_registers_the_menu_and_loads_data(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """Opening ``Master Data`` renders the panel and loads every table."""
    coordinator.start()
    sign_in(app_coordinator, permissions.ROLE_ADMIN)

    app_coordinator.open_menu(permissions.MENU_MASTER_DATA)

    assert stub_master_logic.load_calls == 1
    assert stub_master_logic.role == permissions.ROLE_ADMIN
    assert coordinator.state.can_delete is True
    assert coordinator.state.is_loading is False
    assert [row.plate_number for row in coordinator.state.vehicles] == ["L1234AB"]
    assert fake_page.updates > 0


def test_open_master_data_reports_a_load_failure(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
) -> None:
    """A database error becomes a friendly Indonesian banner."""
    stub_master_logic.load_error = DatabaseError("Koneksi terputus.")
    sign_in(app_coordinator, permissions.ROLE_ADMIN)

    coordinator.open_master_data()

    assert coordinator.state.error_message == "Koneksi terputus."
    assert coordinator.state.is_loading is False


def test_open_master_data_without_role_shows_a_locked_message(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    """Without an authenticated role the menu stays locked."""
    app_coordinator.state.sign_out()

    coordinator.open_master_data()

    assert fake_page.last_dialog is not None
    assert coordinator.state.is_loading is False



def test_select_entity_and_row_repaint(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    """Tab and row events land in the state and repaint the page."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    before = fake_page.updates

    coordinator.select_entity("unknown")
    assert fake_page.updates == before

    coordinator.select_entity("materials")
    coordinator.select_row(1, "M1 - Pasir")

    assert coordinator.state.active_entity == "materials"
    assert coordinator.state.selected_label == "M1 - Pasir"


def test_plate_query_publishes_suggestions(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
) -> None:
    """Typing a plate fragment refreshes the hybrid suggestions."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()

    coordinator.update_plate_query("L12")

    assert stub_master_logic.suggest_calls[-1] == "L12"
    assert coordinator.state.plate_query == "L12"
    assert coordinator.state.has_suggestions is True

    coordinator.apply_plate_suggestion("L1234AB")
    assert coordinator.state.plate_query == "L1234AB"
    assert coordinator.state.plate_suggestions == []
    assert coordinator.state.selected_id == 1


def test_open_create_form_shows_the_dialog(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    """``Tambah`` opens the editor with the default vehicle values."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()

    coordinator.open_create_form()

    assert coordinator.state.is_form_open is True
    assert coordinator.state.form_entity == ENTITY_VEHICLES
    assert fake_page.last_dialog is not None
    assert coordinator.view.form_dialog is fake_page.last_dialog


def test_open_edit_form_prefills_the_selected_row(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    """``Ubah`` prefills the editor with the selected row."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")

    coordinator.open_edit_form()

    assert coordinator.state.is_editing is True
    assert coordinator.state.form_title == "Ubah Kendaraan"
    assert coordinator.state.form_value(FIELD_VEHICLE_PLATE) == "L1234AB"


def test_update_form_input_and_cancel(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    """Editor edits are stored; cancel closes the dialog."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()

    coordinator.update_form_input(FIELD_VEHICLE_PLATE, "L 1234 AB")
    coordinator.update_form_input("unknown_field", "x")
    assert coordinator.state.form_value(FIELD_VEHICLE_PLATE) == "L 1234 AB"

    coordinator.cancel_form()
    assert coordinator.state.is_form_open is False
    assert fake_page.dialogs == []


def test_submit_form_saves_and_reloads(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """A successful save closes the dialog and reloads the tables."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()
    coordinator.update_form_input(FIELD_VEHICLE_PLATE, "b 9 xy")

    coordinator.submit_form()

    entity, payload, entity_id = stub_master_logic.save_calls[0]
    assert entity == ENTITY_VEHICLES
    assert payload[FIELD_VEHICLE_PLATE] == "b 9 xy"
    assert entity_id is None
    assert coordinator.state.is_form_open is False
    assert coordinator.state.is_saving is False
    assert stub_master_logic.load_calls == 2
    assert fake_page.dialogs == []


def test_submit_form_keeps_the_dialog_on_rejection(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """A rejected save keeps the dialog open with the message."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()
    stub_master_logic.save_result = False

    coordinator.submit_form()

    assert coordinator.state.is_form_open is True
    assert coordinator.state.is_saving is False
    assert fake_page.dialogs != []



def test_submit_form_reports_a_logic_error(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """An exception from the Logic layer never crashes the UI."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()
    stub_master_logic.save_error = DatabaseError("Koneksi terputus.")

    coordinator.submit_form()

    assert coordinator.state.form_error_message == "Koneksi terputus."
    assert coordinator.state.error_message == "Koneksi terputus."
    assert coordinator.state.is_saving is False
    assert fake_page.dialogs != []


def test_submit_form_uses_the_generic_message_for_unknown_errors(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
) -> None:
    """An unexpected bug is reported with the generic Indonesian text."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()
    stub_master_logic.save_error = RuntimeError("boom")

    coordinator.submit_form()

    assert coordinator.state.form_error_message == SAVE_FAILED_MESSAGE


def test_delete_flow_requires_a_privileged_role(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """An operator cannot even open the confirmation dialog."""
    sign_in(app_coordinator, permissions.ROLE_OPERATOR)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")

    coordinator.open_delete_dialog()

    assert coordinator.state.can_delete is False
    assert coordinator.state.is_delete_dialog_open is False
    assert stub_master_logic.delete_calls == []
    assert fake_page.last_dialog is not None
    assert DELETE_FORBIDDEN_MESSAGE


def test_delete_flow_confirms_and_reloads(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """Admin confirms the dialog: the row is deleted and the list reloaded."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")

    coordinator.open_delete_dialog()
    assert coordinator.state.is_delete_dialog_open is True
    assert fake_page.last_dialog is not None

    coordinator.confirm_delete()

    assert stub_master_logic.delete_calls == [(ENTITY_VEHICLES, 1)]
    assert coordinator.state.is_delete_dialog_open is False
    assert coordinator.state.is_deleting is False
    assert stub_master_logic.load_calls == 2
    assert fake_page.dialogs == []


def test_cancel_delete_keeps_the_row(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """Cancelling the confirmation deletes nothing."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")
    coordinator.open_delete_dialog()

    coordinator.cancel_delete()

    assert coordinator.state.is_delete_dialog_open is False
    assert stub_master_logic.delete_calls == []
    assert fake_page.dialogs == []


def test_delete_failure_reports_the_message(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
    fake_page: FakePage,
) -> None:
    """A Logic error during deletion becomes a friendly banner."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")
    coordinator.open_delete_dialog()
    stub_master_logic.delete_error = DatabaseError("Koneksi terputus.")

    coordinator.confirm_delete()

    assert coordinator.state.error_message == "Koneksi terputus."
    assert coordinator.state.is_deleting is False
    assert fake_page.dialogs == []


def test_reload_is_ignored_while_busy(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
) -> None:
    """``Muat Ulang`` never starts a second load."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.state.is_loading = True

    coordinator.reload_data()

    assert stub_master_logic.load_calls == 1


def test_load_failure_falls_back_to_the_generic_message(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    stub_master_logic: StubMasterLogic,
) -> None:
    """An unexpected error while loading shows the generic text."""
    stub_master_logic.load_error = RuntimeError("boom")
    sign_in(app_coordinator, permissions.ROLE_ADMIN)

    coordinator.open_master_data()

    assert coordinator.state.error_message == LOAD_FAILED_MESSAGE


def test_open_edit_form_without_selection_does_nothing(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    """``Ubah`` is a no-op without a selected row."""
    sign_in(app_coordinator, permissions.ROLE_ADMIN)
    coordinator.open_master_data()

    coordinator.open_edit_form()

    assert coordinator.state.is_form_open is False
    assert fake_page.dialogs == []


def test_current_identity_comes_from_the_shell(
    coordinator: MasterDataCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    """The coordinator forwards the shell identity to the Logic layer."""
    assert coordinator.current_user_id is None
    assert coordinator.current_role is None

    sign_in(app_coordinator, permissions.ROLE_SUPERVISOR)

    assert coordinator.current_user_id == 1
    assert coordinator.current_role == permissions.ROLE_SUPERVISOR


class StrictTaskPage(FakePage):
    """``FakePage`` that validates handlers like Flet 1.x ``page.run_task``.

    Flet 1.x rejects any handler that is not a coroutine function with
    ``TypeError("handler must be a coroutine function")``, so a plain
    ``lambda: self.perform_save(...)`` would crash the real application.
    """

    def run_task(
        self,
        handler: Callable[..., Awaitable[Any]],
        *args: Any,
    ) -> None:
        if not inspect.iscoroutinefunction(handler):
            raise TypeError("handler must be a coroutine function")
        super().run_task(handler, *args)


def test_submit_form_schedules_a_coroutine_function(
    master_state: MasterDataState,
    stub_master_logic: StubMasterLogic,
) -> None:
    """``Simpan`` must hand Flet a coroutine function instead of a lambda."""
    page = StrictTaskPage()
    app = AppCoordinator(page)
    coordinator = MasterDataCoordinator(
        app, state=master_state, logic=stub_master_logic
    )
    sign_in(app, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.open_create_form()
    coordinator.update_form_input(FIELD_VEHICLE_PLATE, "b 9 xy")

    coordinator.submit_form()

    entity, payload, entity_id = stub_master_logic.save_calls[0]
    assert entity == ENTITY_VEHICLES
    assert payload[FIELD_VEHICLE_PLATE] == "b 9 xy"
    assert entity_id is None
    assert coordinator.state.is_form_open is False
    assert coordinator.state.is_saving is False


def test_confirm_delete_schedules_a_coroutine_function(
    master_state: MasterDataState,
    stub_master_logic: StubMasterLogic,
) -> None:
    """``Hapus`` must hand Flet a coroutine function instead of a lambda."""
    page = StrictTaskPage()
    app = AppCoordinator(page)
    coordinator = MasterDataCoordinator(
        app, state=master_state, logic=stub_master_logic
    )
    sign_in(app, permissions.ROLE_ADMIN)
    coordinator.open_master_data()
    coordinator.select_row(1, "L1234AB")
    coordinator.open_delete_dialog()

    coordinator.confirm_delete()

    assert stub_master_logic.delete_calls == [(ENTITY_VEHICLES, 1)]
    assert coordinator.state.is_deleting is False

