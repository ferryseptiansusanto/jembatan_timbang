"""Unit tests for the scale reader integration in ``core.app_coordinator``.

Task 1.1.1: the coordinator must start the blocking ``ScaleReader.read_once`` in a
``page.run_task`` + ``asyncio.to_thread`` background task, push every reading onto
the header indicator, and close the serial port when the window closes
(``.cline/rules/03-flet-ui.md`` and ``20-3-weighbridge-hardware.md``).
"""

from __future__ import annotations

import asyncio
import contextlib
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from core import app_coordinator as app_module
from core import shell_state
from core.app_coordinator import AppCoordinator
from hardware.serial_reader import ScaleReading
from tests.fakes import FakePage, StubScaleReader

POLL_SECONDS = 0.08


class RecordingPage(FakePage):
    """``FakePage`` that records ``run_task`` instead of running the coroutine."""

    def __init__(self) -> None:
        super().__init__()
        self.scheduled: list[str] = []

    def run_task(self, handler, *args) -> None:  # type: ignore[no-untyped-def]
        self.scheduled.append(getattr(handler, "__name__", repr(handler)))


def stable_reading(weight: str = "12340.50") -> ScaleReading:
    """A connected, stable reading built from a ``str`` (money/weight safe)."""
    return ScaleReading(
        weight_kg=Decimal(weight),
        is_stable=True,
        is_connected=True,
    )


def run_polling_loop(
    coordinator: AppCoordinator,
    seconds: float = POLL_SECONDS,
) -> None:
    """Run ``_poll_scale_loop`` for ``seconds`` then cancel it (like a shutdown)."""

    async def driver() -> None:
        coordinator._scale_running = True
        task = asyncio.create_task(coordinator._poll_scale_loop())
        await asyncio.sleep(seconds)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(driver())


# ---------------------------------------------------------------------------
# Starting the background task
# ---------------------------------------------------------------------------


def test_start_scale_reader_schedules_the_polling_task() -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    reader = StubScaleReader()

    coordinator.start_scale_reader(reader)

    assert page.scheduled == ["_poll_scale_loop"]
    assert reader.open_calls == 1
    assert coordinator.scale_reader is reader
    assert coordinator.is_scale_polling is True


def test_start_scale_reader_is_idempotent() -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    reader = StubScaleReader()

    coordinator.start_scale_reader(reader)
    coordinator.start_scale_reader(reader)

    assert page.scheduled == ["_poll_scale_loop"]
    assert reader.open_calls == 1


def test_start_scale_reader_tolerates_a_not_ready_port() -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    reader = StubScaleReader(open_result=False)

    coordinator.start_scale_reader(reader)

    assert page.scheduled == ["_poll_scale_loop"]
    assert coordinator.is_scale_polling is True


def test_start_scale_reader_without_run_task_still_attaches_the_reader() -> None:
    page = FakePage()
    page.run_task = None  # type: ignore[method-assign]
    coordinator = AppCoordinator(page)
    reader = StubScaleReader()

    coordinator.start_scale_reader(reader)

    assert coordinator.scale_reader is reader


def test_start_scale_reader_builds_a_reader_from_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core import app_coordinator as app_module

    created: dict[str, object] = {}

    class FakeReader(StubScaleReader):
        def __init__(self, config: object = None, **kwargs: object) -> None:
            super().__init__()
            created["config"] = config

    monkeypatch.setattr(app_module, "ScaleReader", FakeReader)
    coordinator = AppCoordinator(RecordingPage())

    coordinator.start_scale_reader()

    config = created["config"]
    assert config is not None
    assert getattr(config, "mode", None) in ("SERIAL", "SIMULATOR")


# ---------------------------------------------------------------------------
# Polling loop → header indicator
# ---------------------------------------------------------------------------


