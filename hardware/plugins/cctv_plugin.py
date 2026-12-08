"""Optional IP camera plugin: stores a JPEG snapshot per weighing stage.

``20-3-weighbridge-hardware.md`` requires the snapshot of the inbound camera at
Timbang 1 and of the outbound camera at Timbang 2 to be written under
``base_image_url`` and recorded as a **relative** path in
``weighing_tickets.cctv_in_path`` / ``cctv_out_path``.

The plugin never blocks the Flet event loop: the HTTP download and the file
write both run through ``asyncio.to_thread``. A dead camera raises
:class:`~core.exceptions.PluginError`, which
:class:`~hardware.plugins.base.HardwarePluginManager` converts into an
unsuccessful outcome so the ticket is still saved.
"""

from __future__ import annotations

import asyncio
import logging
import re
import urllib.error
import urllib.request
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

logger = logging.getLogger(__name__)

__all__ = ["CctvPlugin"]

HTTP_TIMEOUT_S: Final = 5.0
MAX_SNAPSHOT_BYTES: Final = 8 * 1024 * 1024
_UNSAFE_FILE_CHARS: Final = re.compile(r"[^A-Za-z0-9_-]+")

ERROR_ACTION_UNKNOWN: Final = "Aksi '{action}' tidak dikenali oleh plugin CCTV."
ERROR_STAGE_UNKNOWN: Final = "Tahap penimbangan '{stage}' tidak dikenali CCTV."
ERROR_URL_EMPTY: Final = "URL CCTV untuk {stage} belum diatur."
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


def _safe_token(value: str, fallback: str) -> str:
    """Return ``value`` as a file-name safe token (``fallback`` if empty)."""
    token = _UNSAFE_FILE_CHARS.sub("-", (value or "").strip()).strip("-")
    return token or fallback


class CctvPlugin(BaseHardwarePlugin):
    """Fetches the HTTP/RTSP snapshot of the inbound or outbound camera."""

    name = PLUGIN_CCTV
    label = "CCTV Snapshot"

    def __init__(
        self,
        *,
        enabled: bool = False,
        in_url: str = "",
        out_url: str = "",
        storage_root: str = "",
        timeout_s: float = HTTP_TIMEOUT_S,
    ) -> None:
        super().__init__(enabled=enabled)
        self.in_url = in_url
        self.out_url = out_url
        self.storage_root = storage_root
        self.timeout_s = timeout_s

    def __repr__(self) -> str:
        return (
            f"CctvPlugin(enabled={self.is_enabled!r}, "
            f"in_url={self.in_url!r}, out_url={self.out_url!r})"
        )

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def configure(
        self,
        *,
        enabled: bool | None = None,
        in_url: str | None = None,
        out_url: str | None = None,
        storage_root: str | None = None,
    ) -> None:
        """Store the ``scale_configs`` CCTV columns."""
        super().configure(enabled=enabled)
        if in_url is not None:
            self.in_url = in_url.strip()
        if out_url is not None:
            self.out_url = out_url.strip()
        if storage_root is not None:
            self.storage_root = storage_root.strip()

    def url_for_stage(self, stage: str) -> str:
        """Return the snapshot URL configured for ``stage``."""
        if stage == STAGE_IN:
            return self.in_url
        if stage == STAGE_OUT:
            return self.out_url
        raise PluginError(ERROR_STAGE_UNKNOWN.format(stage=stage))

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Download the snapshot and store it under the shared image folder."""
        if request.action != ACTION_CAPTURE_SNAPSHOT:
            raise PluginError(
                ERROR_ACTION_UNKNOWN.format(action=request.action)
            )
        stage_label = STAGE_LABELS.get(request.stage, request.stage)
        url = self.url_for_stage(request.stage)
        if not url:
            raise PluginError(ERROR_URL_EMPTY.format(stage=stage_label))
        root = self._resolve_storage_root()
        relative_path = self.build_relative_path(
            stage=request.stage,
            ticket_no=request.ticket_no,
            plate_number=request.plate_number,
        )
        payload = await self.fetch_bytes(url)
        await asyncio.to_thread(
            self._write_file, root / Path(relative_path), payload
        )
        logger.info(
            "Snapshot CCTV %s tersimpan: %s", stage_label, relative_path
        )
        return PluginOutcome(
            plugin=self.name,
            action=request.action,
            success=True,
            detail=f"Snapshot {stage_label} tersimpan.",
            value=relative_path,
        )

    def build_relative_path(
        self,
        *,
        stage: str,
        ticket_no: str = "",
        plate_number: str = "",
        moment: datetime | None = None,
    ) -> str:
        """Return ``YYYY/MM/<ticket>_<stage>.jpg`` (never absolute)."""
        stamp = moment or datetime.now()
        ticket = _safe_token(ticket_no, "TICKET")
        plate = _safe_token(plate_number, "PLAT")
        suffix = "in" if stage == STAGE_IN else "out"
        return f"{stamp:%Y/%m}/{ticket}_{plate}_{suffix}.jpg"


    async def fetch_bytes(self, url: str) -> bytes:
        """Download ``url`` in a worker thread (always a JPEG payload)."""
        return await asyncio.to_thread(self._download, url)

    def _download(self, url: str) -> bytes:
        """Blocking download executed inside ``asyncio.to_thread``."""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(url, timeout=self.timeout_s) as response:
                payload = response.read(MAX_SNAPSHOT_BYTES + 1)
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("Snapshot CCTV gagal diambil dari %s: %s", url, exc)
            raise PluginError(ERROR_SNAPSHOT_UNREACHABLE) from exc
        if not payload:
            raise PluginError(ERROR_SNAPSHOT_EMPTY)
        if len(payload) > MAX_SNAPSHOT_BYTES:
            raise PluginError(ERROR_SNAPSHOT_TOO_LARGE)
        return payload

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


