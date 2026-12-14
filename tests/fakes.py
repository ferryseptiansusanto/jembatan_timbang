"""Headless Flet fakes and Logic doubles shared by the test suites (Task 0.2.1).

``FakePage`` mimics the slice of the Flet 1.x ``Page`` API used by
``core.app_coordinator.AppCoordinator``; ``run_task`` executes the scheduled
coroutine synchronously so the async coordinator code stays deterministic inside
``pytest``. ``StubAuthLogic`` replaces the database backed
``modules.auth.auth_logic.AuthLogic`` for the coordinator and e2e flows.

Task 1.1.1 adds the hardware doubles: ``FakeSerialPort``/``FakeSerialFactory``
replace ``serial.Serial`` and ``StubScaleReader`` replaces the blocking
``hardware.serial_reader.ScaleReader`` so the coordinator tests never touch a real
COM port. Task 1.2.1 adds ``StubSettingsLogic`` for the Settings coordinator.
Task T3.2.1 adds ``StubWeighingLogic`` and ``FakeFilePicker`` for the two stage
weighing coordinator.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from core.permissions import ROLE_ADMIN, ROLE_OPERATOR
from hardware.plugins.base import ACTION_OPEN_GATE, PluginOutcome
from hardware.plugins.camera_spec import CAMERA_ROLE_PLATE, CameraSpec
from hardware.serial_reader import ScaleReading
from modules.auth.auth_state import AuthState, OperatorOption
from modules.dashboard.dashboard_state import (
    PLUGIN_CCTV,
    PLUGIN_GATE,
    PLUGIN_LABELS,
    PLUGIN_RFID_ANPR,
    WEIGHING_MENU_KEY,
    DailySummary,
    DashboardState,
    PluginStatus,
    is_open_weighing_shortcut,
)
from modules.settings.settings_logic import BackupResult, ScaleConnection
from modules.settings.settings_state import CameraRow, SettingsState, UserRow
from modules.weighing.weighing_logic import compute_preview
from modules.weighing.weighing_state import (
    FLOW_IN,
    ChoiceOption,
    CloseRequest,
    OpenTicketRow,
    VoidRequest,
    WeighingState,
    WeightPreview,
    WeightThreshold,
)

PASSWORD = "Rahasia#2026"

SETTINGS_FORM: dict[str, str] = {
    "com_port": "COM3",
    "baudrate": "9600",
    "data_bits": "8",
    "parity": "N",
    "stop_bits": "1",
    "flow_control": "NONE",
    "base_image_url": "D:/timbang/images",
    "loadcell_count": "4",
    "loadcell_capacity_kg": "50000.00",
    "loadcell_error_percent": "0.1000",
    "min_net_weight_kg": "50.00",
}
STUB_MARGIN_ERROR_KG = Decimal("200.00")
STUB_VALID_THRESHOLD_KG = Decimal("250.00")
STUB_MIN_NET_KG = Decimal("50.00")
STUB_SUPERVISOR_PIN = "2468"
STUB_THRESHOLD_MESSAGE = (
    "Netto 200,00 kg belum melebihi ambang batas valid 250,00 kg. "
    "Tutup sebagai Batal Muat (Zero-Net) atau minta otorisasi PIN Supervisor."
)


def stub_threshold(
    *,
    min_net_kg: Decimal = STUB_MIN_NET_KG,
    margin_kg: Decimal = STUB_MARGIN_ERROR_KG,
    threshold_kg: Decimal = STUB_VALID_THRESHOLD_KG,
) -> WeightThreshold:
    """Two layer tolerance used by the coordinator and view tests."""
    return WeightThreshold(
        min_net_weight_kg=min_net_kg,
        margin_error_kg=margin_kg,
        threshold_kg=threshold_kg,
    )


def stub_preview(
    *,
    gross_kg: Decimal = Decimal("18500.00"),
    tare_kg: Decimal = Decimal("18300.00"),
    net_kg: Decimal = Decimal("200.00"),
) -> WeightPreview:
    """Timbang 2 preview of the blocked ``OPEN`` ticket ``WB-...-0002``."""
    return WeightPreview(
        gross_kg=gross_kg,
        tare_kg=tare_kg,
        net_kg=net_kg,
        flow_type=FLOW_IN,
    )


def stub_close_request(
    *,
    ticket_id: int = 7,
    ticket_no: str = "WB-20261208-0002",
    plate_number: str = "B1234XY",
    preview: WeightPreview | None = None,
    threshold: WeightThreshold | None = None,
) -> CloseRequest:
    """Pending two layer tolerance decision for the blocked ticket."""
    return CloseRequest(
        ticket_id=ticket_id,
        ticket_no=ticket_no,
        plate_number=plate_number,
        weight_2_kg=Decimal("18300.00"),
        preview=preview if preview is not None else stub_preview(),
        threshold=threshold if threshold is not None else stub_threshold(),
    )


def stub_void_request(
    *,
    ticket_id: int = 7,
    ticket_no: str = "WB-20261208-0002",
    plate_number: str = "B1234XY",
) -> VoidRequest:
    """Ticket selected for cancellation in the ``VOID`` dialog tests."""
    return VoidRequest(
        ticket_id=ticket_id,
        ticket_no=ticket_no,
        plate_number=plate_number,
    )


class FakeWindow:
    """Stand-in for ``flet.Window`` (close event handler + close call)."""

    def __init__(self) -> None:
        self.on_event: Callable[[Any], None] | None = None
        self.closed = False
        self.width: int | None = None
        self.height: int | None = None
        self.min_width: int | None = None
        self.min_height: int | None = None

    def close(self) -> None:
        self.closed = True


class FakePage:
    """Minimal ``ft.Page`` replacement used by the coordinator tests."""

    LONG_RUNNING_TASKS: frozenset[str] = frozenset({"_poll_scale_loop"})

    def __init__(self) -> None:
        self.controls: list[Any] = []
        self.window = FakeWindow()
        self.on_close: Callable[[Any], None] | None = None
        self.on_keyboard_event: Callable[[Any], Any] | None = None
        self.dialogs: list[Any] = []
        self.updates = 0
        self.title: str | None = None
        self.theme: Any = None
        self.theme_mode: Any = None
        self.tasks: list[str] = []

    def update(self) -> None:
        self.updates += 1

    def show_dialog(self, dialog: Any) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> Any | None:
        return self.dialogs.pop() if self.dialogs else None

    def run_task(
        self,
        handler: Callable[..., Awaitable[Any]],
        *args: Any,
    ) -> None:
        name = getattr(handler, "__name__", repr(handler))
        self.tasks.append(name)
        if name in self.LONG_RUNNING_TASKS:
            return
        asyncio.run(handler(*args))

    @property
    def last_dialog(self) -> Any | None:
        return self.dialogs[-1] if self.dialogs else None


def sample_options() -> list[OperatorOption]:
    """Two operators: the default admin and one plain operator."""
    return [
        OperatorOption(
            user_id=1,
            username="admin",
            full_name="Ferry",
            role=ROLE_ADMIN,
        ),
        OperatorOption(
            user_id=2,
            username="operator1",
            full_name="Operator Satu",
            role=ROLE_OPERATOR,
        ),
    ]


class StubAuthLogic:
    """Duck typed replacement for :class:`modules.auth.auth_logic.AuthLogic`."""

    def __init__(
        self,
        state: AuthState,
        *,
        password: str = PASSWORD,
        accounts: list[OperatorOption] | None = None,
    ) -> None:
        self.state = state
        self.password = password
        self.accounts = sample_options() if accounts is None else list(accounts)
        self.load_calls = 0
        self.authenticate_calls: list[tuple[int | None, str | None]] = []
        self.events: list[tuple[str, int | None]] = []
        self.load_error: Exception | None = None
        self.authenticate_error: Exception | None = None

    def load_operator_options(self) -> list[OperatorOption]:
        self.load_calls += 1
        if self.load_error is not None:
            raise self.load_error
        self.state.set_operator_options(list(self.accounts))
        return list(self.accounts)

    def authenticate(
        self,
        operator_id: int | None,
        password: str | None,
    ) -> OperatorOption:
        self.authenticate_calls.append((operator_id, password))
        if self.authenticate_error is not None:
            raise self.authenticate_error
        if operator_id is None:
            raise ValueError("Pilih operator terlebih dahulu.")
        if not (password or "").strip():
            raise ValueError("Password wajib diisi.")
        if password != self.password:
            raise ValueError("Password salah. Silakan coba lagi.")
        option = self.state.find_operator(operator_id)
        if option is None:
            raise ValueError("Operator tidak ditemukan.")
        return option

    def record_lock(self, user_id: int | None) -> None:
        self.events.append(("LOCK_SCREEN", user_id))

    def record_logout(self, user_id: int | None) -> None:
        self.events.append(("LOGOUT", user_id))


class FakeSerialPort:
    """In-memory stand-in for ``serial.Serial`` (Task 1.1.1).

    ``frames`` is the payload queue returned by :meth:`readline`: a ``bytes``
    payload simulates a normal frame, ``b""`` simulates a read timeout, and an
    ``Exception`` instance simulates an unplugged cable.
    """

    def __init__(
        self,
        frames: Iterable[str | bytes | Exception] = (),
        *,
        close_error: Exception | None = None,
    ) -> None:
        self._frames = list(frames)
        self.close_error = close_error
        self.closed = False
        self.reset_calls = 0
        self.written: list[bytes] = []

    def readline(self) -> bytes:
        """Return the next queued frame (or raise the queued failure)."""
        if not self._frames:
            return b""
        frame = self._frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        if isinstance(frame, str):
            return frame.encode("ascii")
        return frame

    def write(self, payload: bytes) -> int:
        """Record a simulated outgoing payload."""
        self.written.append(payload)
        return len(payload)

    def reset_input_buffer(self) -> None:
        """Count the input buffer flushes issued by the reader."""
        self.reset_calls += 1

    def close(self) -> None:
        """Mark the port closed (or raise the queued close failure)."""
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


class FakeSerialFactory:
    """Callable replacement for ``serial.Serial`` used as ``serial_factory``."""

    def __init__(
        self,
        frames: Iterable[str | bytes | Exception] = (),
        *,
        open_error: Exception | None = None,
    ) -> None:
        self._frames = list(frames)
        self.open_error = open_error
        self.open_calls: list[dict[str, Any]] = []
        self.ports: list[FakeSerialPort] = []

    def __call__(self, **kwargs: Any) -> FakeSerialPort:
        """Pretend to open the port, returning a fresh :class:`FakeSerialPort`."""
        self.open_calls.append(kwargs)
        if self.open_error is not None:
            raise self.open_error
        port = FakeSerialPort(self._frames)
        self.ports.append(port)
        return port

    @property
    def last_port(self) -> FakeSerialPort | None:
        """The most recently opened port, or ``None`` when opening always failed."""
        return self.ports[-1] if self.ports else None


class StubScaleReader:
    """Duck typed replacement for ``hardware.serial_reader.ScaleReader``."""

    def __init__(
        self,
        readings: Iterable[ScaleReading] | None = None,
        *,
        is_simulator: bool = True,
        poll_interval_s: float = 0.01,
        reconnect_interval_s: float = 0.01,
        error: Exception | None = None,
        open_result: bool = True,
    ) -> None:
        self.readings = list(readings or [])
        self.is_simulator = is_simulator
        self.poll_interval_s = poll_interval_s
        self.reconnect_interval_s = reconnect_interval_s
        self.error = error
        self.open_result = open_result
        self.default_reading = ScaleReading(
            weight_kg=Decimal("0.00"),
            is_stable=True,
            is_connected=True,
        )
        self.read_once_calls = 0
        self.open_calls = 0
        self.close_calls = 0
        self.closed = False

    def open(self) -> bool:
        """Record the open attempt without touching hardware."""
        self.open_calls += 1
        return self.open_result

    def close(self) -> None:
        """Record the shutdown request."""
        self.close_calls += 1
        self.closed = True

    def read_once(self) -> ScaleReading:
        """Return the next scripted reading (or raise the scripted failure)."""
        self.read_once_calls += 1
        if self.error is not None:
            raise self.error
        if self.readings:
            return self.readings.pop(0)
        return self.default_reading


class StubSettingsLogic:
    """Duck typed replacement for ``modules.settings.settings_logic.SettingsLogic``."""

    def __init__(self, state: SettingsState) -> None:
        self.state = state
        self.load_calls = 0
        self.preview_calls = 0
        self.save_calls: list[int | None] = []
        self.backup_calls: list[int | None] = []
        self.password_calls: list[tuple[Any, ...]] = []
        self.load_error: Exception | None = None
        self.save_error: Exception | None = None
        self.backup_error: Exception | None = None
        self.password_error: Exception | None = None
        self.connection_error: Exception | None = None
        self.connection_calls = 0
        self.connection_result: ScaleConnection | None = None
        self.save_result = True
        self.password_result = True
        self.backup_result: BackupResult | None = None
        # --- role based cameras (Task 5.5.2) ----------------------------
        self.cameras: list[CameraRow] = []
        self.camera_load_calls = 0
        self.camera_load_error: Exception | None = None
        self.save_camera_calls: list[int | None] = []
        self.save_camera_error: Exception | None = None
        self.save_camera_result = True
        self.delete_camera_calls: list[int | None] = []
        self.delete_camera_error: Exception | None = None
        self.delete_camera_result = True
        self.test_camera_calls = 0
        self.test_camera_error: Exception | None = None
        self.test_camera_result = True
        # --- user management (Task 5.6.1) --------------------------------
        self.users: list[UserRow] = []
        self.user_load_calls = 0
        self.user_load_error: Exception | None = None
        self.save_user_calls: list[tuple[int | None, str | None]] = []
        self.save_user_error: Exception | None = None
        self.save_user_result = True
        self.toggle_user_calls: list[
            tuple[int | None, int | None, str | None]
        ] = []
        self.toggle_user_error: Exception | None = None
        self.toggle_user_result = True

    def load_config(self) -> None:
        """Pretend to read ``scale_configs`` and fill the form."""
        self.load_calls += 1
        if self.load_error is not None:
            raise self.load_error
        self.state.load_values(dict(SETTINGS_FORM), config_id=1)
        self.preview_thresholds()

    def preview_thresholds(self) -> tuple[Decimal, Decimal]:
        """Fill the read-only summary without running the real formula."""
        self.preview_calls += 1
        self.state.set_thresholds(STUB_MARGIN_ERROR_KG, STUB_VALID_THRESHOLD_KG)
        return STUB_MARGIN_ERROR_KG, STUB_VALID_THRESHOLD_KG

    def save_settings(self, user_id: int | None = None) -> bool:
        """Record the save request without touching the database."""
        self.save_calls.append(user_id)
        if self.save_error is not None:
            raise self.save_error
        if self.save_result:
            self.state.success_message = "Pengaturan timbangan berhasil disimpan."
        return self.save_result

    def read_connection(self) -> ScaleConnection | None:
        """Return the scripted ``scale_configs`` connection (``None`` = ``.env``)."""
        self.connection_calls += 1
        if self.connection_error is not None:
            raise self.connection_error
        return self.connection_result

    def export_backup(
        self,
        destination_dir: str | Path | None = None,
        *,
        user_id: int | None = None,
    ) -> BackupResult:
        """Return a scripted backup result (or raise the scripted failure)."""
        self.backup_calls.append(user_id)
        if self.backup_error is not None:
            raise self.backup_error
        if self.backup_result is not None:
            return self.backup_result
        result = BackupResult(
            path=Path("backups") / "backup-jembatan-timbang-20260101-101010.json",
            table_counts={"users": 1, "scale_configs": 1},
            created_at=datetime(2026, 1, 1, 10, 10, 10),
        )
        self.state.last_backup_name = result.file_name
        return result

    def change_password(
        self,
        user_id: int | None,
        current_password: str | None,
        new_password: str | None,
        confirm_password: str | None,
    ) -> bool:
        """Record the password change request and publish a scripted outcome."""
        self.password_calls.append(
            (user_id, current_password, new_password, confirm_password)
        )
        if self.password_error is not None:
            raise self.password_error
        if not self.password_result:
            self.state.password_error_message = "Password lama salah."
            return False
        self.state.clear_password_secrets()
        self.state.password_success_message = "Password berhasil diganti."
        return True

    # ------------------------------------------------------------------
    # Role based camera editor (Task 5.5.2)
    # ------------------------------------------------------------------
    def load_cameras(self) -> list[CameraRow]:
        """Publish the scripted ``cameras`` rows on the state."""
        self.camera_load_calls += 1
        if self.camera_load_error is not None:
            raise self.camera_load_error
        self.state.load_cameras(list(self.cameras))
        return list(self.cameras)

    def open_camera(self, camera_id: int | None) -> CameraRow | None:
        """Open one scripted camera in the editor form."""
        self.state.select_camera(camera_id)
        return self.state.selected_camera

    def new_camera(self) -> None:
        """Reset the editor to a blank ``Kamera Baru`` form."""
        self.state.start_new_camera()

    def save_camera(self, user_id: int | None = None) -> bool:
        """Record the save request and publish a scripted outcome."""
        self.save_camera_calls.append(user_id)
        if self.save_camera_error is not None:
            raise self.save_camera_error
        if not self.save_camera_result:
            self.state.error_message = "Kode kamera CAM-PLAT sudah dipakai."
            return False
        self.state.success_message = "Kamera CAM-PLAT berhasil disimpan."
        return True

    def delete_camera(self, user_id: int | None = None) -> bool:
        """Record the delete request and publish a scripted outcome."""
        self.delete_camera_calls.append(user_id)
        if self.delete_camera_error is not None:
            raise self.delete_camera_error
        if not self.delete_camera_result:
            self.state.error_message = "Kamera yang dipilih tidak ditemukan."
            return False
        self.state.success_message = "Kamera CAM-PLAT berhasil dihapus."
        return True

    async def test_camera_connection(self) -> bool:
        """Return the scripted ``Uji Koneksi`` outcome."""
        self.test_camera_calls += 1
        if self.test_camera_error is not None:
            raise self.test_camera_error
        if self.test_camera_result:
            self.state.set_camera_test(True, "Koneksi kamera CAM-PLAT berhasil.")
        else:
            self.state.set_camera_test(False, "Koneksi kamera CAM-PLAT gagal.")
        return self.test_camera_result

    # ------------------------------------------------------------------
    # User management (Task 5.6.1)
    # ------------------------------------------------------------------
    def load_users(self) -> list[UserRow]:
        """Publish the scripted ``users`` rows on the state."""
        self.user_load_calls += 1
        if self.user_load_error is not None:
            raise self.user_load_error
        self.state.load_users(list(self.users))
        return list(self.users)

    def open_user(self, user_id: int | None) -> UserRow | None:
        """Open one scripted account in the editor form."""
        self.state.select_user(user_id)
        return self.state.selected_user

    def new_user(self) -> None:
        """Reset the editor to a blank ``Pengguna Baru`` form."""
        self.state.start_new_user()

    def save_user(
        self,
        actor_id: int | None = None,
        *,
        actor_role: str | None = None,
    ) -> bool:
        """Record the save request and publish a scripted outcome."""
        self.save_user_calls.append((actor_id, actor_role))
        if self.save_user_error is not None:
            raise self.save_user_error
        if not self.save_user_result:
            self.state.error_message = "Username admin sudah dipakai akun lain."
            return False
        self.state.success_message = "Pengguna operator1 berhasil disimpan."
        return True

    def toggle_user_active(
        self,
        user_id: int | None = None,
        *,
        actor_id: int | None = None,
        actor_role: str | None = None,
    ) -> bool:
        """Record the activation request and publish a scripted outcome."""
        self.toggle_user_calls.append((user_id, actor_id, actor_role))
        if self.toggle_user_error is not None:
            raise self.toggle_user_error
        if not self.toggle_user_result:
            self.state.error_message = "Akun pengguna tidak ditemukan."
            return False
        self.state.success_message = "Akun operator1 dinonaktifkan."
        return True


class RecordingPage(FakePage):
    """``FakePage`` that records async tasks but never blocks on long loops.

    Task T3.1.1 adds the dashboard live sync (``_live_loop``) and the scale
    polling loop; executing those with :class:`FakePage` would hang the test, so
    the long running tasks are only recorded.
    """

    LONG_RUNNING_TASKS = frozenset(
        {"_live_loop", "_camera_loop", "_poll_scale_loop"}
    )

    def run_task(
        self,
        handler: Callable[..., Awaitable[Any]],
        *args: Any,
    ) -> None:
        name = getattr(handler, "__name__", repr(handler))
        self.tasks.append(name)
        if name in self.LONG_RUNNING_TASKS:
            return
        asyncio.run(handler(*args))


class StubDashboardLogic:
    """Duck typed replacement for the ``modules.dashboard`` Logic layer."""

    def __init__(self, state: DashboardState) -> None:
        self.state = state
        self.refresh_calls = 0
        self.refresh_days: list[Any] = []
        self.shortcut_keys: list[str | None] = []
        self.refresh_error: Exception | None = None
        self.summary = DailySummary(
            open_count=2,
            closed_count=5,
            void_count=1,
            net_tonnage_kg=Decimal("12340.00"),
        )
        self.plugins = [
            PluginStatus(
                key=PLUGIN_CCTV,
                label=PLUGIN_LABELS[PLUGIN_CCTV],
                enabled=True,
            ),
            PluginStatus(
                key=PLUGIN_GATE,
                label=PLUGIN_LABELS[PLUGIN_GATE],
                enabled=False,
            ),
            PluginStatus(
                key=PLUGIN_RFID_ANPR,
                label=PLUGIN_LABELS[PLUGIN_RFID_ANPR],
                enabled=True,
            ),
        ]

    def refresh(self, day: Any = None) -> DailySummary:
        """Publish the scripted summary and plugin chips on the state."""
        self.refresh_calls += 1
        self.refresh_days.append(day)
        if self.refresh_error is not None:
            raise self.refresh_error
        self.state.set_summary(self.summary)
        self.state.set_plugins(self.plugins)
        return self.summary

    def shortcut_target(self, key: Any) -> str | None:
        """Resolve ``F2`` to the ``Transaksi`` menu key."""
        normalised = key if isinstance(key, str) else None
        self.shortcut_keys.append(normalised)
        if is_open_weighing_shortcut(normalised):
            return WEIGHING_MENU_KEY
        return None


class StubWeighingLogic:
    """Duck typed replacement for the ``modules.weighing`` Logic layer."""

    def __init__(self, state: WeighingState) -> None:
        self.state = state
        self.session_calls: list[tuple[int | None, str | None]] = []
        self.reference_calls = 0
        self.queue_calls = 0
        self.preview_calls = 0
        self.stage_1_calls: list[Any] = []
        self.stage_2_calls: list[int | None] = []
        self.stage_2_options: list[dict[str, Any]] = []
        self.void_calls: list[tuple[int | None, str | None, str | None]] = []
        self.photo_calls: list[Any] = []
        self.reference_error: Exception | None = None
        self.queue_error: Exception | None = None
        self.stage_1_error: Exception | None = None
        self.stage_2_error: Exception | None = None
        self.void_error: Exception | None = None
        self.photo_error: Exception | None = None
        self.plugin_config_calls = 0
        self.plugin_config: dict[str, object] = {}
        self.plugin_config_error: Exception | None = None
        self.camera_specs: tuple[CameraSpec, ...] = ()
        self.camera_specs_calls = 0
        self.camera_specs_error: Exception | None = None
        self.snapshot_calls: list[tuple[Any, dict[str, str], str]] = []
        self.snapshot_error: Exception | None = None
        self.ticket_no = "WB-20261208-0001"
        self.voided_ticket_no = "WB-20261208-0002"
        self.threshold: WeightThreshold | None = None
        self.photo_file_name = "SJ-20261208-091500-B1234XY.jpg"
        self.photo_relative_path = f"2026/12/{self.photo_file_name}"
        self.zero_band_kg = Decimal("10.00")
        self.partners = [ChoiceOption(value=1, label="CUST-001 - PT Sumber Makmur")]
        self.materials = [ChoiceOption(value=1, label="MTL-001 - Pasir Beton")]
        self.rows = [
            OpenTicketRow(
                ticket_id=7,
                ticket_no="WB-20261208-0002",
                plate_number="B1234XY",
                weight_1_kg=Decimal("18500.00"),
                time_1_display="08/12/2026 08:30",
                partner_name="PT Sumber Makmur",
                material_name="Pasir Beton",
                supplier_weight_kg=Decimal("12000.00"),
            )
        ]

    def apply_session(
        self,
        user_id: int | None,
        role: str | None = None,
    ) -> None:
        """Record the signed in identity of the shell."""
        self.session_calls.append((user_id, role))

    def load_reference_data(self) -> None:
        """Publish the scripted dropdown choices and ``zero_band_kg``."""
        self.reference_calls += 1
        if self.reference_error is not None:
            raise self.reference_error
        self.state.set_options(self.partners, self.materials)
        self.state.apply_scale_config(self.zero_band_kg)
        self.state.apply_threshold(self.threshold)

    def refresh_open_tickets(self) -> None:
        """Publish the scripted ``OPEN`` queue."""
        self.queue_calls += 1
        if self.queue_error is not None:
            raise self.queue_error
        self.state.set_open_tickets(self.rows)

    def update_live_preview(
        self,
        weight_2_kg: Decimal | None = None,
    ) -> WeightPreview | None:
        """Recompute the preview exactly like the real Logic layer does."""
        self.preview_calls += 1
        ticket = self.state.selected_ticket
        if ticket is None or ticket.weight_1_kg is None:
            self.state.preview = None
            return None
        raw_weight = weight_2_kg if weight_2_kg is not None else self.state.weight_kg
        if raw_weight is None:
            self.state.preview = None
            return None
        preview = compute_preview(
            ticket.weight_1_kg,
            Decimal(str(raw_weight)),
            ticket.supplier_weight_kg,
        )
        self.state.preview = preview
        return preview

    def register_stage_1(self, payload: Any = None) -> str | None:
        """Pretend to store Timbang 1 and issue the ``OPEN`` ticket."""
        self.stage_1_calls.append(payload)
        if self.stage_1_error is not None:
            raise self.stage_1_error
        self.state.apply_stage_1_saved(self.ticket_no)
        self.state.success_message = f"Tiket {self.ticket_no} dibuat (OPEN)."
        self.refresh_open_tickets()
        return self.ticket_no

    def close_stage_2(
        self,
        ticket_id: int | None = None,
        *,
        zero_net: bool = False,
        supervisor_pin: str | None = None,
    ) -> WeightPreview | None:
        """Pretend to close the selected ticket with the Timbang 2 weight.

        When :attr:`threshold` is configured the stub mimics the two layer
        tolerance of the real Logic layer: a Netto that does not exceed the
        threshold raises ``ValueError`` and opens ``state.close_request``
        unless ``zero_net`` or ``supervisor_pin`` resolves the decision.
        """
        self.stage_2_calls.append(ticket_id)
        self.stage_2_options.append(
            {"zero_net": zero_net, "supervisor_pin": supervisor_pin}
        )
        if self.stage_2_error is not None:
            raise self.stage_2_error
        preview = self.update_live_preview()
        if preview is None:
            self.state.error_message = (
                "Pilih tiket OPEN yang akan ditimbang keluar terlebih dahulu."
            )
            return None
        if (
            self.threshold is not None
            and not zero_net
            and not supervisor_pin
            and self.threshold.requires_decision(preview.net_kg)
        ):
            ticket = self.state.selected_ticket
            self.state.begin_close_decision(
                CloseRequest(
                    ticket_id=ticket_id or self.state.selected_ticket_id or 0,
                    ticket_no=ticket.ticket_no if ticket else self.ticket_no,
                    plate_number=ticket.plate_number if ticket else "",
                    weight_2_kg=preview.tare_kg,
                    preview=preview,
                    threshold=self.threshold,
                )
            )
            raise ValueError(STUB_THRESHOLD_MESSAGE)
        if zero_net:
            preview = WeightPreview(
                gross_kg=preview.gross_kg,
                tare_kg=preview.tare_kg,
                net_kg=Decimal("0.00"),
                flow_type="ZERO_NET",
                supplier_weight_kg=preview.supplier_weight_kg,
                weight_variance_kg=None,
            )
        self.state.apply_ticket_closed(self.ticket_no, preview)
        self.state.success_message = f"Tiket {self.ticket_no} ditutup (CLOSED)."
        return preview

    def void_ticket(
        self,
        ticket_id: int | None = None,
        *,
        reason: str | None = None,
        supervisor_pin: str | None = None,
    ) -> str | None:
        """Pretend to cancel the ticket after the reason and PIN checks."""
        self.void_calls.append((ticket_id, reason, supervisor_pin))
        if self.void_error is not None:
            raise self.void_error
        if not (reason or "").strip():
            self.state.set_dialog_error("Alasan pembatalan wajib diisi.")
            return None
        if (supervisor_pin or "").strip() != STUB_SUPERVISOR_PIN:
            self.state.set_dialog_error(
                "PIN Supervisor/Admin salah. Pembatalan ditolak."
            )
            return None
        self.state.apply_ticket_voided(self.voided_ticket_no)
        self.state.success_message = (
            f"Tiket {self.voided_ticket_no} dibatalkan (VOID)."
        )
        self.refresh_open_tickets()
        return self.voided_ticket_no

    def store_photo(
        self,
        source_path: Any = None,
        *,
        storage_root: Any = None,
    ) -> str | None:
        """Pretend to copy the picked photo into ``BASE_IMAGE_URL``."""
        self.photo_calls.append(source_path)
        if self.photo_error is not None:
            raise self.photo_error
        self.state.set_photo(self.photo_relative_path, self.photo_file_name)
        self.state.success_message = (
            f"Foto Surat Jalan '{self.photo_file_name}' tersimpan."
        )
        return self.photo_relative_path

    def read_plugin_config(self) -> dict[str, object]:
        """Return the scripted ``scale_configs`` plugin columns."""
        self.plugin_config_calls += 1
        if self.plugin_config_error is not None:
            raise self.plugin_config_error
        return dict(self.plugin_config)

    def read_camera_specs(self) -> tuple[CameraSpec, ...]:
        """Return the scripted ``cameras`` rows of the station."""
        self.camera_specs_calls += 1
        if self.camera_specs_error is not None:
            raise self.camera_specs_error
        return tuple(self.camera_specs)

    def attach_snapshots(
        self,
        ticket_no: Any = None,
        paths: Any = None,
        *,
        stage: str = "IN",
    ) -> dict[str, str]:
        """Pretend to store the relative CCTV paths of ``stage``."""
        batch = {str(role): str(path) for role, path in (paths or {}).items()}
        self.snapshot_calls.append((ticket_no, batch, stage))
        if self.snapshot_error is not None:
            raise self.snapshot_error
        return batch


class StubPluginManager:
    """Duck typed replacement for ``HardwarePluginManager`` (Task T4.1.1)."""

    def __init__(self) -> None:
        self.configs: list[dict[str, object]] = []
        self.cameras: list[tuple[CameraSpec, ...]] = []
        self.stage_queries: list[str] = []
        self.active: tuple[str, ...] = ()
        self.started = 0
        self.stopped = 0
        self.snapshots: list[dict[str, Any]] = []
        self.gates: list[dict[str, Any]] = []
        self.detections = 0
        self.snapshot_path = "2026/12/WB-20261208-0001_B1234XY_in.jpg"
        self.snapshot_paths: dict[str, str] | None = None
        self.snapshot_error: Exception | None = None
        self.gate_success = True
        self.gate_skipped = True
        self.gate_error: Exception | None = None
        self.detected_plate = ""
        self.detect_error: Exception | None = None
        self.last_detected_for = ""
        self.previews: list[dict[str, str]] = []
        self.preview_bytes = b"\xff\xd8\xff\xe0preview-frame"
        self.preview_role_bytes: dict[str, bytes] = {}
        self.preview_error: Exception | None = None
        self.preview_role_errors: dict[str, Exception] = {}
        self.start_error: Exception | None = None
        self.stop_error: Exception | None = None

    def apply_config(
        self,
        config: Any,
        *,
        cameras: Any = None,
    ) -> tuple[str, ...]:
        """Record the plugin columns and the ``cameras`` rows."""
        self.configs.append(dict(config or {}))
        self.cameras.append(tuple(cameras or ()))
        return self.active

    def start(self) -> tuple[str, ...]:
        """Record the start of the enabled plugins."""
        if self.start_error is not None:
            raise self.start_error
        self.started += 1
        return self.active

    def stop(self) -> None:
        """Record the shutdown of the plugins."""
        if self.stop_error is not None:
            raise self.stop_error
        self.stopped += 1

    def cameras_for_stage(self, stage: str) -> tuple[CameraSpec, ...]:
        """Return the scripted usable cameras that fire at ``stage``."""
        self.stage_queries.append(stage)
        specs = self.cameras[-1] if self.cameras else ()
        return tuple(
            spec
            for spec in specs
            if spec.is_usable and spec.handles_stage(stage)
        )

    async def capture_snapshots(
        self,
        *,
        stage: str,
        ticket_no: str = "",
        plate_number: str = "",
    ) -> dict[str, str]:
        """Return the scripted ``{role: relative path}`` snapshot batch."""
        self.snapshots.append(
            {
                "stage": stage,
                "ticket_no": ticket_no,
                "plate_number": plate_number,
            }
        )
        if self.snapshot_error is not None:
            raise self.snapshot_error
        if self.snapshot_paths is not None:
            return {role: path for role, path in self.snapshot_paths.items() if path}
        roles = [spec.role for spec in self.cameras_for_stage(stage)]
        if not self.snapshot_path:
            return {}
        return {
            role: self.snapshot_path for role in (roles or [CAMERA_ROLE_PLATE])
        }

    async def preview_frame(self, *, stage: str = "", role: str = "") -> bytes:
        """Return the scripted preview frame of ``role`` (``b""`` when off)."""
        self.previews.append({"stage": stage, "role": role})
        role_error = self.preview_role_errors.get(role)
        if role_error is not None:
            raise role_error
        if self.preview_error is not None:
            raise self.preview_error
        return self.preview_role_bytes.get(role, self.preview_bytes)

    async def open_gate(
        self,
        *,
        stage: str = "",
        ticket_no: str = "",
        plate_number: str = "",
    ) -> PluginOutcome:
        """Return the scripted barrier gate outcome."""
        self.gates.append(
            {
                "stage": stage,
                "ticket_no": ticket_no,
                "plate_number": plate_number,
            }
        )
        if self.gate_error is not None:
            raise self.gate_error
        return PluginOutcome(
            plugin=PLUGIN_GATE,
            action=ACTION_OPEN_GATE,
            success=self.gate_success,
            skipped=self.gate_skipped,
            detail="" if self.gate_success else "Barrier gate tidak dapat dihubungi.",
        )

    async def detect_plate(self, *, plate_number: str = "") -> str:
        """Return the scripted RFID/ANPR plate number."""
        self.detections += 1
        self.last_detected_for = plate_number
        if self.detect_error is not None:
            raise self.detect_error
        return self.detected_plate


class FakeFilePicker:
    """Stand-in for ``ft.FilePicker`` with scripted results (Task T3.2.1)."""

    def __init__(
        self,
        paths: Iterable[str | Path] = (),
        *,
        error: Exception | None = None,
    ) -> None:
        self.paths = [str(path) for path in paths]
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def pick_files(self, **kwargs: Any) -> list[Any]:
        """Return the scripted selection (or raise the scripted failure)."""
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return [SimpleNamespace(path=path) for path in self.paths]

