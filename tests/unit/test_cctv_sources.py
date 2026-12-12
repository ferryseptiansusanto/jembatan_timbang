"""Headless tests for the multi-source CCTV snapshot backends.

``20-3-weighbridge-hardware.md`` allows the snapshot of a weighing stage to come
from any camera on the station, so the plugin resolves one ``scale_configs``
string into:

* an HTTP(S) snapshot endpoint (optionally with ``user:pass@`` for a DVR),
* an ``rtsp://`` / ``rtmp://`` DVR or NVR channel,
* a local ``webcam:<n>`` device (laptop camera while commissioning).

None of these tests opens a real socket or a real camera: ``urllib`` is served by
:class:`_FakeOpener` and ``cv2`` by :class:`_FakeCv2` registered in
``sys.modules`` (``06-testing-pytest.md``).
"""

from __future__ import annotations

import asyncio
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Coroutine
from typing import Any

import pytest

from core.exceptions import PluginError
from hardware.plugins import camera_source, cctv_plugin
from hardware.plugins.base import (
    ACTION_CAPTURE_SNAPSHOT,
    PLUGIN_CCTV,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    HardwarePluginManager,
    PluginRequest,
)
from hardware.plugins.camera_source import (
    CAMERA_KIND_DEVICE,
    CAMERA_KIND_HTTP,
    CAMERA_KIND_RTMP,
    CAMERA_KIND_RTSP,
    HttpSnapshotGrabber,
    MultiSourceGrabber,
    OpenCvFrameGrabber,
    parse_camera_source,
)
from hardware.plugins.camera_spec import (
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_OUT,
    CameraSpec,
)
from hardware.plugins.cctv_plugin import CctvPlugin

JPEG_PAYLOAD = b"\xff\xd8\xff\xe0jpeg-payload"
HTML_PAYLOAD = b"<!DOCTYPE html><html><body>login</body></html>"


# -----------------------------------------------------------------------------
# Doubles: fake urllib opener and fake cv2 module
# -----------------------------------------------------------------------------
class _FakeResponse:
    """Minimal stand-in for the object returned by ``urllib``."""

    def __init__(self, payload: bytes = JPEG_PAYLOAD) -> None:
        self.payload = payload

    def read(self, *_args: Any) -> bytes:
        """Return the scripted body."""
        return self.payload

    def getcode(self) -> int:
        """Return ``200`` like a healthy camera would."""
        return 200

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


class _FakeCapture:
    """Stand-in for ``cv2.VideoCapture`` with recording hooks."""

    def __init__(self, *, opened: bool = True, grabs_ok: bool = True) -> None:
        self.opened = opened
        self.grabs_ok = grabs_ok
        self.opens: list[tuple[Any, int]] = []
        self.sets: list[tuple[int, float]] = []
        self.grabs = 0
        self.retrieves = 0
        self.releases = 0

    def open(self, target: Any, backend: int) -> bool:
        """Record the backend that tried to open this capture."""
        self.opens.append((target, backend))
        return self.opened

    def isOpened(self) -> bool:
        """Return the scripted device state."""
        return self.opened

    def set(self, prop: int, value: float) -> bool:
        """Record the capture property assignment."""
        self.sets.append((prop, value))
        return True

    def grab(self) -> bool:
        """Count the frame grabs and answer the scripted result."""
        self.grabs += 1
        return self.opened and self.grabs_ok

    def retrieve(self) -> tuple[bool, Any]:
        """Return the scripted decoded frame."""
        self.retrieves += 1
        return (True, "frame") if self.opened else (False, None)

    def release(self) -> None:
        """Mark the handle as released."""
        self.releases += 1
        self.opened = False


