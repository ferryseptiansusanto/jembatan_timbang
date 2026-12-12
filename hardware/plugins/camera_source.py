"""Camera source resolution for the optional CCTV snapshot plugin.

``20-3-weighbridge-hardware.md`` only requires a snapshot of the inbound and the
outbound camera, but the devices differ per station: a plain HTTP JPEG endpoint,
a DVR/NVR channel exposed as an RTSP/RTMP stream, or the laptop webcam used
while the weighbridge itself is still being commissioned. This module turns one
``scale_configs`` string into a :class:`CameraSource` and delegates the capture
work to a :class:`CameraGrabber`:

* :class:`HttpSnapshotGrabber` - a single ``urllib`` GET (no third-party
  dependency) with Basic/Digest authentication, because a DVR keeps its
  credentials in the URL (``http://user:pass@host/ISAPI/...``).
* :class:`OpenCvFrameGrabber` - an ``opencv-python`` frame grabber for
  ``rtsp://`` / ``rtmp://`` streams and local ``webcam:<n>`` devices. ``cv2``
  is imported lazily so the base installation stays dependency free and the
  HTTP path keeps working when the optional ``cameras`` extra is absent.

Every grabber is synchronous: the caller runs it inside ``asyncio.to_thread``
and guards it with ``asyncio.wait_for`` (``03-flet-ui.md`` forbids blocking I/O
on the Flet thread).
"""

from __future__ import annotations

import importlib
import logging
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Final, Protocol

from core.exceptions import PluginError

logger = logging.getLogger(__name__)

__all__ = [
    "CAMERA_KIND_DEVICE",
    "CAMERA_KIND_HTTP",
    "CAMERA_KIND_RTMP",
    "CAMERA_KIND_RTSP",
    "DEFAULT_JPEG_QUALITY",
    "CameraGrabber",
    "CameraSource",
    "HttpSnapshotGrabber",
    "MultiSourceGrabber",
    "OpenCvFrameGrabber",
    "parse_camera_source",
]

# --- Source kinds ------------------------------------------------------------
CAMERA_KIND_HTTP: Final = "http"
CAMERA_KIND_RTSP: Final = "rtsp"
CAMERA_KIND_RTMP: Final = "rtmp"
CAMERA_KIND_DEVICE: Final = "device"

_SOURCES_BY_SCHEME: Final[dict[str, str]] = {
    "http": CAMERA_KIND_HTTP,
    "https": CAMERA_KIND_HTTP,
    "rtsp": CAMERA_KIND_RTSP,
    "rtsps": CAMERA_KIND_RTSP,
    "rtmp": CAMERA_KIND_RTMP,
}
_DEVICE_PREFIXES: Final[tuple[str, ...]] = ("webcam:", "device:")
MAX_DEVICE_INDEX: Final = 16
MAX_SOURCE_CHARS: Final = 255

# --- OpenCV capture tuning ---------------------------------------------------
DEFAULT_JPEG_QUALITY: Final = 85
# ``cv2`` numeric ids with their documented values, used as ``getattr``
# defaults so a fake module in the tests only exposes what it really needs.
_CAP_FALLBACKS: Final[dict[str, int]] = {
    "CAP_ANY": 0,
    "CAP_DSHOW": 700,
    "CAP_MSMF": 1400,
    "CAP_FFMPEG": 1900,
    "CAP_PROP_BUFFERSIZE": 38,
    "CAP_PROP_OPEN_TIMEOUT_MSEC": 53,
    "CAP_PROP_READ_TIMEOUT_MSEC": 54,
    "IMWRITE_JPEG_QUALITY": 1,
}
# Extra grabs before ``retrieve()`` drop the frame buffered while the previous
# weighing stage held the handle, so the stored photo is the current one.
_FRAME_FLUSH_GRABS: Final = 1
_TIMEOUT_GRACE_MS: Final = 500

# --- Indonesian messages -----------------------------------------------------
ERROR_SOURCE_EMPTY: Final = "Sumber kamera belum diatur."
ERROR_SOURCE_TOO_LONG: Final = (
    "Sumber kamera melebihi 255 karakter. Gunakan URL yang lebih pendek."
)
ERROR_SOURCE_UNSUPPORTED: Final = (
    "Sumber kamera '{source}' tidak didukung. Gunakan http(s)://, rtsp://, "
    "rtmp://, atau webcam:0."
)
ERROR_DEVICE_INDEX: Final = (
    "Nomor kamera '{value}' tidak valid. Gunakan angka 0-{maximum} "
    "(contoh: webcam:0)."
)
ERROR_SNAPSHOT_UNREACHABLE: Final = "Kamera CCTV tidak dapat dihubungi."
ERROR_AUTH_REJECTED: Final = (
    "Kamera CCTV menolak kredensial (HTTP {status}). Periksa user dan "
    "password pada sumber kamera."
)
ERROR_OPENCV_MISSING: Final = (
    "Sumber kamera '{source}' memerlukan paket opencv-python. Jalankan: "
    "uv sync --extra cameras."
)
ERROR_CAMERA_OPEN: Final = (
    "Kamera '{source}' tidak dapat dibuka (dipakai aplikasi lain atau tidak "
    "terpasang)."
)
ERROR_CAMERA_READ: Final = (
    "Kamera '{source}' tidak mengirim gambar. Periksa kabel atau jaringan "
    "kamera."
)
ERROR_CAMERA_ENCODE: Final = "Gambar kamera '{source}' gagal diubah ke JPEG."


