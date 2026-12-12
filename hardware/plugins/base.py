"""Contract and manager of the optional weighbridge peripherals.

Every optional device (CCTV snapshot, barrier gate, RFID/ANPR reader) is a
:class:`BaseHardwarePlugin` registered in a :class:`HardwarePluginManager`
(``.cline/rules/20-3-weighbridge-hardware.md``). This module implements the
three promises of that blueprint:

* a plugin only runs while :attr:`BaseHardwarePlugin.is_enabled` is ``True`` -
  the flag is stored in ``scale_configs`` and edited in the Settings menu,
* a dead camera, an unreachable gate, or a missing reader never breaks the
  weighing transaction: every failure is caught per plugin and returned as an
  unsuccessful :class:`PluginOutcome` with a ``logger.warning``,
* the layer imports neither ``flet`` nor ``sqlalchemy`` nor ``modules.*`` so it
  stays 100% headless for ``pytest``.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from core.exceptions import PluginError
from hardware.plugins.camera_spec import (
    CAMERA_ROLE_PLATE,
    CameraSpec,
    camera_specs,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_CAPTURE_SNAPSHOT",
    "ACTION_OPEN_GATE",
    "ACTION_READ_PLATE",
    "BaseHardwarePlugin",
    "HardwarePluginManager",
    "PLUGIN_CCTV",
    "PLUGIN_CONFIG_KEYS",
    "PLUGIN_GATE",
    "PLUGIN_KEYS",
    "PLUGIN_LABELS",
    "PLUGIN_RFID_ANPR",
    "PluginOutcome",
    "PluginRequest",
    "STAGE_IN",
    "STAGE_LABELS",
    "STAGE_OUT",
    "build_default_manager",
]

# --- Plugin identity ---------------------------------------------------------
PLUGIN_CCTV: Final = "cctv"
PLUGIN_GATE: Final = "gate"
PLUGIN_RFID_ANPR: Final = "rfid_anpr"
PLUGIN_KEYS: Final[tuple[str, ...]] = (PLUGIN_CCTV, PLUGIN_GATE, PLUGIN_RFID_ANPR)
PLUGIN_LABELS: Final[dict[str, str]] = {
    PLUGIN_CCTV: "CCTV Snapshot",
    PLUGIN_GATE: "Barrier Gate",
    PLUGIN_RFID_ANPR: "RFID / ANPR",
}
# ``scale_configs`` columns read by ``HardwarePluginManager.apply_config()``
# (``cctv_enabled``, ``gate_endpoint_url``, ``rfid_anpr_endpoint``, ...).
PLUGIN_CONFIG_KEYS: Final[dict[str, tuple[str, ...]]] = {
    PLUGIN_CCTV: ("cctv_enabled", "base_image_url"),
    PLUGIN_GATE: ("gate_enabled", "gate_endpoint_url"),
    PLUGIN_RFID_ANPR: ("rfid_anpr_enabled", "rfid_anpr_endpoint"),
}

# --- Weighing stages (mirrors ``modules.weighing.weighing_state``) -----------
STAGE_IN: Final = "IN"
STAGE_OUT: Final = "OUT"
STAGE_LABELS: Final[dict[str, str]] = {
    STAGE_IN: "Timbang 1 (Masuk)",
    STAGE_OUT: "Timbang 2 (Keluar)",
}

# --- Supported actions -------------------------------------------------------
ACTION_CAPTURE_SNAPSHOT: Final = "CAPTURE_SNAPSHOT"
ACTION_OPEN_GATE: Final = "OPEN_GATE"
ACTION_READ_PLATE: Final = "READ_PLATE"

# --- Indonesian labels -------------------------------------------------------
PLUGIN_ENABLED_LABEL: Final = "Aktif"
PLUGIN_DISABLED_LABEL: Final = "Nonaktif"
PLUGIN_READY_LABEL: Final = "Siap"

# --- Indonesian messages -----------------------------------------------------
ERROR_PLUGIN_NAME: Final = "Plugin perangkat keras wajib memiliki nama."
ERROR_PLUGIN_DUPLICATE: Final = "Plugin perangkat keras '{name}' sudah terdaftar."
ERROR_PLUGIN_NOT_FOUND: Final = "Plugin '{name}' tidak terdaftar pada station ini."
ERROR_PLUGIN_DISABLED: Final = "Plugin '{name}' sedang dinonaktifkan."
ERROR_PLUGIN_UNEXPECTED: Final = "Plugin perangkat keras gagal dijalankan."
ERROR_ACTION_UNSUPPORTED: Final = (
    "Aksi '{action}' tidak didukung oleh plugin {name}."
)


def _as_text(value: Any) -> str:
    """Return ``value`` as a trimmed string (``""`` for ``None``)."""
    if value is None:
        return ""
    return str(value).strip()


@dataclass(frozen=True, slots=True)
class PluginRequest:
    """One optional device action requested by the weighing coordinator."""

    action: str
    stage: str = ""
    ticket_no: str = ""
    plate_number: str = ""
    role: str = ""


@dataclass(frozen=True, slots=True)
class PluginOutcome:
    """Result of one plugin execution.

    ``success`` is ``False`` for a skipped (disabled/unknown) plugin and for a
    failed device; ``skipped`` distinguishes the first case so the coordinator
    can log a debug line instead of a warning.
    """

    plugin: str
    action: str
    success: bool
    skipped: bool = False
    detail: str = ""
    value: str = ""

    @property
    def has_value(self) -> bool:
        """``True`` when the plugin produced a usable string (path/plate)."""
        return bool(self.value)


class BaseHardwarePlugin(ABC):
    """Abstract contract of every optional peripheral (``20-3``)."""

    name: str = ""
    label: str = ""

    def __init__(self, *, enabled: bool = False) -> None:
        self._enabled = bool(enabled)
        self._started = False
        self.last_error = ""
        self.last_run_at: datetime | None = None

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(name={self.name!r}, "
            f"enabled={self.is_enabled!r})"
        )

    # ------------------------------------------------------------------
    # State exposed to the Settings screen and the dashboard
    # ------------------------------------------------------------------
    @property
    def is_enabled(self) -> bool:
        """``True`` while the Settings menu keeps the plugin active."""
        return self._enabled

    @property
    def is_started(self) -> bool:
        """``True`` after :meth:`start` ran for an enabled plugin."""
        return self._started

    @property
    def status_label(self) -> str:
        """Indonesian one word status label."""
        if not self._enabled:
            return PLUGIN_DISABLED_LABEL
        return PLUGIN_READY_LABEL if self._started else PLUGIN_ENABLED_LABEL

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable the plugin; disabling also stops it."""
        self._enabled = bool(enabled)
        if not self._enabled:
            self._started = False

    def configure(self, *, enabled: bool | None = None, **options: Any) -> None:
        """Apply the stored ``scale_configs`` flags (subclasses extend it)."""
        if enabled is not None:
            self.set_enabled(enabled)

    def start(self) -> None:
        """Mark the enabled plugin ready (called once per weighing screen)."""
        self._started = self.is_enabled
        if self._started:
            logger.info("Plugin %s aktif", self.label or self.name)

    def stop(self) -> None:
        """Release the plugin (idempotent, used when the window closes)."""
        self._started = False

    def record_error(self, message: str) -> None:
        """Remember the last failure so Settings can show it."""
        self.last_error = message

    def record_success(self) -> None:
        """Clear the last failure and stamp the successful run."""
        self.last_error = ""
        self.last_run_at = datetime.now().astimezone()

    # ------------------------------------------------------------------
    # Contract
    # ------------------------------------------------------------------
    @abstractmethod
    async def execute(self, request: PluginRequest) -> PluginOutcome:
        """Run one action; raise :class:`PluginError` when the device fails."""