class _FakeCv2:
    """Fake ``cv2`` module exposing only what the grabber really reads."""

    CAP_ANY = 0
    CAP_DSHOW = 700
    CAP_MSMF = 1400
    CAP_FFMPEG = 1900
    CAP_PROP_BUFFERSIZE = 38
    CAP_PROP_OPEN_TIMEOUT_MSEC = 53
    CAP_PROP_READ_TIMEOUT_MSEC = 54
    IMWRITE_JPEG_QUALITY = 1

    def __init__(
        self,
        *,
        opened: bool = True,
        grabs_ok: bool = True,
        fail_opens: int = 0,
        encodes: bool = True,
    ) -> None:
        self.opened = opened
        self.grabs_ok = grabs_ok
        self.fail_opens = fail_opens
        self.encodes = encodes
        self.created: list[_FakeCapture] = []
        self.encoded: list[tuple[str, list[int]]] = []

    def VideoCapture(self) -> _FakeCapture:
        """Return the next scripted capture handle."""
        opened = self.opened and len(self.created) >= self.fail_opens
        capture = _FakeCapture(opened=opened, grabs_ok=self.grabs_ok)
        self.created.append(capture)
        return capture

    def imencode(
        self,
        extension: str,
        frame: Any,
        params: list[int],
    ) -> tuple[bool, bytearray]:
        """Return the scripted JPEG payload."""
        self.encoded.append((extension, list(params)))
        return self.encodes, bytearray(JPEG_PAYLOAD)


@pytest.fixture
def fake_cv2(monkeypatch: pytest.MonkeyPatch) -> _FakeCv2:
    """Install a healthy fake ``cv2`` module."""
    module = _FakeCv2()
    monkeypatch.setitem(sys.modules, "cv2", module)
    return module


@pytest.fixture
def broken_cv2(monkeypatch: pytest.MonkeyPatch) -> _FakeCv2:
    """Install a fake ``cv2`` module whose devices cannot be opened."""
    module = _FakeCv2(opened=False)
    monkeypatch.setitem(sys.modules, "cv2", module)
    return module


def asyncio_run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """Run ``coroutine`` to completion with a fresh event loop."""
    return asyncio.run(coroutine)


def _request(
    stage: str = STAGE_IN,
    action: str = ACTION_CAPTURE_SNAPSHOT,
    role: str = CAMERA_ROLE_PLATE,
) -> PluginRequest:
    """Return a snapshot request for ``stage`` and the camera of ``role``."""
    return PluginRequest(
        action=action,
        stage=stage,
        ticket_no="WB-20261211-0001",
        plate_number="B 1234 XY",
        role=role,
    )


def _http_error(code: int) -> urllib.error.HTTPError:
    """Return the ``urllib`` error a DVR raises for ``code``."""
    return urllib.error.HTTPError(
        "http://cam/snapshot.jpg", code, "rejected", {}, None
    )


# -----------------------------------------------------------------------------
# Source parsing (pure, no I/O)
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "kind"),
    [
        ("http://cam/snapshot.jpg", CAMERA_KIND_HTTP),
        ("https://cam/ISAPI/x/picture", CAMERA_KIND_HTTP),
        ("rtsp://1.2.3.4:554/Streaming/Channels/101", CAMERA_KIND_RTSP),
        ("rtsps://1.2.3.4:322/Streaming/Channels/101", CAMERA_KIND_RTSP),
        ("rtmp://1.2.3.4/live/ch1", CAMERA_KIND_RTMP),
        ("webcam:0", CAMERA_KIND_DEVICE),
        ("device:2", CAMERA_KIND_DEVICE),
    ],
)
def test_parse_camera_source_maps_every_supported_scheme(
    raw: str,
    kind: str,
) -> None:
    source = parse_camera_source(raw)

    assert source.kind == kind
    assert source.raw == raw


def test_parse_camera_source_reads_the_device_index() -> None:
    source = parse_camera_source("  webcam:3  ")

    assert (source.kind, source.index) == (CAMERA_KIND_DEVICE, 3)
    assert source.is_device is True
    assert source.label == "webcam:3"


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://cam/snapshot.jpg",
        "file:///C:/images/snapshot.jpg",
        "cam/snapshot.jpg",
        "http://",
    ],
)
def test_parse_camera_source_rejects_an_unsupported_scheme(raw: str) -> None:
    with pytest.raises(PluginError) as excinfo:
        parse_camera_source(raw)

    expected = camera_source.ERROR_SOURCE_UNSUPPORTED.format(source=raw)
    assert str(excinfo.value) == expected


