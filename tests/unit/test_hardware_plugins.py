"""Headless tests for the optional hardware plugin layer (Task T4.1.1).

``20-3-weighbridge-hardware.md`` requires three guarantees that are verified
here without any GUI, COM port, camera, or relay board:

* a plugin only runs while ``is_enabled`` is ``True`` (Settings switch),
* a dead device is converted into an unsuccessful :class:`PluginOutcome` and
  never raises into the weighing coordinator,
* the CCTV snapshot is stored under ``base_image_url`` and only the **relative**
  path travels back to the database.

The HTTP calls are served by :class:`_FakeOpener`, so ``urllib`` never opens a
real socket (``06-testing-pytest.md``).
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from collections.abc import Coroutine
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core.exceptions import PluginError
from hardware.plugins import cctv_plugin, gate_plugin, rfid_anpr_plugin
from hardware.plugins.base import (
    ACTION_CAPTURE_SNAPSHOT,
    ACTION_OPEN_GATE,
    ACTION_READ_PLATE,
    ERROR_PLUGIN_DISABLED,
    ERROR_PLUGIN_DUPLICATE,
    ERROR_PLUGIN_NAME,
    ERROR_PLUGIN_NOT_FOUND,
    ERROR_PLUGIN_UNEXPECTED,
    PLUGIN_CCTV,
    PLUGIN_GATE,
    PLUGIN_KEYS,
    PLUGIN_LABELS,
    PLUGIN_RFID_ANPR,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    BaseHardwarePlugin,
    HardwarePluginManager,
    PluginOutcome,
    PluginRequest,
    build_default_manager,
)
from hardware.plugins.camera_spec import (
    CAMERA_ROLE_DO,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_OUT,
    CameraSpec,
    role_label,
)
from hardware.plugins.cctv_plugin import CctvPlugin
from hardware.plugins.gate_plugin import GatePlugin
from hardware.plugins.rfid_anpr_plugin import RfidAnprPlugin

JPEG_PAYLOAD = b"\xff\xd8\xff\xe0jpeg-payload"


# -----------------------------------------------------------------------------
# Doubles: fake urllib response/opener and a scripted plugin
# -----------------------------------------------------------------------------
class _FakeResponse:
    """Minimal stand-in for the object returned by ``urllib``."""

    def __init__(self, payload: bytes = JPEG_PAYLOAD, *, status: int = 200) -> None:
        self.payload = payload
        self.status = status

    def read(self, *_args: Any) -> bytes:
        """Return the scripted body."""
        return self.payload

    def getcode(self) -> int:
        """Return the scripted HTTP status."""
        return self.status

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_exc_info: object) -> bool:
        return False


class _FakeOpener:
    """Records every request and returns ``response`` (or raises ``error``)."""

    def __init__(
        self,
        response: Any = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.response = _FakeResponse() if response is None else response
        self.error = error
        self.requests: list[Any] = []
        self.timeouts: list[float | None] = []

    def open(self, request: Any, timeout: float | None = None) -> Any:
        """Record the call and answer like ``urllib`` does."""
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture
def opener(monkeypatch: pytest.MonkeyPatch) -> _FakeOpener:
    """Patch ``urllib.request.build_opener`` with a recording fake."""
    fake = _FakeOpener()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    return fake


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    """Return an isolated ``BASE_IMAGE_URL`` folder."""
    return tmp_path / "images"


class RecordingPlugin(BaseHardwarePlugin):
    """Plugin double that returns (or raises) a scripted result."""

    label = "Probe"

    def __init__(
        self,
        name: str = PLUGIN_CCTV,
        *,
        enabled: bool = False,
        outcome: PluginOutcome | None = None,
        error: Exception | None = None,
        start_error: Exception | None = None,
        stop_error: Exception | None = None,
    ) -> None:
        super().__init__(enabled=enabled)
        self.name = name
        self.outcome = outcome
        self.error = error
        self.start_error = start_error
        self.stop_error = stop_error
        self.requests: list[PluginRequest] = []
        self.start_calls = 0
        self.stop_calls = 0

    def start(self) -> None:
        """Record the start call (raising the scripted failure)."""
        self.start_calls += 1
        if self.start_error is not None:
            raise self.start_error
        super().start()

    def stop(self) -> None:
        """Record the stop call (raising the scripted failure)."""
        self.stop_calls += 1
        if self.stop_error is not None:
            raise self.stop_error
        super().stop()

    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Record ``request`` and answer with the scripted outcome."""
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return self.outcome or PluginOutcome(
            plugin=self.name,
            action=request.action,
            success=True,
            value="2026/12/WB-20261209-0001_in.jpg",
        )


