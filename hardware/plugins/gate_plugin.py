"""Optional barrier gate plugin: opens the palang after a ticket is saved.

The gate is driven through an HTTP endpoint (``gate_endpoint_url``) that fronts
an HTTP relay board, a Modbus/TCP gateway, or a serial relay controller; the
plugin itself only speaks JSON over HTTP so no extra driver is required
(``20-3-weighbridge-hardware.md``). The call is executed with
``asyncio.to_thread`` and any failure is turned into a
:class:`~core.exceptions.PluginError` so a broken gate never cancels a weighing.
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
    ACTION_OPEN_GATE,
    PLUGIN_GATE,
    STAGE_LABELS,
    BaseHardwarePlugin,
    PluginOutcome,
    PluginRequest,
)

logger = logging.getLogger(__name__)

__all__ = ["GatePlugin"]

GATE_COMMAND: Final = "OPEN"
GATE_TIMEOUT_S: Final = 3.0
HTTP_METHOD: Final = "POST"

ERROR_GATE_ACTION: Final = "Aksi '{action}' tidak dikenali oleh plugin gate."
ERROR_GATE_ENDPOINT: Final = "Endpoint barrier gate belum diatur."
ERROR_GATE_UNREACHABLE: Final = "Barrier gate tidak dapat dihubungi."
ERROR_GATE_REJECTED: Final = "Barrier gate menolak perintah buka (HTTP {status})."


class GatePlugin(BaseHardwarePlugin):
    """Sends the ``OPEN`` command of the barrier gate over HTTP."""

    name = PLUGIN_GATE
    label = "Barrier Gate"

    def __init__(
        self,
        *,
        enabled: bool = False,
        endpoint_url: str = "",
        timeout_s: float = GATE_TIMEOUT_S,
    ) -> None:
        super().__init__(enabled=enabled)
        self.endpoint_url = endpoint_url
        self.timeout_s = timeout_s

    def __repr__(self) -> str:
        return (
            f"GatePlugin(enabled={self.is_enabled!r}, "
            f"endpoint_url={self.endpoint_url!r})"
        )

    def configure(
        self,
        *,
        enabled: bool | None = None,
        endpoint_url: str | None = None,
    ) -> None:
        """Store the ``scale_configs`` barrier gate columns."""
        super().configure(enabled=enabled)
        if endpoint_url is not None:
            self.endpoint_url = endpoint_url.strip()

    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Push the ``OPEN`` command and report the outcome."""
        if request.action != ACTION_OPEN_GATE:
            raise PluginError(ERROR_GATE_ACTION.format(action=request.action))
        endpoint = self.endpoint_url.strip()
        if not endpoint:
            raise PluginError(ERROR_GATE_ENDPOINT)
        payload = self.build_payload(request)
        status = await asyncio.to_thread(self._post, endpoint, payload)
        stage_label = STAGE_LABELS.get(request.stage, request.stage)
        logger.info("Palang dibuka untuk tahap %s", stage_label)
        return PluginOutcome(
            plugin=self.name,
            action=request.action,
            success=True,
            detail=f"Palang dibuka pada {stage_label}.",
            value=str(status),
        )

    def build_payload(self, request: PluginRequest) -> dict[str, Any]:
        """Return the JSON body sent to the relay endpoint."""
        return {
            "command": GATE_COMMAND,
            "stage": request.stage,
            "ticket_no": request.ticket_no,
            "plate_number": request.plate_number,
        }

    def _post(self, endpoint: str, payload: dict[str, Any]) -> int:
        """Blocking HTTP POST executed inside ``asyncio.to_thread``."""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        http_request = urllib.request.Request(
            endpoint,
            data=body,
            method=HTTP_METHOD,
            headers={"Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(http_request, timeout=self.timeout_s) as response:
                status = getattr(response, "status", None) or response.getcode()
        except urllib.error.HTTPError as exc:
            logger.warning("Barrier gate menolak perintah: HTTP %s", exc.code)
            raise PluginError(
                ERROR_GATE_REJECTED.format(status=exc.code)
            ) from exc
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("Barrier gate gagal dihubungi: %s", exc)
            raise PluginError(ERROR_GATE_UNREACHABLE) from exc
        if status is None or not 200 <= int(status) < 300:
            raise PluginError(ERROR_GATE_REJECTED.format(status=status))
        return int(status)