def test_parse_camera_source_rejects_an_empty_or_oversized_source() -> None:
    with pytest.raises(PluginError) as empty:
        parse_camera_source("   ")
    assert str(empty.value) == camera_source.ERROR_SOURCE_EMPTY

    with pytest.raises(PluginError) as too_long:
        parse_camera_source("http://cam/" + "a" * 260)
    assert str(too_long.value) == camera_source.ERROR_SOURCE_TOO_LONG


@pytest.mark.parametrize(
    "raw",
    ["webcam:", "webcam:x", "webcam:-1", "webcam:17"],
)
def test_parse_camera_source_rejects_an_invalid_device_index(raw: str) -> None:
    with pytest.raises(PluginError) as excinfo:
        parse_camera_source(raw)

    assert str(excinfo.value).startswith("Nomor kamera")


def test_parse_camera_source_masks_credentials_in_the_label() -> None:
    source = parse_camera_source(
        "rtsp://admin:rahasia@1.2.3.4:554/Streaming/Channels/101"
    )

    assert source.label == "rtsp://***:***@1.2.3.4:554/Streaming/Channels/101"
    assert "rahasia" not in source.label
    assert source.raw.endswith("/Streaming/Channels/101")


# -----------------------------------------------------------------------------
# HTTP snapshot backend (Basic/Digest authentication)
# -----------------------------------------------------------------------------
def test_http_grabber_attaches_basic_and_digest_handlers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener()
    recorded: list[tuple[Any, ...]] = []

    def build(*handlers: Any) -> _FakeOpener:
        recorded.append(handlers)
        return fake

    monkeypatch.setattr(urllib.request, "build_opener", build)
    grabber = HttpSnapshotGrabber()

    payload = grabber.grab(
        parse_camera_source("http://admin:sandi@cam/ISAPI/x.jpg"),
        timeout_s=3.0,
        max_bytes=1024,
    )

    assert payload == JPEG_PAYLOAD
    handlers = recorded[0]
    assert isinstance(handlers[0], urllib.request.ProxyHandler)
    assert isinstance(handlers[1], urllib.request.HTTPBasicAuthHandler)
    assert isinstance(handlers[2], urllib.request.HTTPDigestAuthHandler)
    manager = grabber._password_manager
    assert manager.find_user_password(None, "http://cam/ISAPI/x.jpg") == (
        "admin",
        "sandi",
    )


def test_http_grabber_strips_the_credentials_from_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    grabber = HttpSnapshotGrabber()

    grabber.grab(
        parse_camera_source("http://admin:sandi@cam/ISAPI/x.jpg"),
        timeout_s=3.0,
        max_bytes=1024,
    )

    request = fake.requests[0]
    assert isinstance(request, urllib.request.Request)
    assert request.full_url == "http://cam/ISAPI/x.jpg"
    assert "admin" not in request.full_url
    assert fake.timeouts == [3.0]


def test_http_grabber_keeps_a_plain_url_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener()
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    grabber = HttpSnapshotGrabber()

    grabber.grab(
        parse_camera_source("http://cam/snapshot.jpg"),
        timeout_s=5.0,
        max_bytes=10,
    )

    assert fake.requests == ["http://cam/snapshot.jpg"]
    assert fake.timeouts == [5.0]


@pytest.mark.parametrize("status", [401, 403])
def test_http_grabber_reports_rejected_credentials(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
) -> None:
    fake = _FakeOpener(error=_http_error(status))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    grabber = HttpSnapshotGrabber()

    with pytest.raises(PluginError) as excinfo:
        grabber.grab(
            parse_camera_source("http://admin:sandi@cam/x.jpg"),
            timeout_s=3.0,
            max_bytes=1024,
        )

    expected = camera_source.ERROR_AUTH_REJECTED.format(status=status)
    assert str(excinfo.value) == expected


