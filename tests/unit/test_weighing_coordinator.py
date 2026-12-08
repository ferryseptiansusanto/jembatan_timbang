"""Unit tests for ``WeighingCoordinator`` (Task T3.2.1).

``RecordingPage`` runs the short tasks synchronously (so the whole
event -> Logic -> state -> repaint cycle runs headless) but only records the long
running ``_live_loop``; the loop itself is exercised explicitly with
``asyncio.run``. No database and no real window are involved
(``.cline/rules/02-architecture-mvvc.md``, ``03-flet-ui.md``).
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import flet as ft
import pytest

from core import permissions, shell_state
from core.app_coordinator import AppCoordinator
from core.exceptions import DatabaseError
from modules.weighing.weighing_coordinator import (
    GATE_FAILED_MESSAGE,
    GATE_OPENED_MESSAGE,
    PHOTO_DIALOG_FAILED_MESSAGE,
    PHOTO_PICKER_MISSING_MESSAGE,
    PLATE_DETECTED_MESSAGE,
    QUEUE_FAILED_MESSAGE,
    REFERENCE_FAILED_MESSAGE,
    SAVE_FAILED_MESSAGE,
    SNAPSHOT_REJECTED_MESSAGE,
    SNAPSHOT_STORED_MESSAGE,
    VOID_FAILED_MESSAGE,
    VOID_TICKET_REQUIRED_MESSAGE,
    WeighingCoordinator,
)
from modules.weighing.weighing_state import (
    FIELD_PLATE_NUMBER,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    WeighingState,
)
from tests.fakes import (
    STUB_SUPERVISOR_PIN,
    STUB_THRESHOLD_MESSAGE,
    FakeFilePicker,
    RecordingPage,
    StubPluginManager,
    StubWeighingLogic,
    stub_threshold,
)

PHOTO_SOURCE = "D:/scan/sj.jpg"


@pytest.fixture
def weighing_page() -> RecordingPage:
    """A fake Flet page that records (but does not run) the live loop."""
    return RecordingPage()


@pytest.fixture
def app_coordinator(weighing_page: RecordingPage) -> AppCoordinator:
    """Root shell mounted on :class:`RecordingPage`."""
    return AppCoordinator(weighing_page)


@pytest.fixture
def weighing_state() -> WeighingState:
    """Empty weighing state."""
    return WeighingState()


@pytest.fixture
def stub_weighing_logic(weighing_state: WeighingState) -> StubWeighingLogic:
    """Stub Logic layer sharing the fixture state."""
    return StubWeighingLogic(weighing_state)


@pytest.fixture
def file_picker() -> FakeFilePicker:
    """File dialog returning one scripted Surat Jalan photo."""
    return FakeFilePicker([PHOTO_SOURCE])


@pytest.fixture
def coordinator(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_weighing_logic: StubWeighingLogic,
    file_picker: FakeFilePicker,
) -> WeighingCoordinator:
    """Coordinator wired to the fake shell, the stub Logic and the picker."""
    return WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=stub_weighing_logic,
        file_picker=file_picker,
        live_interval_s=0,
    )


def sign_in(
    app: AppCoordinator,
    role: str = permissions.ROLE_ADMIN,
) -> None:
    """Authenticate the fake shell with ``role``."""
    app.show_shell(full_name="Ferry", role=role, user_id=1)


def arm_stage_2(
    coordinator: WeighingCoordinator,
    app: AppCoordinator,
) -> None:
    """Prepare Timbang 2: connected reading, ``OPEN`` queue and selection."""
    app.set_weight(Decimal("8000.00"), stable=True)
    app.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    coordinator.sync_live()
    coordinator.switch_stage(STAGE_OUT)
    coordinator.select_ticket("7")


# -----------------------------------------------------------------------------
# Lifecycle wiring
# -----------------------------------------------------------------------------
def test_start_registers_the_menu_view_and_the_close_hook(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.start()
    sign_in(app_coordinator)

    app_coordinator.open_menu(permissions.MENU_TRANSAKSI)

    assert coordinator.view.root is not None
    assert stub_weighing_logic.reference_calls == 1

    coordinator.start_live_sync()
    app_coordinator.handle_close()

    assert coordinator.is_live_running is False


def test_open_weighing_without_a_role_shows_a_locked_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    app_coordinator.state.sign_out()

    root = coordinator.open_weighing()

    assert isinstance(root, ft.Container)
    assert weighing_page.last_dialog is not None
    assert stub_weighing_logic.reference_calls == 0
    assert coordinator.view.root is None


def test_open_weighing_loads_references_and_the_open_queue(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator, permissions.ROLE_OPERATOR)

    root = coordinator.open_weighing()

    assert root is coordinator.view.root
    assert "_live_loop" in weighing_page.tasks
    assert "perform_initial_load" in weighing_page.tasks
    assert stub_weighing_logic.reference_calls == 1
    assert stub_weighing_logic.queue_calls == 1
    assert stub_weighing_logic.session_calls == [(1, permissions.ROLE_OPERATOR)]
    assert coordinator.state.open_ticket_count == 1
    assert coordinator.state.zero_band_kg == Decimal("10.00")
    assert coordinator.state.is_busy is False
    assert coordinator.is_live_running is True


def test_open_weighing_reports_a_reference_failure(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.reference_error = DatabaseError("Koneksi terputus.")
    sign_in(app_coordinator)

    coordinator.open_weighing()

    assert coordinator.state.error_message == "Koneksi terputus."
    assert coordinator.state.is_busy is False


def test_perform_initial_load_masks_an_unexpected_failure(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.reference_error = RuntimeError("boom")
    sign_in(app_coordinator)

    coordinator.open_weighing()

    assert coordinator.state.error_message == REFERENCE_FAILED_MESSAGE


def test_perform_refresh_queue_masks_an_unexpected_failure(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.queue_error = RuntimeError("boom")

    coordinator.reload_open_tickets()

    assert coordinator.state.error_message == QUEUE_FAILED_MESSAGE
    assert coordinator.state.is_busy is False


# -----------------------------------------------------------------------------
# Live scale mirror
# -----------------------------------------------------------------------------
def test_sync_live_mirrors_the_shell_reading(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    before = weighing_page.updates

    app_coordinator.set_weight(Decimal("12340.50"), stable=True)
    app_coordinator.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    coordinator.sync_live()

    assert coordinator.state.weight_kg == Decimal("12340.50")
    assert coordinator.state.weight_stable is True
    assert weighing_page.updates > before

    steady = weighing_page.updates
    coordinator.sync_live()

    assert weighing_page.updates == steady


def test_sync_live_recomputes_the_preview_on_stage_2(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    before = stub_weighing_logic.preview_calls

    coordinator.sync_live()

    assert stub_weighing_logic.preview_calls > before
    assert coordinator.state.preview is not None
    assert coordinator.state.preview.net_kg == Decimal("10500.00")


def test_switch_stage_reloads_the_queue_and_rejects_unknown_stages(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    before = stub_weighing_logic.queue_calls

    coordinator.switch_stage(STAGE_OUT)

    assert coordinator.state.is_stage_out is True
    assert stub_weighing_logic.queue_calls == before + 1

    coordinator.switch_stage("UNKNOWN")

    assert coordinator.state.is_stage_out is True


def test_update_field_and_select_ticket_feed_the_state(
    coordinator: WeighingCoordinator,
) -> None:
    coordinator.update_field(FIELD_PLATE_NUMBER, "b1234xy")
    coordinator.update_field("unknown_field", "x")
    coordinator.select_ticket("7")
    coordinator.select_ticket("not-a-number")

    assert coordinator.state.plate_number == "B1234XY"
    assert coordinator.state.selected_ticket_id is None


# -----------------------------------------------------------------------------
# Saving Timbang 1 / Timbang 2
# -----------------------------------------------------------------------------
def test_save_stage_1_registers_the_open_ticket(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.update_field(FIELD_PLATE_NUMBER, "B1234XY")

    coordinator.save()

    assert stub_weighing_logic.stage_1_calls == [None]
    assert coordinator.state.last_ticket_no == stub_weighing_logic.ticket_no
    assert "OPEN" in coordinator.state.success_message
    assert coordinator.state.is_busy is False


def test_save_stage_2_closes_the_selected_ticket(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)

    coordinator.save()

    assert stub_weighing_logic.stage_2_calls == [None]
    assert "CLOSED" in coordinator.state.success_message
    assert coordinator.state.is_stage_in is True
    assert coordinator.state.pending_zero_return is True


def test_save_publishes_a_domain_error(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.stage_1_error = ValueError(
        "Berat belum stabil. Tunggu indikator menampilkan tanda stabil (ST)."
    )

    coordinator.save()

    assert coordinator.state.error_message == (
        "Berat belum stabil. Tunggu indikator menampilkan tanda stabil (ST)."
    )
    assert coordinator.state.is_busy is False


def test_save_masks_an_unexpected_error(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.stage_1_error = RuntimeError("boom")

    coordinator.save()

    assert coordinator.state.error_message == SAVE_FAILED_MESSAGE


def test_save_is_ignored_while_busy(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.save()

    assert stub_weighing_logic.stage_1_calls == []
    assert stub_weighing_logic.stage_2_calls == []


# -----------------------------------------------------------------------------
# Surat Jalan photo picker
# -----------------------------------------------------------------------------
def test_pick_photo_stores_the_selected_file(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    file_picker: FakeFilePicker,
) -> None:
    coordinator.pick_photo()

    assert stub_weighing_logic.photo_calls == [PHOTO_SOURCE]
    assert coordinator.state.photo_path == stub_weighing_logic.photo_relative_path
    assert coordinator.state.photo_name == stub_weighing_logic.photo_file_name
    assert file_picker.calls[0]["allow_multiple"] is False
    assert file_picker.calls[0]["allowed_extensions"] == [
        "jpg",
        "jpeg",
        "png",
        "webp",
        "bmp",
    ]
    assert coordinator.state.is_busy is False


def test_pick_photo_ignores_a_cancelled_dialog(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    file_picker: FakeFilePicker,
) -> None:
    file_picker.paths = []

    coordinator.pick_photo()

    assert stub_weighing_logic.photo_calls == []
    assert coordinator.state.error_message == ""


def test_pick_photo_reports_a_broken_dialog(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    file_picker: FakeFilePicker,
) -> None:
    file_picker.error = RuntimeError("no dialog")

    coordinator.pick_photo()

    assert stub_weighing_logic.photo_calls == []
    assert coordinator.state.error_message == PHOTO_DIALOG_FAILED_MESSAGE


def test_pick_photo_reports_a_storage_failure(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.photo_error = ValueError(
        "Folder penyimpanan foto (BASE_IMAGE_URL) belum diatur."
    )

    coordinator.pick_photo()

    assert coordinator.state.error_message == (
        "Folder penyimpanan foto (BASE_IMAGE_URL) belum diatur."
    )
    assert coordinator.state.is_busy is False


def test_pick_photo_masks_an_unexpected_failure(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.photo_error = RuntimeError("boom")

    coordinator.pick_photo()

    assert coordinator.state.error_message.startswith("Foto Surat Jalan gagal")


def test_pick_photo_without_picker_support(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator = WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=stub_weighing_logic,
        file_picker=object(),
    )

    coordinator.pick_photo()

    assert coordinator.state.error_message == PHOTO_PICKER_MISSING_MESSAGE
    assert stub_weighing_logic.photo_calls == []


def test_pick_photo_is_ignored_on_stage_2(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    coordinator.switch_stage(STAGE_OUT)
    weighing_page.tasks.clear()

    coordinator.pick_photo()

    assert weighing_page.tasks == []
    assert stub_weighing_logic.photo_calls == []


def test_file_picker_is_created_lazily_once(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator = WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=stub_weighing_logic,
    )

    picker = coordinator.file_picker

    assert isinstance(picker, ft.FilePicker)
    assert coordinator.file_picker is picker


# -----------------------------------------------------------------------------
# Live polling loop
# -----------------------------------------------------------------------------
def test_live_loop_exits_when_the_window_is_closing(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
) -> None:
    coordinator.start_live_sync()
    app_coordinator.handle_close()

    asyncio.run(coordinator._live_loop())

    assert coordinator.is_live_running is False


def test_live_loop_mirrors_the_weight_until_stopped(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_coordinator.set_weight(Decimal("900.00"), stable=True)
    app_coordinator.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)

    async def stop_after_first_sleep(_delay: float) -> None:
        coordinator.stop_live_sync()

    monkeypatch.setattr(asyncio, "sleep", stop_after_first_sleep)
    coordinator.start_live_sync()

    asyncio.run(coordinator._live_loop())

    assert coordinator.state.weight_kg == Decimal("900.00")
    assert coordinator.is_live_running is False


def test_live_loop_reports_cancellation(
    coordinator: WeighingCoordinator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def cancel(_delay: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", cancel)
    coordinator.start_live_sync()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(coordinator._live_loop())

    assert coordinator.is_live_running is False


def test_start_live_sync_is_idempotent(
    coordinator: WeighingCoordinator,
    weighing_page: RecordingPage,
) -> None:
    coordinator.start_live_sync()
    coordinator.start_live_sync()

    assert weighing_page.tasks.count("_live_loop") == 1
    assert coordinator.is_live_running is True


def test_start_live_sync_without_task_support_is_skipped(
    coordinator: WeighingCoordinator,
    weighing_page: RecordingPage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(weighing_page, "run_task", None, raising=False)

    coordinator.start_live_sync()

    assert coordinator.is_live_running is False


def test_handle_close_is_idempotent(coordinator: WeighingCoordinator) -> None:
    coordinator.start_live_sync()

    coordinator.handle_close()
    coordinator.handle_close()

    assert coordinator.is_live_running is False


def test_state_helpers_expose_the_documented_defaults() -> None:
    """Guard the shared defaults used by the coordinator and the view."""
    state = WeighingState()

    assert state.stage_label
    assert isinstance(state.signature(), tuple)






# -----------------------------------------------------------------------------
# Guard branches and live preview refresh
# -----------------------------------------------------------------------------
def test_background_loads_are_ignored_while_busy(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.state.is_busy = True
    before = (
        stub_weighing_logic.reference_calls,
        stub_weighing_logic.queue_calls,
    )

    asyncio.run(coordinator.perform_initial_load())
    asyncio.run(coordinator.perform_refresh_queue())
    coordinator.reload_open_tickets()

    after = (
        stub_weighing_logic.reference_calls,
        stub_weighing_logic.queue_calls,
    )
    assert after == before
    assert coordinator.state.is_busy is True


def test_perform_save_stage_is_ignored_while_busy(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.state.is_busy = True

    asyncio.run(coordinator.perform_save_stage())

    assert stub_weighing_logic.stage_1_calls == []
    assert coordinator.state.is_busy is True


def test_perform_refresh_queue_reports_a_domain_failure(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    stub_weighing_logic.queue_error = ValueError("Antrean tidak tersedia.")

    asyncio.run(coordinator.perform_refresh_queue())

    assert coordinator.state.error_message == "Antrean tidak tersedia."
    assert coordinator.state.is_busy is False


def test_ticket_command_falls_back_when_the_logic_stays_silent(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    def _silent(payload: Any = None) -> None:
        """Pretend to save without publishing any message."""
        return None

    stub_weighing_logic.register_stage_1 = _silent

    coordinator.save()

    assert coordinator.state.error_message == SAVE_FAILED_MESSAGE


def test_perform_pick_photo_is_ignored_on_stage_2(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.switch_stage(STAGE_OUT)

    asyncio.run(coordinator.perform_pick_photo())

    assert stub_weighing_logic.photo_calls == []


def test_update_field_refreshes_the_preview_on_stage_2(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    before = stub_weighing_logic.preview_calls

    coordinator.update_field(FIELD_PLATE_NUMBER, "b1234xy")

    assert stub_weighing_logic.preview_calls == before + 1


def test_select_ticket_accepts_none_and_a_numeric_key(
    coordinator: WeighingCoordinator,
) -> None:
    coordinator.select_ticket(7)

    assert coordinator.state.selected_ticket_id == 7

    coordinator.select_ticket(None)

    assert coordinator.state.selected_ticket_id is None

    coordinator.select_ticket("   ")

    assert coordinator.state.selected_ticket_id is None


# -----------------------------------------------------------------------------
# Task T3.3.1 - two layer tolerance: Zero-Net versus Supervisor PIN
# -----------------------------------------------------------------------------
def arm_tolerance_stage_2(
    coordinator: WeighingCoordinator,
    app: AppCoordinator,
) -> None:
    """Prepare Timbang 2 whose Netto stays below the valid threshold."""
    app.set_weight(Decimal("18400.00"), stable=True)
    app.set_scale_status(shell_state.SCALE_STATUS_CONNECTED)
    coordinator.sync_live()
    coordinator.switch_stage(STAGE_OUT)
    coordinator.select_ticket("7")


def blocked_close(
    coordinator: WeighingCoordinator,
    app: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    """Run a Timbang 2 that must open the tolerance dialog."""
    stub_weighing_logic.threshold = stub_threshold()
    sign_in(app)
    coordinator.open_weighing()
    arm_tolerance_stage_2(coordinator, app)
    weighing_page.dialogs.clear()

    coordinator.save()


def test_close_below_the_threshold_opens_the_tolerance_dialog(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    blocked_close(coordinator, app_coordinator, stub_weighing_logic, weighing_page)

    assert coordinator.state.needs_close_decision is True
    assert coordinator.state.close_request is not None
    assert coordinator.state.close_request.ticket_id == 7
    assert coordinator.state.dialog_error == STUB_THRESHOLD_MESSAGE
    assert isinstance(weighing_page.last_dialog, ft.AlertDialog)
    assert weighing_page.last_dialog is coordinator.view.close_dialog
    assert coordinator.state.is_busy is False


def test_zero_net_closes_the_ticket_and_dismisses_the_dialog(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    blocked_close(coordinator, app_coordinator, stub_weighing_logic, weighing_page)

    coordinator.close_as_zero_net()

    assert stub_weighing_logic.stage_2_options[-1] == {
        "zero_net": True,
        "supervisor_pin": None,
    }
    assert coordinator.state.needs_close_decision is False
    assert coordinator.state.preview is not None
    assert coordinator.state.preview.net_kg == Decimal("0.00")
    assert "CLOSED" in coordinator.state.success_message
    assert weighing_page.dialogs == []

def test_supervisor_pin_override_closes_the_ticket_with_the_real_netto(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    blocked_close(coordinator, app_coordinator, stub_weighing_logic, weighing_page)

    coordinator.update_pin(f"  {STUB_SUPERVISOR_PIN}  ")
    coordinator.submit_override()

    assert stub_weighing_logic.stage_2_options[-1] == {
        "zero_net": False,
        "supervisor_pin": STUB_SUPERVISOR_PIN,
    }
    assert coordinator.state.needs_close_decision is False
    assert coordinator.state.preview is not None
    assert coordinator.state.preview.net_kg == Decimal("100.00")
    assert coordinator.state.dialog_error == ""
    assert coordinator.state.pin_input == ""
    assert weighing_page.dialogs == []


def test_a_rejected_pin_keeps_the_tolerance_dialog_open(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    blocked_close(coordinator, app_coordinator, stub_weighing_logic, weighing_page)
    stub_weighing_logic.stage_2_error = ValueError(
        "PIN Supervisor tidak dikenali. Pastikan PIN milik akun Supervisor."
    )

    coordinator.submit_override()

    assert coordinator.state.needs_close_decision is True
    assert coordinator.state.dialog_error == (
        "PIN Supervisor tidak dikenali. Pastikan PIN milik akun Supervisor."
    )
    assert weighing_page.dialogs[-1] is coordinator.view.close_dialog


def test_cancel_close_decision_dismisses_the_tolerance_dialog(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    blocked_close(coordinator, app_coordinator, stub_weighing_logic, weighing_page)

    coordinator.cancel_close_decision()

    assert coordinator.state.needs_close_decision is False
    assert coordinator.state.pin_input == ""
    assert weighing_page.dialogs == []
    assert stub_weighing_logic.stage_2_calls == [None]


def test_zero_net_and_override_are_ignored_without_a_pending_decision(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.close_as_zero_net()
    coordinator.submit_override()

    assert stub_weighing_logic.stage_2_calls == []




# -----------------------------------------------------------------------------
# Task T3.3.1 - VOID: reason + Supervisor PIN
# -----------------------------------------------------------------------------
def test_open_void_dialog_requires_a_privileged_role(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator, permissions.ROLE_OPERATOR)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)

    coordinator.open_void_dialog()

    assert coordinator.state.void_request is None
    assert weighing_page.last_dialog is not None
    assert weighing_page.last_dialog is not coordinator.view.void_dialog


def test_open_void_dialog_requires_a_selected_ticket(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()

    assert coordinator.state.void_request is None
    assert coordinator.state.error_message == VOID_TICKET_REQUIRED_MESSAGE
    assert weighing_page.dialogs == []


def test_void_dialog_cancels_the_ticket_after_reason_and_pin(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()

    assert coordinator.state.needs_void_decision is True
    assert isinstance(weighing_page.last_dialog, ft.AlertDialog)
    assert weighing_page.last_dialog is coordinator.view.void_dialog

    coordinator.update_void_reason("  salah   input  plat  nomor ")
    coordinator.update_pin(STUB_SUPERVISOR_PIN)
    coordinator.submit_void()

    assert stub_weighing_logic.void_calls == [
        (7, "salah input plat nomor", STUB_SUPERVISOR_PIN)
    ]
    assert coordinator.state.needs_void_decision is False
    assert coordinator.state.selected_ticket_id is None
    assert "VOID" in coordinator.state.success_message
    assert weighing_page.dialogs == []


def test_void_dialog_keeps_the_rejection_visible(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()
    coordinator.update_void_reason("salah input plat nomor")
    coordinator.update_pin("0000")
    coordinator.submit_void()

    assert coordinator.state.needs_void_decision is True
    assert "PIN" in coordinator.state.dialog_error
    assert weighing_page.dialogs[-1] is coordinator.view.void_dialog


def test_cancel_void_dismisses_the_dialog_without_cancelling(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    weighing_page.dialogs.clear()

    coordinator.open_void_dialog()
    coordinator.cancel_void()

    assert coordinator.state.needs_void_decision is False
    assert coordinator.state.void_reason == ""
    assert stub_weighing_logic.void_calls == []
    assert weighing_page.dialogs == []
    assert coordinator.state.selected_ticket_id == 7


def test_dialog_commands_are_ignored_while_busy(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    coordinator.state.is_busy = True

    coordinator.open_void_dialog()
    coordinator.submit_void()
    coordinator.cancel_close_decision()
    coordinator.cancel_void()

    assert coordinator.state.void_request is None
    assert stub_weighing_logic.void_calls == []


def test_unexpected_void_failure_shows_the_fallback_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    coordinator.open_void_dialog()
    stub_weighing_logic.void_error = RuntimeError("koneksi database terputus")

    coordinator.update_void_reason("salah input plat nomor")
    coordinator.update_pin(STUB_SUPERVISOR_PIN)
    coordinator.submit_void()

    assert coordinator.state.is_busy is False
    assert coordinator.state.error_message == VOID_FAILED_MESSAGE
    assert coordinator.state.dialog_error == VOID_FAILED_MESSAGE
    assert coordinator.state.needs_void_decision is True
    assert weighing_page.dialogs[-1] is coordinator.view.void_dialog


def test_void_rejected_with_a_value_error_keeps_its_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    coordinator.open_void_dialog()
    stub_weighing_logic.void_error = ValueError("PIN Supervisor wajib diisi.")

    coordinator.update_void_reason("salah input plat nomor")
    coordinator.submit_void()

    assert coordinator.state.error_message == "PIN Supervisor wajib diisi."
    assert coordinator.state.dialog_error == "PIN Supervisor wajib diisi."
    assert coordinator.state.needs_void_decision is True


def test_void_without_any_result_falls_back_to_the_error_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    coordinator.open_void_dialog()

    def silent_void(
        _ticket_id: int | None = None,
        **_kwargs: Any,
    ) -> None:
        coordinator.state.clear_void()

    monkeypatch.setattr(stub_weighing_logic, "void_ticket", silent_void)

    coordinator.update_void_reason("salah input plat nomor")
    coordinator.update_pin(STUB_SUPERVISOR_PIN)
    coordinator.submit_void()

    assert coordinator.state.void_request is None
    assert coordinator.state.success_message == ""
    assert coordinator.state.error_message == VOID_FAILED_MESSAGE


def test_perform_void_without_a_request_returns_immediately(
    coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    assert coordinator.state.void_request is None

    asyncio.run(coordinator.perform_void())

    assert coordinator.state.is_busy is False
    assert stub_weighing_logic.void_calls == []


def test_unexpected_close_failure_shows_the_fallback_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    weighing_page: RecordingPage,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    weighing_page.dialogs.clear()
    stub_weighing_logic.stage_2_error = RuntimeError("pembacaan port serial hilang")

    coordinator.save()

    assert coordinator.state.is_busy is False
    assert coordinator.state.error_message == SAVE_FAILED_MESSAGE
    assert coordinator.state.needs_close_decision is False
    assert weighing_page.dialogs == []


def test_close_without_any_result_falls_back_to_the_error_message(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)

    def silent_close(**_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(stub_weighing_logic, "close_stage_2", silent_close)

    coordinator.save()

    assert coordinator.state.is_busy is False
    assert coordinator.state.success_message == ""
    assert coordinator.state.error_message == SAVE_FAILED_MESSAGE


def test_perform_close_is_ignored_while_busy(
    coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
) -> None:
    sign_in(app_coordinator)
    coordinator.open_weighing()
    arm_stage_2(coordinator, app_coordinator)
    coordinator.state.is_busy = True

    asyncio.run(coordinator.perform_close_stage())

    assert stub_weighing_logic.stage_2_calls == []
    assert coordinator.state.is_busy is True


# -----------------------------------------------------------------------------
# Optional hardware plugins (Task T4.1.1, ``20-3``)
# -----------------------------------------------------------------------------
@pytest.fixture
def stub_plugins() -> StubPluginManager:
    """Recording replacement for the ``HardwarePluginManager``."""
    return StubPluginManager()


@pytest.fixture
def plugin_coordinator(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_weighing_logic: StubWeighingLogic,
    file_picker: FakeFilePicker,
    stub_plugins: StubPluginManager,
) -> WeighingCoordinator:
    """Coordinator driving the recording plugin manager."""
    return WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=stub_weighing_logic,
        file_picker=file_picker,
        plugins=stub_plugins,
        live_interval_s=0,
    )


class RejectingSnapshotLogic(StubWeighingLogic):
    """Logic stub whose ``_mutate()`` rejects the CCTV snapshot path."""

    def attach_cctv_snapshot(
        self,
        ticket_no: Any = None,
        relative_path: Any = None,
        *,
        stage: str = STAGE_IN,
    ) -> str | None:
        """Publish the red message of a rejected write and return ``None``."""
        self.snapshot_calls.append((ticket_no, relative_path, stage))
        self.state.error_message = "Tiket tidak ditemukan."
        return None


def snapshot_notice(stage: str, path: str) -> str:
    """Return the expected soft notice of a stored snapshot."""
    return SNAPSHOT_STORED_MESSAGE.format(stage=STAGE_LABELS[stage], path=path)


def test_start_plugins_applies_the_config_and_starts_the_devices(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    stub_weighing_logic.plugin_config = {
        "cctv_enabled": True,
        "cctv_in_url": "http://10.0.0.5/in.jpg",
    }

    asyncio.run(plugin_coordinator.start_plugins())

    assert stub_plugins.configs == [
        {"cctv_enabled": True, "cctv_in_url": "http://10.0.0.5/in.jpg"}
    ]
    assert stub_plugins.started == 1


def test_start_plugins_masks_a_broken_configuration(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    stub_weighing_logic.plugin_config_error = DatabaseError(
        "Koneksi database terputus."
    )

    asyncio.run(plugin_coordinator.start_plugins())

    assert stub_plugins.configs == []
    assert stub_plugins.started == 0
    assert plugin_coordinator.state.error_message == ""


def test_start_plugins_masks_a_dead_device(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    stub_plugins.start_error = OSError("Kamera CCTV tidak dapat dihubungi.")

    asyncio.run(plugin_coordinator.start_plugins())

    assert stub_plugins.started == 0
    assert plugin_coordinator.state.error_message == ""


def test_stop_plugins_is_best_effort(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    stub_plugins.stop_error = OSError("Port serial sudah tertutup.")

    plugin_coordinator.stop_plugins()

    assert stub_plugins.stopped == 0

    stub_plugins.stop_error = None
    plugin_coordinator.stop_plugins()

    assert stub_plugins.stopped == 1


def test_perform_initial_load_starts_the_plugins_and_prefills_the_plate(
    plugin_coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    sign_in(app_coordinator)
    stub_plugins.detected_plate = "b1234xy"

    plugin_coordinator.open_weighing()

    assert stub_plugins.started == 1
    assert stub_plugins.detections == 1
    assert plugin_coordinator.state.plate_number == "B1234XY"
    assert plugin_coordinator.state.plugin_notice == (
        PLATE_DETECTED_MESSAGE.format(plate="B1234XY")
    )
    assert plugin_coordinator.state.error_message == ""


def test_perform_plate_detection_ignores_an_empty_and_a_failing_reader(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    asyncio.run(plugin_coordinator.perform_plate_detection())

    assert stub_plugins.detections == 1
    assert plugin_coordinator.state.plugin_notice == ""
    assert plugin_coordinator.state.plate_number == ""

    stub_plugins.detect_error = OSError("Pembaca RFID/ANPR tidak aktif.")

    asyncio.run(plugin_coordinator.perform_plate_detection())

    assert stub_plugins.detections == 2
    assert plugin_coordinator.state.plugin_notice == ""


def test_perform_plate_detection_never_overwrites_a_typed_plate(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    plugin_coordinator.state.set_field(FIELD_PLATE_NUMBER, "d9999zz")
    stub_plugins.detected_plate = "B1234XY"

    asyncio.run(plugin_coordinator.perform_plate_detection())

    assert stub_plugins.detections == 0
    assert plugin_coordinator.state.plate_number == "D9999ZZ"
    assert plugin_coordinator.state.plugin_notice == ""


def test_perform_plate_detection_is_skipped_on_stage_2(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    plugin_coordinator.switch_stage(STAGE_OUT)
    stub_plugins.detected_plate = "B1234XY"

    asyncio.run(plugin_coordinator.perform_plate_detection())

    assert stub_plugins.detections == 0
    assert plugin_coordinator.state.plate_number == ""


def test_save_stage_1_stores_the_snapshot_and_opens_the_gate(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    plugin_coordinator.state.set_field(FIELD_PLATE_NUMBER, "B1234XY")
    stub_plugins.gate_skipped = False
    stub_plugins.gate_success = True

    asyncio.run(plugin_coordinator.perform_save_stage())

    ticket_no = stub_weighing_logic.ticket_no
    assert stub_plugins.snapshots == [
        {"stage": STAGE_IN, "ticket_no": ticket_no, "plate_number": "B1234XY"}
    ]
    assert stub_weighing_logic.snapshot_calls == [
        (ticket_no, stub_plugins.snapshot_path, STAGE_IN)
    ]
    assert stub_plugins.gates[0]["ticket_no"] == ticket_no
    assert plugin_coordinator.state.plugin_notice == " ".join(
        [
            snapshot_notice(STAGE_IN, stub_plugins.snapshot_path),
            GATE_OPENED_MESSAGE,
        ]
    )
    assert plugin_coordinator.state.error_message == ""
    assert plugin_coordinator.state.success_message != ""


def test_save_stage_1_stays_silent_without_active_plugins(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    stub_plugins.snapshot_path = ""
    stub_plugins.gate_skipped = True

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert plugin_coordinator.state.plugin_notice == ""
    assert plugin_coordinator.state.error_message == ""
    assert plugin_coordinator.state.success_message != ""


def test_save_stage_1_ignores_a_camera_that_cannot_be_reached(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    stub_plugins.snapshot_error = OSError("Kamera CCTV tidak dapat dihubungi.")

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert stub_weighing_logic.snapshot_calls == []
    assert plugin_coordinator.state.plugin_notice == ""
    assert plugin_coordinator.state.error_message == ""


def test_save_stage_1_downgrades_a_rejected_snapshot_to_a_notice(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    stub_weighing_logic.snapshot_error = ValueError(
        "Path snapshot CCTV ditolak."
    )

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert plugin_coordinator.state.plugin_notice == (
        "Path snapshot CCTV ditolak."
    )
    assert plugin_coordinator.state.error_message == ""
    assert plugin_coordinator.state.success_message != ""


def test_save_stage_1_masks_an_unexpected_snapshot_failure(
    plugin_coordinator: WeighingCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    stub_weighing_logic.snapshot_error = RuntimeError("berkas snapshot hilang")

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert plugin_coordinator.state.plugin_notice == (
        SNAPSHOT_REJECTED_MESSAGE.format(stage=STAGE_LABELS[STAGE_IN])
    )
    assert plugin_coordinator.state.error_message == ""


def test_save_stage_1_demotes_a_rejected_write_to_a_notice(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_plugins: StubPluginManager,
) -> None:
    logic = RejectingSnapshotLogic(weighing_state)
    coordinator = WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=logic,
        plugins=stub_plugins,
        live_interval_s=0,
    )

    asyncio.run(coordinator.perform_save_stage())

    assert logic.snapshot_calls[0][2] == STAGE_IN
    assert coordinator.state.plugin_notice == "Tiket tidak ditemukan."
    assert coordinator.state.error_message == ""
    assert coordinator.state.success_message != ""


def test_save_stage_1_reports_failed_and_unreachable_gates(
    plugin_coordinator: WeighingCoordinator,
    stub_plugins: StubPluginManager,
) -> None:
    stub_plugins.snapshot_path = ""
    stub_plugins.gate_skipped = False
    stub_plugins.gate_success = False

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert plugin_coordinator.state.plugin_notice == GATE_FAILED_MESSAGE
    assert plugin_coordinator.state.error_message == ""

    stub_plugins.gate_error = OSError("Palang otomatis tidak aktif.")

    asyncio.run(plugin_coordinator.perform_save_stage())

    assert plugin_coordinator.state.plugin_notice == GATE_FAILED_MESSAGE
    assert plugin_coordinator.state.error_message == ""


def test_save_stage_2_snapshots_the_out_camera(
    plugin_coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    sign_in(app_coordinator)
    plugin_coordinator.open_weighing()
    arm_stage_2(plugin_coordinator, app_coordinator)
    out_path = "2026/12/WB-20261208-0001_B1234XY_out.jpg"
    stub_plugins.snapshot_path = out_path
    stub_plugins.gate_skipped = False
    stub_plugins.gate_success = True

    asyncio.run(plugin_coordinator.perform_close_stage())

    ticket_no = stub_weighing_logic.ticket_no
    assert stub_plugins.snapshots == [
        {"stage": STAGE_OUT, "ticket_no": ticket_no, "plate_number": "B1234XY"}
    ]
    assert stub_weighing_logic.snapshot_calls == [
        (ticket_no, out_path, STAGE_OUT)
    ]
    assert stub_plugins.gates[0] == {
        "stage": STAGE_OUT,
        "ticket_no": ticket_no,
        "plate_number": "B1234XY",
    }
    assert plugin_coordinator.state.plugin_notice == " ".join(
        [snapshot_notice(STAGE_OUT, out_path), GATE_OPENED_MESSAGE]
    )
    assert plugin_coordinator.state.error_message == ""


def test_save_stage_2_does_not_run_the_plugins_when_the_close_fails(
    plugin_coordinator: WeighingCoordinator,
    app_coordinator: AppCoordinator,
    stub_weighing_logic: StubWeighingLogic,
    stub_plugins: StubPluginManager,
) -> None:
    sign_in(app_coordinator)
    plugin_coordinator.open_weighing()
    arm_stage_2(plugin_coordinator, app_coordinator)
    stub_weighing_logic.stage_2_error = ValueError(
        "Pembacaan timbangan belum stabil."
    )

    asyncio.run(plugin_coordinator.perform_close_stage())

    assert stub_plugins.snapshots == []
    assert stub_plugins.gates == []
    assert plugin_coordinator.state.plugin_notice == ""
    assert plugin_coordinator.state.error_message == (
        "Pembacaan timbangan belum stabil."
    )


class SilentTicketNumberLogic(StubWeighingLogic):
    """Logic stub whose closure never publishes the closed ticket number."""

    def close_stage_2(
        self,
        ticket_id: int | None = None,
        *,
        zero_net: bool = False,
        supervisor_pin: str | None = None,
    ) -> None:
        """Report success without storing ``state.last_ticket_no``."""
        self.stage_2_calls.append(ticket_id)
        self.state.success_message = "Tiket ditutup (CLOSED)."


def test_save_stage_2_skips_the_plugins_without_a_ticket_number(
    app_coordinator: AppCoordinator,
    weighing_state: WeighingState,
    stub_plugins: StubPluginManager,
) -> None:
    logic = SilentTicketNumberLogic(weighing_state)
    coordinator = WeighingCoordinator(
        app_coordinator,
        state=weighing_state,
        logic=logic,
        plugins=stub_plugins,
        live_interval_s=0,
    )

    asyncio.run(coordinator.perform_close_stage())

    assert logic.stage_2_calls == [None]
    assert stub_plugins.snapshots == []
    assert stub_plugins.gates == []
    assert coordinator.state.success_message == "Tiket ditutup (CLOSED)."
    assert coordinator.state.error_message == ""