def _outcome(success: bool = True, *, value: str = "") -> PluginOutcome:
    """Return a scripted outcome of the ``gate`` plugin."""
    return PluginOutcome(
        plugin=PLUGIN_GATE,
        action=ACTION_OPEN_GATE,
        success=success,
        value=value,
    )


def asyncio_run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """Run ``coroutine`` to completion without the pytest-asyncio plugin."""
    return asyncio.run(coroutine)


def _request(
    action: str = ACTION_OPEN_GATE,
    *,
    stage: str = STAGE_IN,
    role: str = CAMERA_ROLE_PLATE,
) -> PluginRequest:
    """Return a request aimed at ``stage`` for the camera of ``role``."""
    return PluginRequest(
        action=action,
        stage=stage,
        ticket_no="WB-20261209-0001",
        plate_number="B1234XY",
        role=role,
    )


# -----------------------------------------------------------------------------
# Registry, configuration, and lifecycle of the manager
# -----------------------------------------------------------------------------
def test_plugin_keys_and_labels_stay_in_sync() -> None:
    assert PLUGIN_KEYS == (PLUGIN_CCTV, PLUGIN_GATE, PLUGIN_RFID_ANPR)
    assert set(PLUGIN_LABELS) == set(PLUGIN_KEYS)
    assert STAGE_LABELS[STAGE_IN] == "Timbang 1 (Masuk)"


def test_manager_registers_unique_plugins() -> None:
    manager = HardwarePluginManager()
    plugin = manager.register(RecordingPlugin())

    assert manager.names() == (PLUGIN_CCTV,)
    assert manager.get(PLUGIN_CCTV) is plugin
    assert PLUGIN_CCTV in manager
    assert PLUGIN_GATE not in manager
    assert len(manager) == 1
    assert list(manager) == [plugin]
    assert manager.plugins == (plugin,)


def test_manager_rejects_a_nameless_or_duplicate_plugin() -> None:
    manager = HardwarePluginManager([RecordingPlugin()])

    with pytest.raises(ValueError, match=ERROR_PLUGIN_NAME):
        manager.register(RecordingPlugin(name=""))

    duplicate = ERROR_PLUGIN_DUPLICATE.format(name=PLUGIN_CCTV)
    with pytest.raises(ValueError, match=duplicate):
        manager.register(RecordingPlugin())


def test_manager_toggles_a_registered_plugin_only() -> None:
    manager = HardwarePluginManager()
    plugin = manager.register(RecordingPlugin())

    assert manager.get("missing") is None
    assert manager.set_enabled("missing", True) is False
    assert manager.enabled_plugins == ()

    assert manager.set_enabled(PLUGIN_CCTV, True) is True
    assert plugin.is_enabled is True
    assert manager.enabled_plugins == (plugin,)

    assert manager.set_enabled(PLUGIN_CCTV, False) is True
    assert plugin.is_enabled is False


def test_apply_config_reads_a_mapping_and_returns_the_active_names() -> None:
    manager = build_default_manager()
    rows = [
        {
            "code": "CAM-001",
            "role": CAMERA_ROLE_PLATE,
            "source": " http://cam/plate ",
            "trigger_stage": "BOTH",
            "is_enabled": True,
        },
        {
            "code": "CAM-002",
            "role": CAMERA_ROLE_LOAD,
            "source": "http://cam/load",
            "trigger_stage": CAMERA_TRIGGER_OUT,
            "is_enabled": True,
        },
    ]

    active = manager.apply_config(
        {
            "cctv_enabled": True,
            "base_image_url": "D:/timbang/images",
            "gate_enabled": True,
            "gate_endpoint_url": "http://relay/open",
            "rfid_anpr_enabled": False,
            "rfid_anpr_endpoint": "http://reader/plate",
        },
        cameras=rows,
    )

    assert active == (PLUGIN_CCTV, PLUGIN_GATE)
    cctv = manager.get(PLUGIN_CCTV)
    assert isinstance(cctv, CctvPlugin)
    assert tuple(spec.code for spec in cctv.cameras) == ("CAM-001", "CAM-002")
    assert tuple(spec.source for spec in cctv.cameras) == (
        "http://cam/plate",
        "http://cam/load",
    )
    assert cctv.storage_root == "D:/timbang/images"
    gate = manager.get(PLUGIN_GATE)
    assert isinstance(gate, GatePlugin)
    assert gate.endpoint_url == "http://relay/open"
    reader = manager.get(PLUGIN_RFID_ANPR)
    assert isinstance(reader, RfidAnprPlugin)
    assert reader.is_enabled is False
    assert reader.endpoint_url == "http://reader/plate"