def test_http_grabber_turns_other_http_errors_into_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener(error=_http_error(404))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    grabber = HttpSnapshotGrabber()

    with pytest.raises(PluginError) as excinfo:
        grabber.grab(
            parse_camera_source("http://cam/x.jpg"),
            timeout_s=3.0,
            max_bytes=1024,
        )

    assert str(excinfo.value) == camera_source.ERROR_SNAPSHOT_UNREACHABLE


def test_http_grabber_turns_a_network_failure_into_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOpener(error=urllib.error.URLError("kabel LAN lepas"))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: fake)
    grabber = HttpSnapshotGrabber()

    with pytest.raises(PluginError) as excinfo:
        grabber.grab(
            parse_camera_source("http://cam/x.jpg"),
            timeout_s=3.0,
            max_bytes=1024,
        )

    assert str(excinfo.value) == camera_source.ERROR_SNAPSHOT_UNREACHABLE
    grabber.close()
    assert grabber._password_manager is None


# -----------------------------------------------------------------------------
# OpenCV backend (RTSP/RTMP stream and local webcam)
# -----------------------------------------------------------------------------
def test_webcam_source_returns_jpeg_bytes(fake_cv2: _FakeCv2) -> None:
    grabber = OpenCvFrameGrabber()

    payload = grabber.grab(
        parse_camera_source("webcam:0"),
        timeout_s=2.0,
        max_bytes=1024,
    )

    assert payload == JPEG_PAYLOAD
    capture = fake_cv2.created[0]
    assert capture.opens == [(0, _FakeCv2.CAP_DSHOW)]
    assert (38, 1) in capture.sets
    assert (53, 2500) in capture.sets
    assert capture.retrieves == 1
    assert fake_cv2.encoded == [(".jpg", [1, 85])]


def test_webcam_source_falls_back_to_the_next_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _FakeCv2(fail_opens=1)
    monkeypatch.setitem(sys.modules, "cv2", module)
    grabber = OpenCvFrameGrabber()

    grabber.grab(parse_camera_source("webcam:0"), timeout_s=1.0, max_bytes=1024)

    assert module.created[0].opens == [(0, _FakeCv2.CAP_DSHOW)]
    assert module.created[1].opens == [(0, _FakeCv2.CAP_MSMF)]
    assert module.created[0].releases == 1
    assert module.created[1].releases == 0


def test_webcam_source_reuses_the_open_handle(fake_cv2: _FakeCv2) -> None:
    grabber = OpenCvFrameGrabber()
    source = parse_camera_source("webcam:0")

    grabber.grab(source, timeout_s=1.0, max_bytes=1024)
    grabber.grab(source, timeout_s=1.0, max_bytes=1024)

    assert len(fake_cv2.created) == 1
    assert fake_cv2.created[0].retrieves == 2


def test_rtsp_source_prefers_ffmpeg_and_discards_stale_frames(
    fake_cv2: _FakeCv2,
) -> None:
    grabber = OpenCvFrameGrabber()

    payload = grabber.grab(
        parse_camera_source("rtsp://admin:sandi@1.2.3.4:554/live"),
        timeout_s=3.0,
        max_bytes=1024,
    )

    assert payload == JPEG_PAYLOAD
    capture = fake_cv2.created[0]
    assert capture.opens == [("rtsp://admin:sandi@1.2.3.4:554/live", 1900)]
    assert capture.grabs > capture.retrieves


@pytest.mark.parametrize(
    "module_kwargs",
    [
        {"opened": False},
        {"grabs_ok": False},
        {"encodes": False},
    ],
)
def test_opencv_backend_reports_a_camera_failure(
    monkeypatch: pytest.MonkeyPatch,
    module_kwargs: dict[str, Any],
) -> None:
    monkeypatch.setitem(sys.modules, "cv2", _FakeCv2(**module_kwargs))
    grabber = OpenCvFrameGrabber()

    with pytest.raises(PluginError):
        grabber.grab(
            parse_camera_source("webcam:0"),
            timeout_s=1.0,
            max_bytes=1024,
        )