def _host_with_port(parts: urllib.parse.SplitResult) -> str:
    """Return ``host[:port]`` with the IPv6 brackets restored."""
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{parts.port}" if parts.port is not None else host


def _mask_credentials(url: str) -> str:
    """Return ``url`` with the ``user:pass@`` part replaced by ``***``."""
    parts = urllib.parse.urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    netloc = f"***:***@{_host_with_port(parts)}"
    return urllib.parse.urlunsplit(
        (
            parts.scheme,
            netloc,
            parts.path,
            parts.query,
            parts.fragment,
        )
    )


def _split_credentials(url: str) -> tuple[str, str, str]:
    """Return ``(url_without_userinfo, user, password)``."""
    parts = urllib.parse.urlsplit(url)
    if parts.username is None and parts.password is None:
        return url, "", ""
    user = urllib.parse.unquote(parts.username or "")
    password = urllib.parse.unquote(parts.password or "")
    clean = urllib.parse.urlunsplit(
        (
            parts.scheme,
            _host_with_port(parts),
            parts.path,
            parts.query,
            parts.fragment,
        )
    )
    return clean, user, password


def _parse_device_index(value: str) -> int:
    """Return the webcam index encoded in ``value`` (``0``-``16``)."""
    text = (value or "").strip()
    try:
        index = int(text, 10)
    except ValueError:
        raise PluginError(
            ERROR_DEVICE_INDEX.format(value=text or "?", maximum=MAX_DEVICE_INDEX)
        ) from None
    if index < 0 or index > MAX_DEVICE_INDEX:
        raise PluginError(
            ERROR_DEVICE_INDEX.format(value=text, maximum=MAX_DEVICE_INDEX)
        )
    return index


@dataclass(frozen=True, slots=True)
class CameraSource:
    """One parsed camera string from ``scale_configs``."""

    raw: str
    kind: str
    index: int | None = None

    @property
    def is_device(self) -> bool:
        """``True`` for a local ``webcam:<n>`` device."""
        return self.kind == CAMERA_KIND_DEVICE

    @property
    def label(self) -> str:
        """Credential free description used in log lines and messages."""
        if self.is_device:
            return f"webcam:{self.index}"
        return _mask_credentials(self.raw)


def parse_camera_source(raw: str) -> CameraSource:
    """Return the :class:`CameraSource` described by ``raw``.

    Raises :class:`PluginError` when the string is empty, longer than 255
    characters, or uses a scheme the plugin cannot capture from. Pure function
    without any I/O so it is unit tested without a camera
    (``06-testing-pytest.md``).
    """
    text = (raw or "").strip()
    if not text:
        raise PluginError(ERROR_SOURCE_EMPTY)
    if len(text) > MAX_SOURCE_CHARS:
        raise PluginError(ERROR_SOURCE_TOO_LONG)
    lowered = text.lower()
    for prefix in _DEVICE_PREFIXES:
        if lowered.startswith(prefix):
            return CameraSource(
                raw=text,
                kind=CAMERA_KIND_DEVICE,
                index=_parse_device_index(text[len(prefix) :]),
            )
    parts = urllib.parse.urlsplit(text)
    kind = _SOURCES_BY_SCHEME.get(parts.scheme.lower())
    if kind is None or not parts.netloc:
        raise PluginError(ERROR_SOURCE_UNSUPPORTED.format(source=text))
    return CameraSource(raw=text, kind=kind)


class CameraGrabber(Protocol):
    """Synchronous capture backend used by the CCTV plugin."""

    def grab(
        self,
        source: CameraSource,
        *,
        timeout_s: float,
        max_bytes: int,
    ) -> bytes:
        """Return the raw snapshot bytes of ``source``."""

    def close(self) -> None:
        """Release every device or network resource held by the grabber."""