def test_apply_config_defaults_every_device_to_disabled() -> None:
    manager = build_default_manager()

    assert manager.apply_config(None) == ()
    assert manager.enabled_plugins == ()

    row = SimpleNamespace(
        cctv_enabled=1,
        base_image_url="",
        gate_enabled=0,
        gate_endpoint_url=None,
        rfid_anpr_enabled=0,
        rfid_anpr_endpoint=None,
    )
    assert manager.apply_config(row) == (PLUGIN_CCTV,)
    cctv = manager.get(PLUGIN_CCTV)
    assert isinstance(cctv, CctvPlugin)
    assert (cctv.cameras, cctv.storage_root) == ((), "")


def test_start_isolates_a_broken_plugin_and_stops_the_disabled_ones() -> None:
    manager = HardwarePluginManager(
        [
            RecordingPlugin(PLUGIN_CCTV, enabled=True),
            RecordingPlugin(
                PLUGIN_GATE,
                enabled=True,
                start_error=RuntimeError("relay offline"),
            ),
            RecordingPlugin(PLUGIN_RFID_ANPR),
        ]
    )

    started = manager.start()

    assert started == (PLUGIN_CCTV,)
    broken = manager.get(PLUGIN_GATE)
    assert broken is not None
    assert broken.last_error == ERROR_PLUGIN_UNEXPECTED
    assert broken.is_started is False
    reader = manager.get(PLUGIN_RFID_ANPR)
    assert reader is not None
    assert reader.stop_calls == 1
    camera = manager.get(PLUGIN_CCTV)
    assert camera is not None
    assert camera.is_started is True
    assert camera.status_label == "Siap"

    broken.stop_error = RuntimeError("boom")
    manager.stop()
    assert camera.is_started is False


def test_plugin_status_labels_follow_the_settings_switch() -> None:
    plugin = RecordingPlugin()

    assert plugin.status_label == "Nonaktif"
    assert plugin.is_started is False

    plugin.configure(enabled=True)
    assert plugin.status_label == "Aktif"

    plugin.start()
    assert plugin.is_started is True
    assert plugin.status_label == "Siap"

    plugin.set_enabled(False)
    assert plugin.is_started is False
    assert plugin.status_label == "Nonaktif"
    assert repr(plugin).startswith("RecordingPlugin(")


# -----------------------------------------------------------------------------
# Execution guarantees (``run``)
# -----------------------------------------------------------------------------
def test_run_skips_an_unregistered_plugin() -> None:
    manager = HardwarePluginManager()

    outcome = asyncio_run(manager.run(PLUGIN_CCTV, _request()))

    assert outcome.success is False
    assert outcome.skipped is True
    assert outcome.detail == ERROR_PLUGIN_NOT_FOUND.format(name=PLUGIN_CCTV)


def test_run_skips_a_disabled_plugin() -> None:
    plugin = RecordingPlugin()
    manager = HardwarePluginManager([plugin])

    outcome = asyncio_run(manager.run(PLUGIN_CCTV, _request()))

    assert outcome.success is False
    assert outcome.skipped is True
    assert outcome.detail == ERROR_PLUGIN_DISABLED.format(name=PLUGIN_CCTV)
    assert plugin.requests == []


def test_run_turns_a_plugin_error_into_an_unsuccessful_outcome() -> None:
    message = "Kamera CCTV tidak dapat dihubungi."
    plugin = RecordingPlugin(enabled=True, error=PluginError(message))
    manager = HardwarePluginManager([plugin])

    outcome = asyncio_run(manager.run(PLUGIN_CCTV, _request()))

    assert outcome.success is False
    assert outcome.skipped is False
    assert outcome.detail == message
    assert plugin.last_error == message


def test_run_masks_a_value_error_and_an_unexpected_exception() -> None:
    manager = HardwarePluginManager(
        [
            RecordingPlugin(
                PLUGIN_CCTV,
                enabled=True,
                error=ValueError("Path relatif tidak valid."),
            ),
            RecordingPlugin(
                PLUGIN_GATE,
                enabled=True,
                error=RuntimeError("boom"),
            ),
        ]
    )

    rejected = asyncio_run(manager.run(PLUGIN_CCTV, _request()))
    unexpected = asyncio_run(manager.run(PLUGIN_GATE, _request()))

    assert rejected.detail == "Path relatif tidak valid."
    assert unexpected.detail == ERROR_PLUGIN_UNEXPECTED


def test_run_records_a_successful_execution_and_keeps_a_silent_failure() -> None:
    plugin = RecordingPlugin(enabled=True)
    plugin.record_error("Kegagalan sebelumnya.")
    manager = HardwarePluginManager([plugin])

    outcome = asyncio_run(manager.run(PLUGIN_CCTV, _request()))

    assert outcome.success is True
    assert outcome.has_value is True
    assert plugin.last_error == ""
    assert plugin.last_run_at is not None

    plugin.outcome = PluginOutcome(
        plugin=PLUGIN_CCTV,
        action=ACTION_CAPTURE_SNAPSHOT,
        success=False,
    )
    assert asyncio_run(manager.run(PLUGIN_CCTV, _request())).success is False