def test_opencv_backend_reports_the_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "cv2", None)
    grabber = OpenCvFrameGrabber()

    with pytest.raises(PluginError) as excinfo:
        grabber.grab(
            parse_camera_source("webcam:0"),
            timeout_s=1.0,
            max_bytes=1024,
        )

    assert "uv sync --extra cameras" in str(excinfo.value)


def test_multi_source_grabber_routes_by_kind() -> None:
    class _Recorder:
        """Grabber double that records the requested source kinds."""

        def __init__(self) -> None:
            self.kinds: list[str] = []
            self.closed = 0

        def grab(
            self,
            source: Any,
            *,
            timeout_s: float,
            max_bytes: int,
        ) -> bytes:
            self.kinds.append(source.kind)
            return JPEG_PAYLOAD

        def close(self) -> None:
            self.closed += 1

    http, camera = _Recorder(), _Recorder()
    grabber = MultiSourceGrabber(http=http, camera=camera)

    grabber.grab(parse_camera_source("http://cam/x.jpg"), timeout_s=1.0,
                 max_bytes=10)
    grabber.grab(parse_camera_source("webcam:0"), timeout_s=1.0,
                 max_bytes=10)
    grabber.close()

    assert http.kinds == [CAMERA_KIND_HTTP]
    assert camera.kinds == [CAMERA_KIND_DEVICE]
    assert (http.closed, camera.closed) == (1, 1)


def test_multi_source_grabber_builds_the_default_backends() -> None:
    grabber = MultiSourceGrabber()

    assert isinstance(grabber.http, HttpSnapshotGrabber)
    assert isinstance(grabber.camera, OpenCvFrameGrabber)
    grabber.close()


# -----------------------------------------------------------------------------
# Plugin integration (execute -> storage -> relative path)
# -----------------------------------------------------------------------------
def _camera(
    role: str = CAMERA_ROLE_PLATE,
    source: str = "webcam:0",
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


def _plugin(tmp_path: Path, **overrides: Any) -> CctvPlugin:
    """Return an enabled CCTV plugin writing into ``tmp_path``."""
    options: dict[str, Any] = {
        "enabled": True,
        "cameras": (
            _camera(),
            _camera(CAMERA_ROLE_LOAD, "webcam:1", code="CAM-002"),
        ),
        "storage_root": str(tmp_path),
    }
    options.update(overrides)
    return CctvPlugin(**options)


def test_cctv_stores_a_webcam_snapshot(
    tmp_path: Path,
    fake_cv2: _FakeCv2,
) -> None:
    plugin = _plugin(tmp_path)

    outcome = asyncio_run(plugin.execute(_request()))

    assert outcome.success is True
    assert outcome.value.endswith("_B-1234-XY_PLATE_in.jpg")
    assert (tmp_path / outcome.value).read_bytes() == JPEG_PAYLOAD
    assert fake_cv2.created[0].opens == [(0, _FakeCv2.CAP_DSHOW)]


def test_cctv_uses_the_matching_role_camera_on_timbang_2(
    tmp_path: Path,
    fake_cv2: _FakeCv2,
) -> None:
    plugin = _plugin(
        tmp_path,
        cameras=[
            _camera(),
            _camera(
                CAMERA_ROLE_LOAD,
                "rtsp://1.2.3.4/ch2",
                code="CAM-002",
                trigger_stage=CAMERA_TRIGGER_OUT,
            ),
        ],
    )

    outcome = asyncio_run(
        plugin.execute(_request(STAGE_OUT, role=CAMERA_ROLE_LOAD))
    )

    assert outcome.value.endswith("_LOAD_out.jpg")
    assert fake_cv2.created[0].opens == [("rtsp://1.2.3.4/ch2", 1900)]


def test_cctv_rejects_a_login_page_instead_of_a_snapshot(tmp_path: Path) -> None:
    class _HtmlGrabber:
        """Grabber double that returns the DVR login page."""

        def grab(
            self,
            source: Any,
            *,
            timeout_s: float,
            max_bytes: int,
        ) -> bytes:
            return HTML_PAYLOAD

        def close(self) -> None:
            return None

    plugin = _plugin(
        tmp_path,
        cameras=[_camera(source="http://cam/x.jpg")],
        grabber=_HtmlGrabber(),
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request()))

    assert str(excinfo.value) == cctv_plugin.ERROR_SNAPSHOT_NOT_IMAGE
    assert list(tmp_path.rglob("*.jpg")) == []


