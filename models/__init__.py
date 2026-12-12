"""SQLAlchemy 2.0 model package.

``Base`` (``DeclarativeBase``) and ``AuditMixin`` live in ``models/base.py``.
Every model module imported by this barrel is registered on ``Base.metadata`` so
Alembic autogenerate sees the full schema.
"""

from __future__ import annotations

from models.auth import User, UserRole
from models.base import AuditMixin, Base
from models.master import (
    Camera,
    CameraRole,
    CameraTrigger,
    Material,
    Partner,
    PartnerType,
    ScaleConfig,
    Vehicle,
    VehicleType,
    normalize_plate_number,
    sanitize_plate_number,
)
from models.transaction import (
    AuditLog,
    FlowType,
    PhotoRole,
    PhotoSource,
    PhotoStage,
    TicketPhoto,
    TicketStatus,
    WeighingTicket,
)

__all__ = [
    "AuditLog",
    "AuditMixin",
    "Base",
    "Camera",
    "CameraRole",
    "CameraTrigger",
    "FlowType",
    "Material",
    "Partner",
    "PartnerType",
    "PhotoRole",
    "PhotoSource",
    "PhotoStage",
    "ScaleConfig",
    "TicketPhoto",
    "TicketStatus",
    "User",
    "UserRole",
    "Vehicle",
    "VehicleType",
    "WeighingTicket",
    "normalize_plate_number",
    "sanitize_plate_number",
]