def test_typed_helpers_target_the_matching_plugin() -> None:
    camera = RecordingPlugin(PLUGIN_CCTV, enabled=True)
    gate = RecordingPlugin(PLUGIN_GATE, enabled=True)
    reader = RecordingPlugin(PLUGIN_RFID_ANPR, enabled=True)
    manager = HardwarePluginManager([camera, gate, reader])

    snapshot = asyncio_run(
        manager.capture_snapshot(
            stage=STAGE_OUT,
            ticket_no="WB-20261209-0001",
            plate_number="B1234XY",
        )
    )
    opened = asyncio_run(manager.open_gate(stage=STAGE_IN))
    plate = asyncio_run(manager.detect_plate(plate_number="B1234XY"))

    assert snapshot == "2026/12/WB-20261209-0001_in.jpg"
    assert opened.plugin == PLUGIN_GATE
    assert opened.success is True
    assert plate == "2026/12/WB-20261209-0001_in.jpg"
    assert camera.requests[0].action == ACTION_CAPTURE_SNAPSHOT
    assert camera.requests[0].stage == STAGE_OUT
    assert gate.requests[0].action == ACTION_OPEN_GATE
    assert gate.requests[0].stage == STAGE_IN
    assert reader.requests[0].action == ACTION_READ_PLATE
    assert reader.requests[0].plate_number == "B1234XY"

    reader.outcome = _outcome(success=False)
    assert asyncio_run(manager.detect_plate()) == ""
    gate.outcome = _outcome(success=False)
    failed = asyncio_run(manager.open_gate(stage=STAGE_OUT))
    assert failed.success is False
    camera.outcome = _outcome(success=False)
    assert asyncio_run(manager.capture_snapshot(stage=STAGE_IN)) == ""


def test_build_default_manager_registers_the_three_plugins() -> None:
    manager = build_default_manager()

    assert manager.names() == PLUGIN_KEYS
    assert isinstance(manager.get(PLUGIN_CCTV), CctvPlugin)
    assert isinstance(manager.get(PLUGIN_GATE), GatePlugin)
    assert isinstance(manager.get(PLUGIN_RFID_ANPR), RfidAnprPlugin)
    assert manager.enabled_plugins == ()


# -----------------------------------------------------------------------------
# CCTV snapshot plugin
# -----------------------------------------------------------------------------
def _camera(
    role: str = CAMERA_ROLE_PLATE,
    source: str = "http://cam/plate/snapshot.jpg",
    *,
    code: str = "CAM-001",
    trigger_stage: str = "BOTH",
    enabled: bool = True,
) -> CameraSpec:
    """Return one ``cameras`` row projection used by the plugin tests."""
    return CameraSpec(
        code=code,
        role=role,
        name=role,
        source=source,
        trigger_stage=trigger_stage,
        is_enabled=enabled,
    )


def _cctv(storage: Path, **overrides: Any) -> CctvPlugin:
    """Return an enabled CCTV plugin with two role based cameras."""
    options: dict[str, Any] = {
        "enabled": True,
        "cameras": (
            _camera(),
            _camera(
                CAMERA_ROLE_LOAD,
                "http://cam/load/snapshot.jpg",
                code="CAM-002",
            ),
        ),
        "storage_root": str(storage),
    }
    options.update(overrides)
    return CctvPlugin(**options)


def test_cctv_stores_the_snapshot_and_returns_a_relative_path(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(storage)

    outcome = asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert outcome.success is True
    assert outcome.plugin == PLUGIN_CCTV
    assert outcome.value.startswith(f"{datetime.now():%Y/%m}/")
    assert outcome.value.endswith("_B1234XY_PLATE_in.jpg")
    assert (storage / outcome.value).read_bytes() == JPEG_PAYLOAD
    assert opener.requests[0] == "http://cam/plate/snapshot.jpg"
    assert opener.timeouts == [cctv_plugin.HTTP_TIMEOUT_S]


def test_cctv_uses_the_matching_role_camera_on_timbang_2(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(storage)

    outcome = asyncio_run(
        plugin.execute(
            _request(
                ACTION_CAPTURE_SNAPSHOT,
                stage=STAGE_OUT,
                role=CAMERA_ROLE_LOAD,
            )
        )
    )

    assert outcome.value.endswith("_LOAD_out.jpg")
    assert opener.requests[0] == "http://cam/load/snapshot.jpg"


def test_cctv_rejects_an_unknown_action() -> None:
    plugin = CctvPlugin(enabled=True, cameras=[_camera()])
    message = cctv_plugin.ERROR_ACTION_UNKNOWN.format(action="PLAY_SOUND")

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request("PLAY_SOUND")))

    assert str(excinfo.value) == message


