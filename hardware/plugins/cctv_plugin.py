"""Optional CCTV plugin: one JPEG snapshot per role based camera.

``20-1-app-blueprint.md`` replaces the two fixed cameras by three role based
cameras (``PLATE``, ``LOAD``, ``DO``) stored in the ``cameras`` table. The
plugin receives one immutable :class:`~hardware.plugins.camera_spec.CameraSpec`
per row, fires the camera whose ``trigger_stage`` matches the current weighing
stage (``IN``/``OUT``) and returns the **relative** path written under
``base_image_url``; the caller (``WeighingCoordinator``) records that path in
``weighing_ticket_photos``.

The camera itself may be any of the sources accepted by
:func:`hardware.plugins.camera_source.parse_camera_source`: an HTTP snapshot
endpoint (optionally with ``user:pass@`` for a DVR), an ``rtsp://``/``rtmp://``
DVR channel, or a local ``webcam:<n>`` device. Capturing and writing both run
through ``asyncio.to_thread`` guarded by ``asyncio.wait_for``, so a hanging
camera never blocks the Flet event loop. A dead camera raises
:class:`~core.exceptions.PluginError`, which
:class:`~hardware.plugins.base.HardwarePluginManager` converts into an
unsuccessful outcome so the ticket is still saved.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Final

from core.exceptions import PluginError
from hardware.plugins.base import (
    ACTION_CAPTURE_SNAPSHOT,
    PLUGIN_CCTV,
    STAGE_IN,
    STAGE_LABELS,
    STAGE_OUT,
    BaseHardwarePlugin,
    PluginOutcome,
    PluginRequest,
)
from hardware.plugins.camera_source import (
    CameraGrabber,
    CameraSource,
    MultiSourceGrabber,
    parse_camera_source,
)
from hardware.plugins.camera_spec import (
    CAMERA_ROLE_PLATE,
    CAMERA_ROLES,
    CameraSpec,
    camera_specs,
    role_label,
)

logger = logging.getLogger(__name__)

__all__ = ["CctvPlugin"]

HTTP_TIMEOUT_S: Final = 5.0
# A camera backend that ignores its own socket timeout is killed after this
# grace period so the weighing screen never freezes on a dead device.
SNAPSHOT_TIMEOUT_GRACE_S: Final = 2.0
MAX_SNAPSHOT_BYTES: Final = 8 * 1024 * 1024
_UNSAFE_FILE_CHARS: Final = re.compile(r"[^A-Za-z0-9_-]+")
# A DVR that answers with a login page instead of a JPEG starts with one of these.
_TEXT_PAYLOAD_PREFIXES: Final[tuple[bytes, ...]] = (b"<", b"{", b"[")

ERROR_ACTION_UNKNOWN: Final = "Aksi '{action}' tidak dikenali oleh plugin CCTV."
ERROR_STAGE_UNKNOWN: Final = "Tahap penimbangan '{stage}' tidak dikenali CCTV."
ERROR_ROLE_UNKNOWN: Final = "Peran kamera '{role}' tidak dikenali CCTV."
ERROR_CAMERA_MISSING: Final = (
    "Kamera {role} belum diatur pada menu Settings > Kamera."
)
ERROR_CAMERA_DISABLED: Final = "Kamera {role} sedang dinonaktifkan."
ERROR_SOURCE_EMPTY: Final = "Sumber gambar kamera {role} belum diisi."
ERROR_STORAGE_EMPTY: Final = (
    "Folder penyimpanan foto (BASE_IMAGE_URL) belum diatur."
)
ERROR_STORAGE_REMOTE: Final = (
    "Folder penyimpanan foto harus berupa path lokal atau UNC, bukan URL."
)
ERROR_SNAPSHOT_EMPTY: Final = "Kamera CCTV mengirim gambar kosong."
ERROR_SNAPSHOT_TOO_LARGE: Final = "Ukuran snapshot CCTV melebihi 8 MB."
ERROR_SNAPSHOT_UNREACHABLE: Final = "Kamera CCTV tidak dapat dihubungi."
ERROR_SNAPSHOT_WRITE: Final = "Snapshot CCTV gagal disimpan ke folder foto."
ERROR_SNAPSHOT_TIMEOUT: Final = (
    "Pengambilan snapshot {stage} melebihi {timeout:.0f} detik. Periksa kamera "
    "atau jaringan."
)
ERROR_SNAPSHOT_NOT_IMAGE: Final = (
    "Kamera mengirim data yang bukan gambar (kemungkinan halaman login atau "
    "sumber kamera salah)."
)


def _looks_like_text(payload: bytes) -> bool:
    """``True`` when a camera answered with HTML/JSON instead of an image."""
    head = payload[:64].lstrip().lower()
    return head[:1] in _TEXT_PAYLOAD_PREFIXES


def _safe_token(value: str, fallback: str) -> str:
    """Return ``value`` as a file-name safe token (``fallback`` if empty)."""
    token = _UNSAFE_FILE_CHARS.sub("-", (value or "").strip()).strip("-")
    return token or fallback


class CctvPlugin(BaseHardwarePlugin):
    """Captures the role based cameras (plate/load/surat jalan) of a station."""

    name = PLUGIN_CCTV
    label = "CCTV Snapshot"

    def __init__(
        self,
        *,
        enabled: bool = False,
        cameras: Iterable[CameraSpec] | None = None,
        storage_root: str = "",
        timeout_s: float = HTTP_TIMEOUT_S,
        grabber: CameraGrabber | None = None,
    ) -> None:
        super().__init__(enabled=enabled)
        self._cameras: tuple[CameraSpec, ...] = tuple(cameras or ())
        self.storage_root = storage_root
        self.timeout_s = timeout_s
        self._grabber: CameraGrabber = grabber or MultiSourceGrabber()

    def __repr__(self) -> str:
        return (
            f"CctvPlugin(enabled={self.is_enabled!r}, "
            f"cameras={[spec.code for spec in self._cameras]!r})"
        )

    @property
    def cameras(self) -> tuple[CameraSpec, ...]:
        """The configured cameras, in ``cameras.sort_order`` order."""
        return self._cameras

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def configure(
        self,
        *,
        enabled: bool | None = None,
        cameras: Iterable[CameraSpec] | Iterable[object] | None = None,
        storage_root: str | None = None,
    ) -> None:
        """Store the ``scale_configs`` CCTV switch plus the ``cameras`` rows."""
        super().configure(enabled=enabled)
        if cameras is not None:
            self.set_cameras(cameras)
        if storage_root is not None:
            self.storage_root = storage_root.strip()

    def set_cameras(
        self,
        cameras: Iterable[CameraSpec] | Iterable[object],
    ) -> None:
        """Replace the cameras with specs **or** raw ``cameras`` rows."""
        items = tuple(cameras or ())
        if all(isinstance(item, CameraSpec) for item in items):
            new_specs = tuple(items)  # type: ignore[arg-type]
        else:
            new_specs = camera_specs(items)
        if new_specs == self._cameras:
            return
        self._cameras = new_specs
        # A changed URL/device must not reuse the OpenCV handle of the old one.
        self._grabber.close()

    def stop(self) -> None:
        """Release the camera handles when the weighing screen closes."""
        super().stop()
        self._grabber.close()

    # ------------------------------------------------------------------
    # Camera lookup
    # ------------------------------------------------------------------
    def camera_for_role(self, role: str) -> CameraSpec:
        """Return the camera of ``role`` (raises when it is not configured)."""
        key = (role or "").strip().upper()
        if key not in CAMERA_ROLES:
            raise PluginError(ERROR_ROLE_UNKNOWN.format(role=role))
        for spec in self._cameras:
            if spec.role == key:
                return spec
        raise PluginError(ERROR_CAMERA_MISSING.format(role=role_label(key)))

    def cameras_for_stage(self, stage: str) -> tuple[CameraSpec, ...]:
        """Cameras that must fire at ``stage`` (enabled **and** source filled)."""
        key = (stage or "").strip().upper()
        if key not in (STAGE_IN, STAGE_OUT):
            raise PluginError(ERROR_STAGE_UNKNOWN.format(stage=stage))
        return tuple(
            spec
            for spec in self._cameras
            if spec.is_usable and spec.handles_stage(key)
        )

    def url_for(self, role: str) -> str:
        """Return the snapshot URL/source configured for ``role``."""
        return self.camera_for_role(role).source

    def _usable_camera(self, role: str) -> CameraSpec:
        """Return the camera of ``role`` or raise why it cannot be used."""
        spec = self.camera_for_role(role)
        label = role_label(spec.role)
        if not spec.is_enabled:
            raise PluginError(ERROR_CAMERA_DISABLED.format(role=label))
        if not spec.source:
            raise PluginError(ERROR_SOURCE_EMPTY.format(role=label))
        return spec

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Capture the snapshot of ``request.role`` under the image folder."""
        if request.action != ACTION_CAPTURE_SNAPSHOT:
            raise PluginError(ERROR_ACTION_UNKNOWN.format(action=request.action))
        stage_label = STAGE_LABELS.get(request.stage, request.stage)
        spec = self._usable_camera(request.role)
        source = parse_camera_source(spec.source)
        root = self._resolve_storage_root()
        relative_path = self.build_relative_path(
            role=spec.role,
            stage=request.stage,
            ticket_no=request.ticket_no,
            plate_number=request.plate_number,
        )
        payload = await self.capture(source, stage_label=stage_label)
        await asyncio.to_thread(
            self._write_file, root / Path(relative_path), payload
        )
        logger.info(
            "Snapshot CCTV %s (%s) tersimpan: %s",
            stage_label,
            spec.role,
            relative_path,
        )
        return PluginOutcome(
            plugin=self.name,
            action=request.action,
            success=True,
            detail=f"Snapshot {role_label(spec.role)} tersimpan.",
            value=relative_path,
        )

    def build_relative_path(
        self,
        *,
        stage: str,
        role: str = CAMERA_ROLE_PLATE,
        ticket_no: str = "",
        plate_number: str = "",
        moment: datetime | None = None,
    ) -> str:
        """Return ``YYYY/MM/<ticket>_<plate>_<role>_<stage>.jpg`` (relative)."""
        stamp = moment or datetime.now()
        ticket = _safe_token(ticket_no, "TICKET")
        plate = _safe_token(plate_number, "PLAT")
        suffix = "in" if stage == STAGE_IN else "out"
        camera = _safe_token((role or CAMERA_ROLE_PLATE).upper(), "PLATE")
        return f"{stamp:%Y/%m}/{ticket}_{plate}_{camera}_{suffix}.jpg"

    async def fetch_bytes(self, url: str) -> bytes:
        """Capture ``url`` in a worker thread (always a validated image)."""
        return await self.capture(parse_camera_source(url), stage_label=url)

    async def capture(
        self,
        source: CameraSource,
        *,
        stage_label: str = "",
    ) -> bytes:
        """Grab one snapshot; ``wait_for`` aborts a hanging camera."""
        label = stage_label or source.label
        try:
            payload = await asyncio.wait_for(
                asyncio.to_thread(
                    self._grabber.grab,
                    source,
                    timeout_s=self.timeout_s,
                    max_bytes=MAX_SNAPSHOT_BYTES,
                ),
                timeout=self.timeout_s + SNAPSHOT_TIMEOUT_GRACE_S,
            )
        except TimeoutError as exc:
            logger.warning("Snapshot CCTV %s melebihi batas waktu", label)
            raise PluginError(
                ERROR_SNAPSHOT_TIMEOUT.format(
                    stage=label, timeout=self.timeout_s
                )
            ) from exc
        self._validate_payload(payload)
        return payload

    async def snapshot_bytes(
        self,
        stage: str,
        role: str = CAMERA_ROLE_PLATE,
    ) -> bytes:
        """Grab one validated frame of ``role`` for the on screen preview.

        Unlike :meth:`execute` nothing is written to ``BASE_IMAGE_URL``: the
        preview is a memory only frame painted inside the weighing panel, so a
        one second refresh loop never litters the shared photo folder with
        throwaway JPEG files (``20-1-app-blueprint.md``).
        """
        stage_label = STAGE_LABELS.get(stage, stage)
        spec = self._usable_camera(role)
        return await self.capture(
            parse_camera_source(spec.source),
            stage_label=f"{stage_label} - {role_label(spec.role)}",
        )

    @staticmethod
    def _validate_payload(payload: bytes) -> None:
        """Reject an empty, oversized, or obviously non-image payload."""
        if not payload:
            raise PluginError(ERROR_SNAPSHOT_EMPTY)
        if len(payload) > MAX_SNAPSHOT_BYTES:
            raise PluginError(ERROR_SNAPSHOT_TOO_LARGE)
        if _looks_like_text(payload):
            logger.warning("Snapshot CCTV bukan gambar (%s byte)", len(payload))
            raise PluginError(ERROR_SNAPSHOT_NOT_IMAGE)

    @staticmethod
    def _write_file(target: Path, payload: bytes) -> None:
        """Blocking write executed inside ``asyncio.to_thread``."""
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        except OSError as exc:
            logger.warning("Snapshot CCTV gagal ditulis ke %s: %s", target, exc)
            raise PluginError(ERROR_SNAPSHOT_WRITE) from exc

    def _resolve_storage_root(self) -> Path:
        """Validate ``storage_root`` and return it as a :class:`Path`."""
        root = self.storage_root.strip()
        if not root:
            raise PluginError(ERROR_STORAGE_EMPTY)
        if root.lower().startswith(("http://", "https://")):
            raise PluginError(ERROR_STORAGE_REMOTE)
        return Path(root)


