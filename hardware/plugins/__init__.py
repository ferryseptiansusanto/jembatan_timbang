"""Optional plug-and-play hardware plugins (``20-3``, T4.1.1).

Each plugin (CCTV snapshot, barrier gate, RFID/ANPR) is enabled or disabled per
station from the Settings menu and must degrade gracefully (raise
``core.exceptions.PluginError``) when the device is offline, so a missing
peripheral never blocks the weighing flow.

The layer is deliberately headless: it imports neither ``flet`` nor
``sqlalchemy`` nor any ``modules`` code, so it is unit tested without a GUI
window. :class:`HardwarePluginManager` is the only public entry point and it
never raises - every device failure becomes a failed ``PluginOutcome``.
"""

from __future__ import annotations

from hardware.plugins.base import (
    ACTION_CAPTURE_SNAPSHOT,
    ACTION_OPEN_GATE,
    ACTION_READ_PLATE,
    PLUGIN_CCTV,
    PLUGIN_CONFIG_KEYS,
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
from hardware.plugins.cctv_plugin import CctvPlugin
from hardware.plugins.gate_plugin import GatePlugin
from hardware.plugins.rfid_anpr_plugin import RfidAnprPlugin

__all__ = [
    "ACTION_CAPTURE_SNAPSHOT",
    "ACTION_OPEN_GATE",
    "ACTION_READ_PLATE",
    "BaseHardwarePlugin",
    "CctvPlugin",
    "GatePlugin",
    "HardwarePluginManager",
    "PLUGIN_CCTV",
    "PLUGIN_CONFIG_KEYS",
    "PLUGIN_GATE",
    "PLUGIN_KEYS",
    "PLUGIN_LABELS",
    "PLUGIN_RFID_ANPR",
    "PluginOutcome",
    "PluginRequest",
    "RfidAnprPlugin",
    "STAGE_IN",
    "STAGE_LABELS",
    "STAGE_OUT",
    "build_default_manager",
]