def test_cctv_rejects_an_unknown_role_and_stage(storage: Path) -> None:
    plugin = _cctv(storage)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT, role="MIDDLE")))

    assert str(excinfo.value) == cctv_plugin.ERROR_ROLE_UNKNOWN.format(
        role="MIDDLE"
    )

    with pytest.raises(PluginError) as stage_error:
        plugin.cameras_for_stage("MIDDLE")

    assert str(stage_error.value) == cctv_plugin.ERROR_STAGE_UNKNOWN.format(
        stage="MIDDLE"
    )


def test_cctv_requires_a_configured_camera(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(
        storage,
        cameras=[
            _camera(CAMERA_ROLE_LOAD, "http://cam/load", code="CAM-002"),
        ],
    )
    message = cctv_plugin.ERROR_CAMERA_MISSING.format(
        role=role_label(CAMERA_ROLE_PLATE)
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == message
    assert opener.requests == []


def test_cctv_requires_an_enabled_camera_with_a_source(storage: Path) -> None:
    plugin = _cctv(storage, cameras=[_camera(enabled=False)])
    disabled = cctv_plugin.ERROR_CAMERA_DISABLED.format(
        role=role_label(CAMERA_ROLE_PLATE)
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == disabled

    plugin = _cctv(storage, cameras=[_camera(source="")])
    empty = cctv_plugin.ERROR_SOURCE_EMPTY.format(
        role=role_label(CAMERA_ROLE_PLATE)
    )

    with pytest.raises(PluginError) as empty_error:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(empty_error.value) == empty


@pytest.mark.parametrize(
    ("root", "message"),
    [
        ("", cctv_plugin.ERROR_STORAGE_EMPTY),
        ("https://nas.local/images", cctv_plugin.ERROR_STORAGE_REMOTE),
    ],
)
def test_cctv_requires_a_local_image_folder(
    root: str,
    message: str,
    storage: Path,
) -> None:
    plugin = _cctv(storage, storage_root=root)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == message


def test_cctv_reports_an_unreachable_camera(
    monkeypatch: pytest.MonkeyPatch,
    storage: Path,
) -> None:
    failure = urllib.error.URLError("connection refused")
    fake = _FakeOpener(error=failure)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    plugin = _cctv(storage)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == cctv_plugin.ERROR_SNAPSHOT_UNREACHABLE
    assert list(storage.rglob("*.jpg")) == []


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"", cctv_plugin.ERROR_SNAPSHOT_EMPTY),
        (b"x" * 5, cctv_plugin.ERROR_SNAPSHOT_TOO_LARGE),
    ],
)
def test_cctv_rejects_an_empty_or_oversized_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    storage: Path,
    payload: bytes,
    message: str,
) -> None:
    fake = _FakeOpener(_FakeResponse(payload))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    monkeypatch.setattr(cctv_plugin, "MAX_SNAPSHOT_BYTES", 4)
    plugin = _cctv(storage)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == message


def test_cctv_reports_a_failed_file_write(
    opener: _FakeOpener,
    monkeypatch: pytest.MonkeyPatch,
    storage: Path,
) -> None:
    def explode(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disk penuh")

    monkeypatch.setattr(Path, "mkdir", explode)
    plugin = _cctv(storage)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == cctv_plugin.ERROR_SNAPSHOT_WRITE
    assert opener.requests != []


def test_cctv_builds_a_safe_relative_filename() -> None:
    plugin = CctvPlugin()
    moment = datetime(2026, 12, 9, 9, 15)

    relative = plugin.build_relative_path(
        role=CAMERA_ROLE_LOAD,
        stage=STAGE_IN,
        ticket_no="WB-20261209-0001",
        plate_number="B 1234/XY",
        moment=moment,
    )

    assert relative == "2026/12/WB-20261209-0001_B-1234-XY_LOAD_in.jpg"
    fallback = plugin.build_relative_path(stage=STAGE_OUT, moment=moment)
    assert fallback == "2026/12/TICKET_PLAT_PLATE_out.jpg"
    assert repr(plugin).startswith("CctvPlugin(")


def test_cctv_configure_stores_the_camera_rows_and_folder() -> None:
    plugin = CctvPlugin()
    rows = [
        {
            "code": "CAM-001",
            "role": "plate",
            "name": "Kamera Plat",
            "source": " http://cam/plate ",
            "trigger_stage": "BOTH",
            "is_enabled": True,
        },
        {
            "code": "BAD-ROW",
            "role": "UNKNOWN",
            "source": "http://cam/x",
        },
        {
            "code": "CAM-002",
            "role": CAMERA_ROLE_DO,
            "source": "rtsp://1.2.3.4/ch2",
            "trigger_stage": CAMERA_TRIGGER_OUT,
            "is_enabled": True,
        },
    ]

    plugin.configure(enabled=True, cameras=rows, storage_root=" D:/images ")
    assert plugin.is_enabled is True
    assert tuple(spec.code for spec in plugin.cameras) == ("CAM-001", "CAM-002")
    assert plugin.cameras[0].source == "http://cam/plate"
    assert plugin.cameras[1].trigger_stage == CAMERA_TRIGGER_OUT
    assert plugin.storage_root == "D:/images"

    plugin.configure(cameras=None, storage_root=None)
    assert plugin.storage_root == "D:/images"
    assert len(plugin.cameras) == 2
    assert plugin.url_for(CAMERA_ROLE_PLATE) == "http://cam/plate"


# -----------------------------------------------------------------------------
# Barrier gate plugin
# -----------------------------------------------------------------------------
def test_gate_posts_the_open_command(opener: _FakeOpener) -> None:
    plugin = GatePlugin(enabled=True, endpoint_url="http://relay/open")

    outcome = asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert outcome.success is True
    assert outcome.value == "200"
    assert outcome.detail == "Palang dibuka pada Timbang 1 (Masuk)."
    request = opener.requests[0]
    assert request.full_url == "http://relay/open"
    assert request.get_method() == gate_plugin.HTTP_METHOD
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data.decode("utf-8")) == {
        "command": gate_plugin.GATE_COMMAND,
        "stage": STAGE_IN,
        "ticket_no": "WB-20261209-0001",
        "plate_number": "B1234XY",
    }
    assert opener.timeouts == [plugin.timeout_s]