class HttpSnapshotGrabber:
    """Fetch a JPEG snapshot with one ``urllib`` GET (Basic/Digest aware)."""

    def __init__(self) -> None:
        self._password_manager: Any = None

    def grab(
        self,
        source: CameraSource,
        *,
        timeout_s: float,
        max_bytes: int,
    ) -> bytes:
        """Download the snapshot referenced by ``source``."""
        url, user, password = _split_credentials(source.raw)
        if user or password:
            opener = self._authenticated_opener(url, user, password)
            target: Any = urllib.request.Request(url)
        else:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({})
            )
            target = url
        try:
            with opener.open(target, timeout=timeout_s) as response:
                payload = response.read(max_bytes + 1)
        except urllib.error.HTTPError as exc:
            logger.warning(
                "Snapshot CCTV %s ditolak server: HTTP %s",
                source.label,
                exc.code,
            )
            if exc.code in (401, 403):
                raise PluginError(
                    ERROR_AUTH_REJECTED.format(status=exc.code)
                ) from exc
            raise PluginError(ERROR_SNAPSHOT_UNREACHABLE) from exc
        except (urllib.error.URLError, OSError) as exc:
            logger.warning(
                "Snapshot CCTV gagal diambil dari %s: %s", source.label, exc
            )
            raise PluginError(ERROR_SNAPSHOT_UNREACHABLE) from exc
        return payload

    def close(self) -> None:
        """Drop the cached password manager (no socket stays open)."""
        self._password_manager = None

    def _authenticated_opener(
        self,
        url: str,
        user: str,
        password: str,
    ) -> Any:
        """Return an opener that answers Basic *and* Digest challenges."""
        manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        parts = urllib.parse.urlsplit(url)
        origin = urllib.parse.urlunsplit(
            (parts.scheme, parts.netloc, "/", "", "")
        )
        manager.add_password(None, origin, user, password)
        self._password_manager = manager
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPBasicAuthHandler(manager),
            urllib.request.HTTPDigestAuthHandler(manager),
        )


class OpenCvFrameGrabber:
    """Grab one JPEG frame from an RTSP/RTMP stream or a local webcam."""

    def __init__(self, *, jpeg_quality: int = DEFAULT_JPEG_QUALITY) -> None:
        self._handles: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._jpeg_quality = int(jpeg_quality)

    def grab(
        self,
        source: CameraSource,
        *,
        timeout_s: float,
        max_bytes: int,
    ) -> bytes:
        """Open (or reuse) the camera, read a frame, and encode it as JPEG."""
        cv2 = _import_cv2(source)
        with self._lock:
            handle = self._open(cv2, source, timeout_s)
            frame = self._read_frame(handle, source)
            return self._encode(cv2, frame, source)

    def close(self) -> None:
        """Release every open camera handle (window close / new URL)."""
        with self._lock:
            for key in tuple(self._handles):
                self._release(key)

    # ------------------------------------------------------------------
    # Internals (all called with ``self._lock`` held)
    # ------------------------------------------------------------------
    def _open(self, cv2: Any, source: CameraSource, timeout_s: float) -> Any:
        """Return an opened ``cv2.VideoCapture`` for ``source``."""
        key = f"webcam:{source.index}" if source.is_device else source.raw
        existing = self._handles.get(key)
        if existing is not None and _is_opened(existing):
            return existing
        self._release(key)
        target: Any = source.index if source.is_device else source.raw
        if source.is_device:
            backends = _device_backends(cv2)
        else:
            backends = _stream_backends(cv2)
        for backend in backends:
            handle = cv2.VideoCapture()
            _apply_timeouts(cv2, handle, timeout_s)
            if not _try_open(handle, target, backend, source):
                # A backend that refused the device must not leak its handle.
                _release_quietly(handle)
                continue
            _apply_buffersize(cv2, handle)
            self._handles[key] = handle
            logger.info(
                "Kamera %s terhubung via backend %s", source.label, backend
            )
            return handle
        raise PluginError(ERROR_CAMERA_OPEN.format(source=source.label))

    def _read_frame(self, handle: Any, source: CameraSource) -> Any:
        """Return the freshest frame of ``handle``."""
        for _ in range(_FRAME_FLUSH_GRABS):
            handle.grab()
        if not handle.grab():
            raise PluginError(ERROR_CAMERA_READ.format(source=source.label))
        ok, frame = handle.retrieve()
        if not ok or frame is None:
            raise PluginError(ERROR_CAMERA_READ.format(source=source.label))
        return frame

    def _encode(self, cv2: Any, frame: Any, source: CameraSource) -> bytes:
        """Return ``frame`` encoded as a JPEG payload."""
        params = [_cv2_attr(cv2, "IMWRITE_JPEG_QUALITY"), self._jpeg_quality]
        try:
            ok, buffer = cv2.imencode(".jpg", frame, params)
        except Exception as exc:  # noqa: BLE001 - a codec error is a snapshot error
            logger.warning("Encode JPEG kamera %s gagal: %s", source.label, exc)
            raise PluginError(
                ERROR_CAMERA_ENCODE.format(source=source.label)
            ) from exc
        if not ok:
            raise PluginError(ERROR_CAMERA_ENCODE.format(source=source.label))
        return bytes(buffer)

    def _release(self, key: str) -> None:
        """Release and forget the handle cached under ``key``."""
        handle = self._handles.pop(key, None)
        if handle is not None:
            _release_quietly(handle)


