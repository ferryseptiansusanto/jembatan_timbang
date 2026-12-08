"""Business rules of the authentication module.

The Logic layer is 100% headless: it imports ``sqlalchemy`` and the ``models`` but
never ``flet``, so every rule below can be tested with ``pytest`` without starting
a GUI window (``.cline/rules/02-architecture-mvvc.md``).
"""

from __future__ import annotations

import logging
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from core import permissions
from core.base_logic import BaseLogic
from models.auth import User, UserRole
from models.transaction import AuditLog
from modules.auth.auth_state import AuthState, OperatorOption

logger = logging.getLogger(__name__)

__all__ = [
    "ACTION_LOCK_SCREEN",
    "ACTION_LOGIN",
    "ACTION_LOGOUT",
    "AuthLogic",
    "to_operator_option",
]

ACTION_LOGIN: Final = "LOGIN"
ACTION_LOGOUT: Final = "LOGOUT"
ACTION_LOCK_SCREEN: Final = "LOCK_SCREEN"
AUDIT_TARGET_TABLE: Final = "users"

ERROR_NO_OPERATOR: Final = "Pilih operator terlebih dahulu."
ERROR_EMPTY_PASSWORD: Final = "Password wajib diisi."
ERROR_UNKNOWN_OPERATOR: Final = (
    "Operator tidak ditemukan. Muat ulang daftar operator lalu coba lagi."
)
ERROR_INACTIVE_ACCOUNT: Final = (
    "Akun operator tidak aktif. Hubungi Admin atau Supervisor."
)
ERROR_WRONG_PASSWORD: Final = "Password salah. Silakan coba lagi."


def to_operator_option(user: User) -> OperatorOption:
    """Map a :class:`models.auth.User` onto the pure :class:`OperatorOption`."""
    role = user.role.value if isinstance(user.role, UserRole) else str(user.role)
    return OperatorOption(
        user_id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=role,
    )


class AuthLogic(BaseLogic):
    """Validates credentials and records the authentication audit trail."""

    def __init__(
        self,
        state: AuthState | None = None,
        session: Session | None = None,
    ) -> None:
        super().__init__(state, session)

    # ------------------------------------------------------------------
    # Operator directory
    # ------------------------------------------------------------------
    def load_operator_options(self) -> list[OperatorOption]:
        """Return the active operators sorted by name for the quick picker."""
        options = self._read(self._select_active_operators)
        if isinstance(self.state, AuthState):
            self.state.set_operator_options(options)
        return options

    @staticmethod
    def _select_active_operators(session: Session) -> list[OperatorOption]:
        """Query the active accounts and map them onto plain dataclasses."""
        statement = (
            select(User)
            .where(User.is_active.is_(True))
            .order_by(User.full_name.asc(), User.username.asc())
        )
        return [to_operator_option(user) for user in session.scalars(statement)]

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------
    def authenticate(
        self,
        operator_id: int | None,
        password: str | None,
    ) -> OperatorOption:
        """Validate the credentials and return the authenticated operator.

        Raises ``ValueError`` with an Indonesian message when the selection or the
        password is invalid; the Coordinator turns that message into
        ``state.error_message``.
        """
        if operator_id is None:
            raise ValueError(ERROR_NO_OPERATOR)
        secret = (password or "").strip()
        if not secret:
            raise ValueError(ERROR_EMPTY_PASSWORD)

        user = self._read(lambda session: session.get(User, operator_id))
        if user is None:
            raise ValueError(ERROR_UNKNOWN_OPERATOR)
        if not user.is_active:
            raise ValueError(ERROR_INACTIVE_ACCOUNT)
        if not user.verify_password(secret):
            logger.warning(
                "Percobaan login gagal untuk operator id=%s", operator_id
            )
            raise ValueError(ERROR_WRONG_PASSWORD)

        account = to_operator_option(user)
        self._record_event(
            account.user_id,
            ACTION_LOGIN,
            f"Login sebagai {account.role_label} melalui layar login.",
        )
        return account

    # ------------------------------------------------------------------
    # Audit trail
    # ------------------------------------------------------------------
    def record_lock(self, user_id: int | None) -> None:
        """Record that the operator locked the screen for a shift change."""
        self._record_event(
            user_id,
            ACTION_LOCK_SCREEN,
            "Layar dikunci untuk ganti operator.",
        )

    def record_logout(self, user_id: int | None) -> None:
        """Record that the operator signed out of the application."""
        self._record_event(
            user_id,
            ACTION_LOGOUT,
            "Operator keluar dari aplikasi.",
        )

    def _record_event(
        self,
        user_id: int | None,
        action: str,
        details: str,
    ) -> None:
        """Write an audit row without ever blocking the login itself."""
        result = self._mutate(
            lambda session: self._insert_audit(session, user_id, action, details)
        )
        if result is None:
            logger.warning(
                "Audit log '%s' gagal disimpan (user_id=%s).", action, user_id
            )
            self._clear_messages()

    @staticmethod
    def _insert_audit(
        session: Session,
        user_id: int | None,
        action: str,
        details: str,
    ) -> bool:
        """Insert one :class:`models.transaction.AuditLog` row."""
        entry = AuditLog(
            user_id=user_id,
            action=action,
            target_table=AUDIT_TARGET_TABLE,
            target_id=user_id,
            details=details,
        )
        session.add(entry)
        session.flush()
        return True

    # ------------------------------------------------------------------
    # Menu authorisation
    # ------------------------------------------------------------------
    def role_can_access_settings(self, role: str | None) -> bool:
        """Return ``True`` when ``role`` may open the Settings menu."""
        return permissions.can_access_settings(role)