def test_gate_rejects_a_command_it_does_not_know() -> None:
    plugin = GatePlugin(enabled=True, endpoint_url="http://relay/open")
    message = gate_plugin.ERROR_GATE_ACTION.format(
        action=ACTION_CAPTURE_SNAPSHOT
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_CAPTURE_SNAPSHOT)))

    assert str(excinfo.value) == message


def test_gate_requires_an_endpoint() -> None:
    plugin = GatePlugin(enabled=True)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert str(excinfo.value) == gate_plugin.ERROR_GATE_ENDPOINT


def test_gate_reports_an_http_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rejection = urllib.error.HTTPError(
        "http://relay/open", 503, "busy", None, None
    )
    fake = _FakeOpener(error=rejection)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    plugin = GatePlugin(enabled=True, endpoint_url="http://relay/open")

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert str(excinfo.value) == gate_plugin.ERROR_GATE_REJECTED.format(
        status=503
    )


def test_gate_reports_an_unexpected_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener(_FakeResponse(status=500))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    plugin = GatePlugin(enabled=True, endpoint_url="http://relay/open")

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert str(excinfo.value) == gate_plugin.ERROR_GATE_REJECTED.format(
        status=500
    )


def test_gate_reports_an_unreachable_relay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener(error=urllib.error.URLError("relay mati"))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    plugin = GatePlugin(enabled=True, endpoint_url="http://relay/open")

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert str(excinfo.value) == gate_plugin.ERROR_GATE_UNREACHABLE


def test_gate_configure_stores_the_settings_columns() -> None:
    plugin = GatePlugin()

    plugin.configure(enabled=True, endpoint_url=" http://relay/open ")
    assert plugin.is_enabled is True
    assert plugin.endpoint_url == "http://relay/open"

    plugin.configure(endpoint_url=None)
    assert plugin.endpoint_url == "http://relay/open"
    assert repr(plugin).startswith("GatePlugin(")


# -----------------------------------------------------------------------------
# RFID / ANPR plugin
# -----------------------------------------------------------------------------
def _rfid(endpoint: str = "http://reader/plate") -> RfidAnprPlugin:
    """Return an enabled RFID/ANPR plugin pointing at ``endpoint``."""
    return RfidAnprPlugin(enabled=True, endpoint_url=endpoint)


def test_rfid_returns_the_normalised_plate_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener(_FakeResponse(b'{"plate_number": "b 1234 xy"}'))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    plugin = _rfid()

    outcome = asyncio_run(
        plugin.execute(PluginRequest(action=ACTION_READ_PLATE))
    )

    assert outcome.success is True
    assert outcome.value == "B1234XY"
    assert outcome.detail == "Plat nomor terdeteksi otomatis."
    assert fake.requests[0].full_url == "http://reader/plate"
    assert fake.requests[0].get_method() == rfid_anpr_plugin.HTTP_METHOD
    assert fake.timeouts == [plugin.timeout_s]


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ('{"plate": "d 9999 zz"}', "D9999ZZ"),
        ('{"tag": "b-1234-xy"}', "B1234XY"),
        ('{"data": {"value": "f 5555 aa"}}', "F5555AA"),
        ('"B 7777 XY"', "B7777XY"),
    ],
)
def test_rfid_parse_plate_supports_the_known_keys(
    payload: str,
    expected: str,
) -> None:
    assert RfidAnprPlugin.parse_plate(payload) == expected


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ("bukan json", rfid_anpr_plugin.ERROR_RFID_PAYLOAD),
        ("{}", rfid_anpr_plugin.ERROR_RFID_EMPTY),
        ('{"plate_number": "ab"}', rfid_anpr_plugin.ERROR_RFID_INVALID),
        (
            '{"plate_number": "B1234567890123"}',
            rfid_anpr_plugin.ERROR_RFID_INVALID,
        ),
    ],
)
def test_rfid_parse_plate_rejects_an_invalid_payload(
    payload: str,
    message: str,
) -> None:
    with pytest.raises(PluginError) as excinfo:
        RfidAnprPlugin.parse_plate(payload)

    assert str(excinfo.value) == message


