"""Optional RFID/ANPR plugin: auto-fills the plate number of an approaching truck.

The reader (a UHF RFID gate or an ANPR camera) is polled through
``rfid_anpr_endpoint``; the JSON response is normalised with
:func:`models.master.sanitize_plate_number` so the coordinator can drop it
straight into the weighing form (``20-3-weighbridge-hardware.md``). Every
network failure raises :class:`~core.exceptions.PluginError`, which the
:class:`~hardware.plugins.base.HardwarePluginManager` swallows: a missing reader
never blocks a manual weighing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.request
from typing import Any, Final

from core.exceptions import PluginError
from hardware.plugins.base import (
    ACTION_READ_PLATE,
    PLUGIN_RFID_ANPR,
    BaseHardwarePlugin,
    PluginOutcome,
    PluginRequest,
)
from models.master import (
    MAX_PLATE_LENGTH,
    MIN_PLATE_LENGTH,
    sanitize_plate_number,
)

logger = logging.getLogger(__name__)

__all__ = ["RfidAnprPlugin"]

RFID_TIMEOUT_S: Final = 2.0
HTTP_METHOD: Final = "GET"
PLATE_KEYS: Final[tuple[str, ...]] = ("plate_number", "plate", "tag", "value")

ERROR_RFID_ACTION: Final = "Aksi '{action}' tidak dikenali oleh plugin RFID/ANPR."
ERROR_RFID_ENDPOINT: Final = "Endpoint RFID/ANPR belum diatur."
ERROR_RFID_UNREACHABLE: Final = "Pembaca RFID/ANPR tidak dapat dihubungi."
ERROR_RFID_REJECTED: Final = "Pembaca RFID/ANPR menolak permintaan."
ERROR_RFID_PAYLOAD: Final = "Respons RFID/ANPR bukan JSON yang valid."
ERROR_RFID_EMPTY: Final = "RFID/ANPR tidak mendeteksi nomor polisi."
ERROR_RFID_INVALID: Final = (
    "Nomor polisi hasil RFID/ANPR tidak valid "
    f"(minimal {MIN_PLATE_LENGTH}, maksimal {MAX_PLATE_LENGTH} karakter)."
)


class RfidAnprPlugin(BaseHardwarePlugin):
    """Reads the plate number detected by the RFID/ANPR endpoint."""

    name = PLUGIN_RFID_ANPR
    label = "RFID / ANPR"

    def __init__(
        self,
        *,
        enabled: bool = False,
        endpoint_url: str = "",
        timeout_s: float = RFID_TIMEOUT_S,
    ) -> None:
        super().__init__(enabled=enabled)
        self.endpoint_url = endpoint_url
        self.timeout_s = timeout_s

    def __repr__(self) -> str:
        return (
            f"RfidAnprPlugin(enabled={self.is_enabled!r}, "
            f"endpoint_url={self.endpoint_url!r})"
        )

    def configure(
        self,
        *,
        enabled: bool | None = None,
        endpoint_url: str | None = None,
    ) -> None:
        """Store the ``scale_configs`` RFID/ANPR columns."""
        super().configure(enabled=enabled)
        if endpoint_url is not None:
            self.endpoint_url = endpoint_url.strip()

    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Poll the reader and return the normalised plate number."""
        if request.action != ACTION_READ_PLATE:
            raise PluginError(ERROR_RFID_ACTION.format(action=request.action))
        endpoint = self.endpoint_url.strip()
        if not endpoint:
            raise PluginError(ERROR_RFID_ENDPOINT)
        raw = await asyncio.to_thread(self._fetch, endpoint)
        plate = self.parse_plate(raw)
        logger.info("RFID/ANPR mendeteksi plat %s", plate)
        return PluginOutcome(
            plugin=self.name,
            action=request.action,
            success=True,
            detail="Plat nomor terdeteksi otomatis.",
            value=plate,
        )

    @staticmethod
    def parse_plate(payload: str) -> str:
        """Extract and normalise the plate number from the JSON ``payload``."""
        try:
            data: Any = json.loads(payload or "{}")
        except json.JSONDecodeError as exc:
            raise PluginError(ERROR_RFID_PAYLOAD) from exc
        candidate = _first_plate_value(data)
        plate = sanitize_plate_number(candidate)
        if not plate:
            raise PluginError(ERROR_RFID_EMPTY)
        if not MIN_PLATE_LENGTH <= len(plate) <= MAX_PLATE_LENGTH:
            raise PluginError(ERROR_RFID_INVALID)
        return plate

    def _fetch(self, endpoint: str) -> str:
        """Blocking HTTP GET executed inside ``asyncio.to_thread``."""
        http_request = urllib.request.Request(endpoint, method=HTTP_METHOD)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(http_request, timeout=self.timeout_s) as response:
                return response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            logger.warning("RFID/ANPR menolak permintaan: HTTP %s", exc.code)
            raise PluginError(ERROR_RFID_REJECTED) from exc
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("RFID/ANPR gagal dihubungi: %s", exc)
            raise PluginError(ERROR_RFID_UNREACHABLE) from exc


def _first_plate_value(data: Any) -> str:
    """Return the first known plate key found in ``data`` (``str`` fallback)."""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for key in PLATE_KEYS:
            candidate = data.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate
        if isinstance(data.get("data"), dict):
            return _first_plate_value(data["data"])
    return ""