class HardwarePluginManager:
    """Registry that runs the enabled plugins without breaking a ticket."""

    def __init__(
        self,
        plugins: Iterable[BaseHardwarePlugin] | None = None,
    ) -> None:
        self._plugins: dict[str, BaseHardwarePlugin] = {}
        for plugin in plugins or ():
            self.register(plugin)

    # ------------------------------------------------------------------
    # Registry
    # ------------------------------------------------------------------
    def register(self, plugin: BaseHardwarePlugin) -> BaseHardwarePlugin:
        """Add ``plugin`` to the registry (a unique ``name`` is required)."""
        name = _as_text(getattr(plugin, "name", ""))
        if not name:
            raise ValueError(ERROR_PLUGIN_NAME)
        if name in self._plugins:
            raise ValueError(ERROR_PLUGIN_DUPLICATE.format(name=name))
        self._plugins[name] = plugin
        return plugin

    def get(self, name: str) -> BaseHardwarePlugin | None:
        """Return the plugin registered as ``name``, or ``None``."""
        return self._plugins.get(_as_text(name))

    def names(self) -> tuple[str, ...]:
        """Registered plugin names in registration order."""
        return tuple(self._plugins)

    @property
    def plugins(self) -> tuple[BaseHardwarePlugin, ...]:
        """Every registered plugin."""
        return tuple(self._plugins.values())

    @property
    def enabled_plugins(self) -> tuple[BaseHardwarePlugin, ...]:
        """Only the plugins enabled in ``scale_configs``."""
        return tuple(
            plugin for plugin in self._plugins.values() if plugin.is_enabled
        )

    def __iter__(self) -> Iterator[BaseHardwarePlugin]:
        return iter(self._plugins.values())

    def __len__(self) -> int:
        return len(self._plugins)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._plugins

    def set_enabled(self, name: str, enabled: bool) -> bool:
        """Enable/disable one plugin; ``False`` when it is not registered."""
        plugin = self.get(name)
        if plugin is None:
            logger.warning("Plugin %s tidak terdaftar", name)
            return False
        plugin.set_enabled(enabled)
        return True

    # ------------------------------------------------------------------
    # Configuration (``scale_configs``)
    # ------------------------------------------------------------------
    @staticmethod
    def _config_value(config: Any, key: str, default: Any = None) -> Any:
        """Read ``key`` from a mapping or an ORM row (``ScaleConfig``)."""
        if isinstance(config, Mapping):
            return config.get(key, default)
        return getattr(config, key, default)

    def apply_config(
        self,
        config: Any,
        *,
        cameras: Iterable[Any] | None = None,
    ) -> tuple[str, ...]:
        """Copy the ``scale_configs`` plugin flags onto the plugins.

        ``config`` is either the ORM ``ScaleConfig`` row or a plain mapping, so
        the tests (and a future JSON settings file) can drive it directly. A
        missing attribute means *disabled* with an empty endpoint. ``cameras``
        carries the ``cameras`` rows (or their
        :class:`~hardware.plugins.camera_spec.CameraSpec` projections), which
        replaced the fixed ``cctv_in_url``/``cctv_out_url`` pair when the
        role based cameras arrived (``20-1-app-blueprint.md``).
        """
        cctv = self.get(PLUGIN_CCTV)
        if cctv is not None:
            cctv.configure(
                enabled=bool(self._config_value(config, "cctv_enabled", False)),
                cameras=camera_specs(cameras or ()),
                storage_root=_as_text(
                    self._config_value(config, "base_image_url")
                ),
            )
        gate = self.get(PLUGIN_GATE)
        if gate is not None:
            gate.configure(
                enabled=bool(self._config_value(config, "gate_enabled", False)),
                endpoint_url=_as_text(
                    self._config_value(config, "gate_endpoint_url")
                ),
            )
        reader = self.get(PLUGIN_RFID_ANPR)
        if reader is not None:
            reader.configure(
                enabled=bool(
                    self._config_value(config, "rfid_anpr_enabled", False)
                ),
                endpoint_url=_as_text(
                    self._config_value(config, "rfid_anpr_endpoint")
                ),
            )
        active = tuple(plugin.name for plugin in self.enabled_plugins)
        logger.info(
            "Plugin perangkat keras aktif: %s", ", ".join(active) or "-"
        )
        return active


    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> tuple[str, ...]:
        """Start every enabled plugin, isolating each failure."""
        started: list[str] = []
        for plugin in self.plugins:
            if not plugin.is_enabled:
                plugin.stop()
                continue
            try:
                plugin.start()
            except Exception:  # noqa: BLE001 - a device never crashes the app
                logger.exception("Plugin %s gagal dijalankan", plugin.name)
                plugin.record_error(ERROR_PLUGIN_UNEXPECTED)
                continue
            started.append(plugin.name)
        return tuple(started)

    def stop(self) -> None:
        """Stop every registered plugin (window close / lock screen)."""
        for plugin in self.plugins:
            try:
                plugin.stop()
            except Exception:  # noqa: BLE001 - shutdown stays best effort
                logger.exception("Plugin %s gagal dihentikan", plugin.name)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    async def run(self, name: str, request: PluginRequest) -> PluginOutcome:
        """Execute ``request`` on one plugin; failures are never raised."""
        key = _as_text(name)
        plugin = self.get(key)
        if plugin is None:
            logger.warning("Plugin %s tidak terdaftar", key)
            return PluginOutcome(
                plugin=key,
                action=request.action,
                success=False,
                skipped=True,
                detail=ERROR_PLUGIN_NOT_FOUND.format(name=key),
            )
        if not plugin.is_enabled:
            logger.debug("Plugin %s dinonaktifkan; aksi dilewati", key)
            return PluginOutcome(
                plugin=key,
                action=request.action,
                success=False,
                skipped=True,
                detail=ERROR_PLUGIN_DISABLED.format(name=key),
            )
        try:
            outcome = await plugin.execute(request)
        except (PluginError, ValueError) as exc:
            logger.warning(
                "Plugin %s gagal menjalankan %s: %s",
                key,
                request.action,
                exc,
            )
            plugin.record_error(str(exc) or ERROR_PLUGIN_UNEXPECTED)
            return PluginOutcome(
                plugin=key,
                action=request.action,
                success=False,
                detail=str(exc) or ERROR_PLUGIN_UNEXPECTED,
            )
        except Exception:  # noqa: BLE001 - an optional device is never fatal
            logger.exception(
                "Kesalahan tak terduga pada plugin %s saat %s",
                key,
                request.action,
            )
            plugin.record_error(ERROR_PLUGIN_UNEXPECTED)
            return PluginOutcome(
                plugin=key,
                action=request.action,
                success=False,
                detail=ERROR_PLUGIN_UNEXPECTED,
            )
        if outcome.success:
            plugin.record_success()
        return outcome

    # ------------------------------------------------------------------
    # Typed helpers used by ``WeighingCoordinator``
    # ------------------------------------------------------------------
    async def capture_snapshot(
        self,
        *,
        stage: str,
        role: str = CAMERA_ROLE_PLATE,
        ticket_no: str = "",
        plate_number: str = "",
    ) -> str:
        """Return the relative snapshot path; empty when skipped or failed."""
        outcome = await self.run(
            PLUGIN_CCTV,
            PluginRequest(
                action=ACTION_CAPTURE_SNAPSHOT,
                stage=stage,
                ticket_no=ticket_no,
                plate_number=plate_number,
                role=role,
            ),
        )
        return outcome.value if outcome.success else ""

    async def capture_snapshots(
        self,
        *,
        stage: str,
        ticket_no: str = "",
        plate_number: str = "",
    ) -> dict[str, str]:
        """Capture every usable camera at ``stage`` as ``{role: path}``.

        A dead camera only drops its own entry: the remaining roles are still
        captured and the ticket is saved as usual
        (``20-3-weighbridge-hardware.md``).
        """
        paths: dict[str, str] = {}
        for spec in self.cameras_for_stage(stage):
            path = await self.capture_snapshot(
                stage=stage,
                role=spec.role,
                ticket_no=ticket_no,
                plate_number=plate_number,
            )
            if path:
                paths[spec.role] = path
        return paths

    def configured_cameras(self) -> tuple[CameraSpec, ...]:
        """Return the cameras configured on the CCTV plugin (``()`` if none)."""
        plugin = self.get(PLUGIN_CCTV)
        specs = getattr(plugin, "cameras", ()) if plugin is not None else ()
        return tuple(specs or ())

    def cameras_for_stage(self, stage: str) -> tuple[CameraSpec, ...]:
        """Return the **enabled** cameras that must fire at ``stage``."""
        plugin = self.get(PLUGIN_CCTV)
        if plugin is None or not plugin.is_enabled:
            return ()
        lister = getattr(plugin, "cameras_for_stage", None)
        if not callable(lister):
            return ()
        try:
            return tuple(lister(stage) or ())
        except (PluginError, ValueError) as exc:
            logger.warning("Daftar kamera tahap %s gagal dibaca: %s", stage, exc)
            return ()

    async def preview_frame(
        self,
        *,
        stage: str,
        role: str = CAMERA_ROLE_PLATE,
    ) -> bytes:
        """Return one JPEG frame of ``role`` for the on screen CCTV preview.

        The preview is a diagnostic view of the weighing screen, never a ticket
        action: it writes no file, and a missing, disabled, or unreachable
        camera simply returns ``b""`` instead of raising
        (``20-3-weighbridge-hardware.md``). The camera handle is shared with
        :meth:`capture_snapshot`, so the preview does not open an extra DVR
        session.
        """
        plugin = self.get(PLUGIN_CCTV)
        if plugin is None:
            logger.debug("Pratinjau CCTV dilewati: plugin tidak terdaftar")
            return b""
        if not plugin.is_enabled:
            logger.debug("Pratinjau CCTV dilewati: plugin dinonaktifkan")
            return b""
        snapshot = getattr(plugin, "snapshot_bytes", None)
        if not callable(snapshot):
            logger.warning("Plugin CCTV tidak mendukung pratinjau frame")
            return b""
        try:
            payload = await snapshot(stage, role)
        except (PluginError, ValueError) as exc:
            logger.warning("Pratinjau CCTV gagal: %s", exc)
            plugin.record_error(str(exc) or ERROR_PLUGIN_UNEXPECTED)
            return b""
        except Exception:  # noqa: BLE001 - the preview is never fatal
            logger.exception("Kesalahan tak terduga saat mengambil pratinjau CCTV")
            plugin.record_error(ERROR_PLUGIN_UNEXPECTED)
            return b""
        return payload or b""

    async def open_gate(
        self,
        *,
        stage: str,
        ticket_no: str = "",
        plate_number: str = "",
    ) -> PluginOutcome:
        """Ask the barrier gate to open after a ticket was saved."""
        return await self.run(
            PLUGIN_GATE,
            PluginRequest(
                action=ACTION_OPEN_GATE,
                stage=stage,
                ticket_no=ticket_no,
                plate_number=plate_number,
            ),
        )

    async def detect_plate(self, *, plate_number: str = "") -> str:
        """Return the plate detected by RFID/ANPR; ``""`` when unavailable."""
        outcome = await self.run(
            PLUGIN_RFID_ANPR,
            PluginRequest(
                action=ACTION_READ_PLATE,
                plate_number=plate_number,
            ),
        )
        return outcome.value if outcome.success else ""


def build_default_manager() -> HardwarePluginManager:
    """Return a manager with the three optional plugins registered.

    The imports stay inside the function so ``hardware.plugins.base`` never
    imports its own subclasses at module import time (circular import guard).
    """
    from hardware.plugins.cctv_plugin import CctvPlugin
    from hardware.plugins.gate_plugin import GatePlugin
    from hardware.plugins.rfid_anpr_plugin import RfidAnprPlugin

    return HardwarePluginManager([CctvPlugin(), GatePlugin(), RfidAnprPlugin()])