def test_rfid_rejects_a_foreign_action() -> None:
    plugin = _rfid()
    message = rfid_anpr_plugin.ERROR_RFID_ACTION.format(
        action=ACTION_OPEN_GATE
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request(ACTION_OPEN_GATE)))

    assert str(excinfo.value) == message


def test_rfid_requires_an_endpoint() -> None:
    plugin = RfidAnprPlugin(enabled=True)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(PluginRequest(action=ACTION_READ_PLATE)))

    assert str(excinfo.value) == rfid_anpr_plugin.ERROR_RFID_ENDPOINT


def test_rfid_reports_rejection_and_network_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rejected = _FakeOpener(
        error=urllib.error.HTTPError("http://reader/plate", 404, "x", None, None)
    )
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: rejected)
    plugin = _rfid()

    with pytest.raises(PluginError) as rejected_info:
        asyncio_run(plugin.execute(PluginRequest(action=ACTION_READ_PLATE)))

    assert str(rejected_info.value) == rfid_anpr_plugin.ERROR_RFID_REJECTED

    offline = _FakeOpener(error=OSError("kabel LAN lepas"))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: offline)

    with pytest.raises(PluginError) as offline_info:
        asyncio_run(plugin.execute(PluginRequest(action=ACTION_READ_PLATE)))

    assert str(offline_info.value) == rfid_anpr_plugin.ERROR_RFID_UNREACHABLE


def test_rfid_configure_stores_the_settings_columns() -> None:
    plugin = RfidAnprPlugin()

    plugin.configure(enabled=True, endpoint_url=" http://reader/plate ")
    assert plugin.is_enabled is True
    assert plugin.endpoint_url == "http://reader/plate"

    plugin.configure(endpoint_url=None)
    assert plugin.endpoint_url == "http://reader/plate"
    assert repr(plugin).startswith("RfidAnprPlugin(")


