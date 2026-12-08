"""Declarative base and shared column mixins for every weighbridge table.

``Base`` carries an explicit constraint naming convention so Alembic generates
stable, reviewable constraint names (``pk_users``, ``fk_audit_logs_user_id_users``,
``ck_users_user_role``) instead of PostgreSQL defaults.

``AuditMixin`` adds the ``created_at`` / ``updated_at`` pair required by
``.cline/rules/04-sqlalchemy-core.md`` on every business table.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

__all__ = ["Base", "AuditMixin", "NAMING_CONVENTION"]

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base shared by every SQLAlchemy 2.0 model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class AuditMixin:
    """Timestamp columns stored as ``TIMESTAMPTZ`` for multi client consistency."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Waktu data dibuat (zona waktu server).",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        comment="Waktu data terakhir diubah (zona waktu server).",
    )