def test_polling_loop_pushes_simulator_readings_onto_the_header(
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    reading = stable_reading()
    reader = StubScaleReader(readings=[reading])
    reader.default_reading = reading
    app_coordinator._scale_reader = reader

    run_polling_loop(app_coordinator)

    assert app_coordinator._weight_value.value == "12.340,50"
    assert app_coordinator._weight_status.value == "Mode simulator"
    assert app_coordinator.state.weight_stable is True
    assert app_coordinator.is_scale_polling is False
    assert fake_page.updates > 0


def test_polling_loop_clears_the_weight_when_the_cable_is_unplugged(
    app_coordinator: AppCoordinator,
) -> None:
    reader = StubScaleReader(
        readings=[stable_reading(), ScaleReading.disconnected()],
        is_simulator=False,
    )
    reader.default_reading = ScaleReading.disconnected()
    app_coordinator._scale_reader = reader

    run_polling_loop(app_coordinator, seconds=0.3)

    assert app_coordinator.state.weight_kg is None
    assert app_coordinator._weight_value.value == shell_state.PLACEHOLDER_WEIGHT
    assert app_coordinator._weight_status.value == "Indikator terputus"


def test_polling_loop_reports_a_connected_serial_indicator(
    app_coordinator: AppCoordinator,
) -> None:
    reading = stable_reading("500.00")
    reader = StubScaleReader(readings=[reading], is_simulator=False)
    reader.default_reading = reading
    app_coordinator._scale_reader = reader

    run_polling_loop(app_coordinator)

    assert app_coordinator._weight_value.value == "500,00"
    assert app_coordinator._weight_status.value == "Indikator terhubung"


def test_polling_loop_survives_a_reader_exception(
    app_coordinator: AppCoordinator,
) -> None:
    reading = stable_reading()

    class FlakyReader(StubScaleReader):
        def read_once(self) -> ScaleReading:
            self.read_once_calls += 1
            if self.read_once_calls <= 2:
                raise RuntimeError("port serial macet")
            return reading

    app_coordinator._scale_reader = FlakyReader()

    run_polling_loop(app_coordinator, seconds=0.2)

    assert app_coordinator._weight_value.value == "12.340,50"
    assert app_coordinator._weight_status.value == "Mode simulator"


def test_polling_loop_stops_immediately_when_closing(
    app_coordinator: AppCoordinator,
) -> None:
    reader = StubScaleReader()
    app_coordinator._scale_reader = reader
    app_coordinator._closing = True

    run_polling_loop(app_coordinator)

    assert reader.read_once_calls == 0


def test_polling_loop_without_a_reader_returns_immediately(
    app_coordinator: AppCoordinator,
) -> None:
    run_polling_loop(app_coordinator, seconds=0.01)

    assert app_coordinator.scale_reader is None


# ---------------------------------------------------------------------------
# Applying readings directly
# ---------------------------------------------------------------------------


def serial_reader_stub() -> StubScaleReader:
    """Reader double that reports a wired RS232 indicator."""
    return StubScaleReader(is_simulator=False)


def test_apply_scale_reading_updates_the_shell_state(
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    app_coordinator._apply_scale_reading(
        stable_reading("15000.00"),
        serial_reader_stub(),
    )

    assert app_coordinator.state.weight_kg == Decimal("15000.00")
    assert app_coordinator.state.weight_stable is True
    assert app_coordinator.state.weight_display == "15.000,00"
    assert app_coordinator._weight_value.value == "15.000,00"
    assert fake_page.updates == 1


def test_apply_scale_reading_skips_duplicate_signatures(
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    reader = serial_reader_stub()
    app_coordinator._apply_scale_reading(stable_reading("15000.00"), reader)
    app_coordinator._apply_scale_reading(stable_reading("15000.00"), reader)

    assert fake_page.updates == 1


def test_apply_scale_reading_refreshes_when_the_stability_changes(
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    reader = serial_reader_stub()
    app_coordinator._apply_scale_reading(stable_reading("15000.00"), reader)
    app_coordinator._apply_scale_reading(
        ScaleReading(weight_kg=Decimal("15000.00"), is_stable=False, is_connected=True),
        reader,
    )

    assert fake_page.updates == 2
    assert app_coordinator.state.weight_stable is False


def test_apply_scale_reading_is_ignored_while_closing(
    app_coordinator: AppCoordinator,
    fake_page: FakePage,
) -> None:
    app_coordinator._closing = True

    app_coordinator._apply_scale_reading(
        stable_reading("15000.00"),
        serial_reader_stub(),
    )

    assert app_coordinator.state.weight_kg is None
    assert fake_page.updates == 0


# ---------------------------------------------------------------------------
# Shutdown
# ---------------------------------------------------------------------------


def test_stop_scale_reader_closes_the_port_and_clears_the_state() -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    reader = StubScaleReader()
    coordinator.start_scale_reader(reader)

    coordinator.stop_scale_reader()

    assert reader.close_calls == 1
    assert coordinator.scale_reader is None
    assert coordinator.is_scale_polling is False
    assert coordinator.state.weight_kg is None
    assert coordinator._weight_status.value == "Indikator terputus"


def test_stop_scale_reader_is_idempotent() -> None:
    coordinator = AppCoordinator(RecordingPage())
    reader = StubScaleReader()
    coordinator.start_scale_reader(reader)

    coordinator.stop_scale_reader()
    coordinator.stop_scale_reader()

    assert reader.close_calls == 1


def test_stop_scale_reader_survives_a_failing_close() -> None:
    class BrokenCloseReader(StubScaleReader):
        def close(self) -> None:
            self.close_calls += 1
            raise RuntimeError("driver serial gagal")

    coordinator = AppCoordinator(RecordingPage())
    reader = BrokenCloseReader()
    coordinator.start_scale_reader(reader)

    coordinator.stop_scale_reader()

    assert reader.close_calls == 1
    assert coordinator.scale_reader is None
    assert coordinator.state.weight_kg is None
    assert coordinator._weight_status.value == "Indikator terputus"


def test_window_close_event_stops_the_scale_reader() -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    reader = StubScaleReader()
    coordinator.start_scale_reader(reader)

    page.window.on_event(type("Event", (), {"data": "close"})())

    assert reader.close_calls == 1
    assert coordinator.scale_reader is None
    assert coordinator.state.weight_kg is None
    assert coordinator.state.scale_status == shell_state.SCALE_STATUS_DISCONNECTED



# ---------------------------------------------------------------------------
# Live reload of the indicator configuration (Settings menu)
# ---------------------------------------------------------------------------
def install_fake_reader(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Replace ``app_coordinator.ScaleReader`` and return the created readers."""
    created: list[Any] = []

    class FakeReader(StubScaleReader):
        def __init__(self, config: object = None, **kwargs: object) -> None:
            is_simulator = bool(getattr(config, "is_simulator", False))
            super().__init__(is_simulator=is_simulator)
            self.config = config
            created.append(self)

    monkeypatch.setattr(app_module, "ScaleReader", FakeReader)
    return created


def test_restart_scale_reader_uses_the_stored_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = RecordingPage()
    coordinator = AppCoordinator(page)
    created = install_fake_reader(monkeypatch)
    previous = StubScaleReader()
    coordinator.start_scale_reader(previous)

    config = coordinator.restart_scale_reader(
        SimpleNamespace(com_port="COM7", baudrate=19200)
    )

    assert config.com_port == "COM7"
    assert config.baudrate == 19200
    assert previous.close_calls == 1
    assert coordinator.scale_reader is created[0]
    assert created[0].open_calls >= 1
    assert page.scheduled == ["_poll_scale_loop", "_poll_scale_loop"]
    assert coordinator.is_scale_polling is True


def test_restart_scale_reader_without_a_row_falls_back_to_the_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = AppCoordinator(RecordingPage())
    created = install_fake_reader(monkeypatch)

    config = coordinator.restart_scale_reader(None)

    assert created[0].config is config
    assert config.baudrate > 0


def test_apply_scale_config_replaces_the_reader_without_a_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakePage()
    coordinator = AppCoordinator(page)
    created = install_fake_reader(monkeypatch)
    previous = StubScaleReader()
    coordinator.start_scale_reader(previous)

    config = asyncio.run(
        coordinator.apply_scale_config(
            SimpleNamespace(com_port="COM4", baudrate=9600)
        )
    )

    assert config.com_port == "COM4"
    assert config.baudrate == 9600
    assert previous.close_calls == 1
    assert coordinator.scale_reader is created[0]
    assert created[0].open_calls >= 1
    assert coordinator.is_scale_polling is True
    assert "_poll_scale_loop" in page.tasks


def test_apply_scale_config_closes_the_new_reader_when_the_app_is_closing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = AppCoordinator(RecordingPage())
    created = install_fake_reader(monkeypatch)
    coordinator._closing = True

    asyncio.run(
        coordinator.apply_scale_config(
            SimpleNamespace(com_port="COM4", baudrate=9600)
        )
    )

    assert created[0].close_calls == 1
    assert coordinator.scale_reader is None
    assert coordinator.is_scale_polling is False


def test_a_replaced_polling_loop_stops_reading_the_old_reader() -> None:
    coordinator = AppCoordinator(FakePage())
    stale = StubScaleReader()
    coordinator._scale_reader = stale
    coordinator._scale_running = True
    stale_generation = coordinator._scale_generation
    coordinator._scale_generation += 1

    asyncio.run(coordinator._poll_scale_loop(stale_generation))

    assert stale.read_once_calls == 0

