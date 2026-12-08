"""User account model and the role enumeration used for authorisation.

Passwords and PINs are stored exclusively as PBKDF2-HMAC-SHA256 digests produced
by :mod:`core.security`; the plain text values never touch the database.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from sqlalchemy import Boolean, Enum, String, true
from sqlalchemy.orm import Mapped, mapped_column

from core.security import (
    hash_password,
    hash_pin,
    verify_password,
    verify_pin,
)
from models.base import AuditMixin, Base

__all__ = ["User", "UserRole"]

HASH_LENGTH: Final = 255


def _role_values(role: type[StrEnum]) -> list[str]:
    """Return the database values of ``role`` so ``ADMIN`` is stored as text."""
    return [member.value for member in role]


class UserRole(StrEnum):
    """Authorisation roles described in ``20-1-app-blueprint.md``."""

    ADMIN = "ADMIN"
    SUPERVISOR = "SUPERVISOR"
    OPERATOR = "OPERATOR"


class User(AuditMixin, Base):
    """Operator, supervisor, or administrator account."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        unique=True,
        comment="Nama pengguna unik untuk login.",
    )
    full_name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        comment="Nama lengkap yang tampil pada UI dan struk.",
    )
    password_hash: Mapped[str] = mapped_column(
        String(HASH_LENGTH),
        nullable=False,
        comment="Digest PBKDF2 password; teks polos tidak pernah disimpan.",
    )
    pin_hash: Mapped[str] = mapped_column(
        String(HASH_LENGTH),
        nullable=False,
        comment="Digest PBKDF2 PIN otorisasi supervisor.",
    )
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            native_enum=False,
            length=20,
            create_constraint=True,
            validate_strings=True,
            values_callable=_role_values,
        ),
        nullable=False,
        default=UserRole.OPERATOR,
        server_default=UserRole.OPERATOR.value,
        index=True,
        comment="Peran pengguna: ADMIN, SUPERVISOR, atau OPERATOR.",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
        comment="False menonaktifkan akun tanpa menghapus riwayatnya.",
    )

    # ------------------------------------------------------------------
    # Credential helpers
    # ------------------------------------------------------------------
    def set_password(self, raw_password: str) -> None:
        """Validate and store a new password digest."""
        self.password_hash = hash_password(raw_password)

    def verify_password(self, raw_password: str | None) -> bool:
        """Return ``True`` when ``raw_password`` matches the stored digest."""
        return verify_password(raw_password, self.password_hash)

    def set_pin(self, raw_pin: str) -> None:
        """Validate and store a new PIN digest."""
        self.pin_hash = hash_pin(raw_pin)

    def verify_pin(self, raw_pin: str | None) -> bool:
        """Return ``True`` when ``raw_pin`` matches the stored digest."""
        return verify_pin(raw_pin, self.pin_hash)

    # ------------------------------------------------------------------
    # Convenience role checks (used by the Coordinator layer)
    # ------------------------------------------------------------------
    @property
    def is_admin(self) -> bool:
        """``True`` for the ``ADMIN`` role."""
        return self.role == UserRole.ADMIN

    @property
    def is_supervisor(self) -> bool:
        """``True`` for the ``SUPERVISOR`` role."""
        return self.role == UserRole.SUPERVISOR

    @property
    def is_operator(self) -> bool:
        """``True`` for the ``OPERATOR`` role."""
        return self.role == UserRole.OPERATOR

    @property
    def can_authorise_override(self) -> bool:
        """Supervisors and admins may approve void/override actions."""
        return self.role in (UserRole.ADMIN, UserRole.SUPERVISOR)

    def __repr__(self) -> str:
        return f"User(id={self.id!r}, username={self.username!r}, role={self.role!r})"