# -----------------------------------------------------------------------------
# On screen preview frame (Task 5.4.2)
# -----------------------------------------------------------------------------
def test_cctv_snapshot_bytes_returns_the_payload_without_writing_a_file(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(storage)

    payload = asyncio_run(plugin.snapshot_bytes(STAGE_IN))

    assert payload == JPEG_PAYLOAD
    assert opener.requests == ["http://cam/plate/snapshot.jpg"]
    assert list(storage.rglob("*.jpg")) == []


def test_cctv_snapshot_bytes_uses_the_requested_role(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(storage)

    payload = asyncio_run(plugin.snapshot_bytes(STAGE_OUT, CAMERA_ROLE_LOAD))

    assert payload == JPEG_PAYLOAD
    assert opener.requests == ["http://cam/load/snapshot.jpg"]


def test_cctv_snapshot_bytes_requires_a_configured_source(storage: Path) -> None:
    plugin = _cctv(storage, cameras=[_camera(source="")])
    message = cctv_plugin.ERROR_SOURCE_EMPTY.format(
        role=role_label(CAMERA_ROLE_PLATE)
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.snapshot_bytes(STAGE_IN))

    assert str(excinfo.value) == message


def test_cctv_snapshot_bytes_rejects_an_unknown_role(storage: Path) -> None:
    plugin = _cctv(storage)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.snapshot_bytes(STAGE_IN, "MIDDLE"))

    assert str(excinfo.value) == cctv_plugin.ERROR_ROLE_UNKNOWN.format(
        role="MIDDLE"
    )


def test_manager_preview_frame_returns_the_camera_payload(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    plugin = _cctv(storage)
    manager = HardwarePluginManager()
    manager.register(plugin)

    payload = asyncio_run(manager.preview_frame(stage=STAGE_IN))

    assert payload == JPEG_PAYLOAD
    assert plugin.last_error == ""


def test_manager_preview_frame_returns_empty_without_an_enabled_camera() -> None:
    manager = HardwarePluginManager()

    assert asyncio_run(manager.preview_frame(stage=STAGE_IN)) == b""

    disabled = CctvPlugin(enabled=False, cameras=[_camera()])
    manager.register(disabled)

    assert asyncio_run(manager.preview_frame(stage=STAGE_IN)) == b""


def test_manager_preview_frame_swallows_a_dead_camera(
    opener: _FakeOpener,
    storage: Path,
) -> None:
    opener.error = urllib.error.URLError("kabel LAN lepas")
    plugin = _cctv(storage)
    manager = HardwarePluginManager()
    manager.register(plugin)

    payload = asyncio_run(manager.preview_frame(stage=STAGE_IN))

    assert payload == b""
    assert plugin.last_error == cctv_plugin.ERROR_SNAPSHOT_UNREACHABLE


def test_manager_preview_frame_without_snapshot_support_returns_empty() -> None:
    manager = HardwarePluginManager()
    manager.register(RecordingPlugin(enabled=True))

    assert asyncio_run(manager.preview_frame(stage=STAGE_IN)) == b""


def test_manager_preview_frame_masks_an_unexpected_camera_failure(
    opener: _FakeOpener,
    monkeypatch: pytest.MonkeyPatch,
    storage: Path,
) -> None:
    plugin = _cctv(storage)
    manager = HardwarePluginManager()
    manager.register(plugin)

    async def explode(_stage: str, _role: str = CAMERA_ROLE_PLATE) -> bytes:
        raise RuntimeError("driver kamera rusak")

    monkeypatch.setattr(plugin, "snapshot_bytes", explode)

    assert asyncio_run(manager.preview_frame(stage=STAGE_IN)) == b""
    assert plugin.last_error == ERROR_PLUGIN_UNEXPECTED


# -----------------------------------------------------------------------------
# Role based camera fan out (Task 5.5.2)
# -----------------------------------------------------------------------------
class _PartialGrabber:
    """Grabber double whose ``LOAD`` camera is dead."""

    def __init__(self, failing: str = "load") -> None:
        self.failing = failing

    def grab(
        self,
        source: Any,
        *,
        timeout_s: float,
        max_bytes: int,
    ) -> bytes:
        """Answer every camera except the scripted dead one."""
        if self.failing in source.raw:
            raise PluginError(cctv_plugin.ERROR_SNAPSHOT_UNREACHABLE)
        return JPEG_PAYLOAD

    def close(self) -> None:
        """Nothing to release."""
        return None


def test_manager_capture_snapshots_keeps_the_surviving_cameras(
    storage: Path,
) -> None:
    plugin = _cctv(storage, grabber=_PartialGrabber())
    manager = HardwarePluginManager([plugin])

    paths = asyncio_run(
        manager.capture_snapshots(
            stage=STAGE_IN,
            ticket_no="WB-20261209-0001",
            plate_number="B1234XY",
        )
    )

    assert tuple(paths) == (CAMERA_ROLE_PLATE,)
    assert paths[CAMERA_ROLE_PLATE].endswith("_B1234XY_PLATE_in.jpg")
    assert (storage / paths[CAMERA_ROLE_PLATE]).read_bytes() == JPEG_PAYLOAD
    assert plugin.last_error == cctv_plugin.ERROR_SNAPSHOT_UNREACHABLE


def test_manager_capture_snapshots_returns_empty_without_a_cctv_plugin() -> None:
    manager = HardwarePluginManager([GatePlugin(enabled=True)])

    paths = asyncio_run(
        manager.capture_snapshots(stage=STAGE_IN, ticket_no="WB-1")
    )

    assert paths == {}
    assert manager.configured_cameras() == ()
    assert manager.cameras_for_stage(STAGE_IN) == ()


def test_manager_lists_only_the_enabled_cameras_of_the_stage(
    storage: Path,
) -> None:
    plugin = _cctv(
        storage,
        cameras=[
            _camera(),
            _camera(
                CAMERA_ROLE_LOAD,
                "http://cam/load",
                code="CAM-002",
                trigger_stage=CAMERA_TRIGGER_OUT,
            ),
            _camera(CAMERA_ROLE_DO, "", code="CAM-003"),
        ],
    )
    manager = HardwarePluginManager([plugin])

    assert tuple(spec.code for spec in manager.configured_cameras()) == (
        "CAM-001",
        "CAM-002",
        "CAM-003",
    )
    assert tuple(spec.role for spec in manager.cameras_for_stage(STAGE_IN)) == (
        CAMERA_ROLE_PLATE,
    )
    assert tuple(spec.role for spec in manager.cameras_for_stage(STAGE_OUT)) == (
        CAMERA_ROLE_PLATE,
        CAMERA_ROLE_LOAD,
    )

    plugin.set_enabled(False)
    assert manager.cameras_for_stage(STAGE_IN) == ()