def test_cctv_rejects_an_unsupported_source(tmp_path: Path) -> None:
    plugin = _plugin(tmp_path, cameras=[_camera(source="ftp://cam/x.jpg")])

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request()))

    expected = camera_source.ERROR_SOURCE_UNSUPPORTED.format(
        source="ftp://cam/x.jpg"
    )
    assert str(excinfo.value) == expected


def test_cctv_aborts_a_hanging_camera_without_blocking_the_ui(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cctv_plugin, "SNAPSHOT_TIMEOUT_GRACE_S", 0.01)

    class _SlowGrabber:
        """Grabber double that never answers in time."""

        def grab(
            self,
            source: Any,
            *,
            timeout_s: float,
            max_bytes: int,
        ) -> bytes:
            time.sleep(0.3)
            return JPEG_PAYLOAD

        def close(self) -> None:
            return None

    plugin = _plugin(
        tmp_path,
        cameras=[_camera(source="http://cam/x.jpg")],
        timeout_s=0.05,
        grabber=_SlowGrabber(),
    )

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.execute(_request()))

    expected = cctv_plugin.ERROR_SNAPSHOT_TIMEOUT.format(
        stage=STAGE_LABELS[STAGE_IN],
        timeout=0.05,
    )
    assert str(excinfo.value) == expected
    assert list(tmp_path.rglob("*.jpg")) == []


def test_cctv_releases_the_camera_on_reconfigure_and_stop(
    tmp_path: Path,
    fake_cv2: _FakeCv2,
) -> None:
    plugin = _plugin(tmp_path)
    asyncio_run(plugin.execute(_request()))
    first = fake_cv2.created[0]

    plugin.configure(cameras=[_camera(source="webcam:5")])
    assert first.releases == 1

    asyncio_run(plugin.execute(_request()))
    assert len(fake_cv2.created) == 2
    plugin.stop()
    assert fake_cv2.created[1].releases == 1


def test_cctv_keeps_the_ticket_when_the_camera_is_offline(
    tmp_path: Path,
    broken_cv2: _FakeCv2,
) -> None:
    plugin = _plugin(tmp_path)
    manager = HardwarePluginManager([plugin])

    outcome = asyncio_run(manager.run(PLUGIN_CCTV, _request()))

    expected = camera_source.ERROR_CAMERA_OPEN.format(source="webcam:0")
    assert outcome.success is False
    assert outcome.value == ""
    assert outcome.detail == expected
    assert plugin.last_error == expected
    assert list(tmp_path.rglob("*.jpg")) == []


def test_cctv_reads_the_camera_rows_from_scale_configs(
    tmp_path: Path,
    fake_cv2: _FakeCv2,
) -> None:
    plugin = CctvPlugin()
    HardwarePluginManager([plugin]).apply_config(
        {
            "cctv_enabled": True,
            "base_image_url": str(tmp_path),
        },
        cameras=[
            {
                "code": "CAM-001",
                "role": CAMERA_ROLE_PLATE,
                "source": " webcam:2 ",
                "trigger_stage": "BOTH",
                "is_enabled": True,
            }
        ],
    )

    outcome = asyncio_run(plugin.execute(_request()))

    assert outcome.success is True
    assert fake_cv2.created[0].opens == [(2, _FakeCv2.CAP_DSHOW)]


def test_cctv_fetch_bytes_rejects_an_empty_source(tmp_path: Path) -> None:
    plugin = _plugin(tmp_path)

    with pytest.raises(PluginError) as excinfo:
        asyncio_run(plugin.fetch_bytes(""))

    assert str(excinfo.value) == camera_source.ERROR_SOURCE_EMPTY