class MultiSourceGrabber:
    """Dispatch a snapshot request to the HTTP or the OpenCV backend."""

    def __init__(
        self,
        *,
        http: CameraGrabber | None = None,
        camera: CameraGrabber | None = None,
    ) -> None:
        self._http = http
        self._camera = camera

    @property
    def http(self) -> CameraGrabber:
        """The lazily created HTTP backend."""
        if self._http is None:
            self._http = HttpSnapshotGrabber()
        return self._http

    @property
    def camera(self) -> CameraGrabber:
        """The lazily created OpenCV backend."""
        if self._camera is None:
            self._camera = OpenCvFrameGrabber()
        return self._camera

    def grab(
        self,
        source: CameraSource,
        *,
        timeout_s: float,
        max_bytes: int,
    ) -> bytes:
        """Capture ``source`` with the backend matching its kind."""
        if source.kind == CAMERA_KIND_HTTP:
            grabber = self.http
        else:
            grabber = self.camera
        return grabber.grab(source, timeout_s=timeout_s, max_bytes=max_bytes)

    def close(self) -> None:
        """Release both backends (idempotent)."""
        for grabber in (self._http, self._camera):
            if grabber is not None:
                grabber.close()


# -----------------------------------------------------------------------------
# OpenCV helpers (module level so they stay easy to read and to fake)
# -----------------------------------------------------------------------------
def _cv2_attr(cv2: Any, name: str) -> int:
    """Return ``cv2.<name>`` or its documented numeric fallback."""
    return int(getattr(cv2, name, _CAP_FALLBACKS[name]))


def _device_backends(cv2: Any) -> tuple[int, ...]:
    """Local camera backends tried in order (DirectShow first on Windows)."""
    return (
        _cv2_attr(cv2, "CAP_DSHOW"),
        _cv2_attr(cv2, "CAP_MSMF"),
        _cv2_attr(cv2, "CAP_ANY"),
    )


def _stream_backends(cv2: Any) -> tuple[int, ...]:
    """Network stream backends tried in order (FFmpeg handles RTSP)."""
    return (_cv2_attr(cv2, "CAP_FFMPEG"), _cv2_attr(cv2, "CAP_ANY"))


def _is_opened(handle: Any) -> bool:
    """``True`` while ``handle`` is still usable."""
    try:
        return bool(handle.isOpened())
    except Exception:  # noqa: BLE001 - a released handle is simply unusable
        return False


def _apply_timeouts(cv2: Any, handle: Any, timeout_s: float) -> None:
    """Ask FFmpeg to give up after ``timeout_s`` (before the first frame)."""
    millis = int(max(timeout_s, 0.1) * 1000) + _TIMEOUT_GRACE_MS
    for prop in ("CAP_PROP_OPEN_TIMEOUT_MSEC", "CAP_PROP_READ_TIMEOUT_MSEC"):
        try:
            handle.set(_cv2_attr(cv2, prop), millis)
        except Exception:  # noqa: BLE001 - unsupported property is harmless
            logger.debug("Properti %s tidak didukung backend ini", prop)


def _apply_buffersize(cv2: Any, handle: Any) -> None:
    """Keep at most one buffered frame so the photo is not stale."""
    try:
        handle.set(_cv2_attr(cv2, "CAP_PROP_BUFFERSIZE"), 1)
    except Exception:  # noqa: BLE001 - DirectShow ignores this property
        logger.debug("Backend ini tidak mendukung CAP_PROP_BUFFERSIZE")


def _release_quietly(handle: Any) -> None:
    """Release a camera handle, ignoring a driver that already died."""
    try:
        handle.release()
    except Exception:  # noqa: BLE001 - shutdown stays best effort
        logger.debug("Gagal melepas handle kamera")


def _try_open(
    handle: Any,
    target: Any,
    backend: int,
    source: CameraSource,
) -> bool:
    """Open ``handle`` and return whether the backend accepted it."""
    try:
        return bool(handle.open(target, backend))
    except Exception as exc:  # noqa: BLE001 - try the next backend instead
        logger.debug(
            "Backend %s gagal membuka %s: %s", backend, source.label, exc
        )
        return False


def _import_cv2(source: CameraSource) -> Any:
    """Import ``cv2`` lazily, with an Indonesian hint when it is missing."""
    try:
        return importlib.import_module("cv2")
    except ImportError as exc:
        logger.warning("opencv-python belum terpasang untuk %s", source.label)
        raise PluginError(
            ERROR_OPENCV_MISSING.format(source=source.label)
        ) from exc

