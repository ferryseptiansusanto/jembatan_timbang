"""Headless description of one configured camera (a ``cameras`` row).

``20-1-app-blueprint.md`` replaces the two fixed camera URLs by three role
based cameras (``PLATE``, ``LOAD``, ``DO``) stored in the ``cameras`` table.
The hardware layer never imports ``sqlalchemy`` nor ``modules.*``
(``02-architecture-mvvc.md``), so the weighing logic reads the ORM rows and the
coordinator maps each row onto an immutable :class:`CameraSpec` that the CCTV
plugin can consume. Keeping the mapping here (instead of inside the plugin)
lets ``pytest`` verify the role/trigger rules without a database, a window, or
a physical camera.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

__all__ = [
    "CAMERA_ROLES",
    "CAMERA_ROLE_DO",
    "CAMERA_ROLE_LABELS",
    "CAMERA_ROLE_LOAD",
    "CAMERA_ROLE_PLATE",
    "CAMERA_TRIGGERS",
    "CAMERA_TRIGGER_BOTH",
    "CAMERA_TRIGGER_IN",
    "CAMERA_TRIGGER_OUT",
    "DEFAULT_CAMERA_TIMEOUT_S",
    "CameraSpec",
    "camera_specs",
    "role_label",
]

# --- Roles (mirrors ``models.master.CameraRole``) ----------------------------
CAMERA_ROLE_PLATE: Final = "PLATE"
CAMERA_ROLE_LOAD: Final = "LOAD"
CAMERA_ROLE_DO: Final = "DO"
CAMERA_ROLES: Final[tuple[str, ...]] = (
    CAMERA_ROLE_PLATE,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_DO,
)
CAMERA_ROLE_LABELS: Final[dict[str, str]] = {
    CAMERA_ROLE_PLATE: "Nomor Polisi",
    CAMERA_ROLE_LOAD: "Muatan",
    CAMERA_ROLE_DO: "Surat Jalan",
}

# --- Trigger stages (mirrors ``models.master.CameraTrigger``) ----------------
CAMERA_TRIGGER_IN: Final = "IN"
CAMERA_TRIGGER_OUT: Final = "OUT"
CAMERA_TRIGGER_BOTH: Final = "BOTH"
CAMERA_TRIGGERS: Final[tuple[str, ...]] = (
    CAMERA_TRIGGER_IN,
    CAMERA_TRIGGER_OUT,
    CAMERA_TRIGGER_BOTH,
)

DEFAULT_CAMERA_TIMEOUT_S: Final = 5.0


def _text(value: Any) -> str:
    """Return ``value`` as trimmed text (``""`` for ``None``)."""
    if value is None:
        return ""
    return str(value).strip()


def role_label(role: str) -> str:
    """Return the Indonesian label of ``role`` (or the raw code)."""
    key = _text(role).upper()
    return CAMERA_ROLE_LABELS.get(key, key)


@dataclass(frozen=True, slots=True)
class CameraSpec:
    """One camera of the ``cameras`` table, ready for the CCTV plugin."""

    code: str
    role: str
    name: str = ""
    source: str = ""
    trigger_stage: str = CAMERA_TRIGGER_BOTH
    is_enabled: bool = False
    timeout_s: float = DEFAULT_CAMERA_TIMEOUT_S

    @classmethod
    def from_row(cls, row: Any) -> CameraSpec | None:
        """Build a spec from an ORM ``Camera`` row (or a mapping).

        Returns ``None`` when the row has no ``code`` or an unknown ``role`` so
        a hand edited database can never crash the weighing screen.
        """
        code = _text(cls._value(row, "code"))
        role = _text(cls._value(row, "role")).upper()
        if not code or role not in CAMERA_ROLES:
            return None
        trigger = _text(cls._value(row, "trigger_stage")).upper()
        if trigger not in CAMERA_TRIGGERS:
            trigger = CAMERA_TRIGGER_BOTH
        return cls(
            code=code,
            role=role,
            name=_text(cls._value(row, "name")),
            source=_text(cls._value(row, "source")),
            trigger_stage=trigger,
            is_enabled=bool(cls._value(row, "is_enabled", False)),
            timeout_s=cls._timeout(cls._value(row, "timeout_s")),
        )

    @staticmethod
    def _value(row: Any, key: str, default: Any = None) -> Any:
        """Read ``key`` from a mapping or an ORM row."""
        if isinstance(row, Mapping):
            return row.get(key, default)
        return getattr(row, key, default)

    @staticmethod
    def _timeout(raw: Any) -> float:
        """Return a positive timeout; ``Decimal``/``str`` are accepted too."""
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return DEFAULT_CAMERA_TIMEOUT_S
        return value if value > 0 else DEFAULT_CAMERA_TIMEOUT_S

    @property
    def is_usable(self) -> bool:
        """``True`` when the camera is enabled **and** has a source."""
        return self.is_enabled and bool(self.source)

    @property
    def label(self) -> str:
        """Display label: ``"Nomor Polisi (CAM-PLAT)"``."""
        return f"{role_label(self.role)} ({self.code})"

    def handles_stage(self, stage: str) -> bool:
        """``True`` when this camera must fire at ``stage`` (``IN``/``OUT``)."""
        key = _text(stage).upper()
        if key not in (CAMERA_TRIGGER_IN, CAMERA_TRIGGER_OUT):
            return False
        return self.trigger_stage in (CAMERA_TRIGGER_BOTH, key)


def camera_specs(rows: Iterable[Any]) -> tuple[CameraSpec, ...]:
    """Map every valid ``cameras`` row onto a spec (order preserved)."""
    specs: list[CameraSpec] = []
    for row in rows or ():
        spec = CameraSpec.from_row(row)
        if spec is not None:
            specs.append(spec)
    return tuple(specs)
