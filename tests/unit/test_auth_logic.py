"""Unit tests for ``modules.auth.auth_logic`` (Task 0.2.1).

The Logic layer is exercised without a database: fake sessions/users verify the
validation order, the audit trail, and the friendly Indonesian error messages.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from core import permissions
from core.exceptions import DatabaseError
from models import UserRole
from models.transaction import AuditLog
from modules.auth import auth_logic
from modules.auth.auth_logic import AuthLogic, to_operator_option
from modules.auth.auth_state import AuthState

PASSWORD = "Rahasia#2026"


class ExplodingSession:
    """Session double that fails when it is touched at all."""

    def get(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Session tidak boleh dipakai sebelum validasi selesai.")

    def scalars(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Session tidak boleh dipakai sebelum validasi selesai.")


class FakeUser:
    """Minimal stand-in for :class:`models.auth.User`."""

    def __init__(
        self,
        user_id: int,
        username: str,
        full_name: str,
        role: UserRole = UserRole.OPERATOR,
        *,
        is_active: bool = True,
        password: str = PASSWORD,
    ) -> None:
        self.id = user_id
        self.username = username
        self.full_name = full_name
        self.role = role
        self.is_active = is_active
        self._password = password

    def verify_password(self, raw_password: str | None) -> bool:
        return raw_password == self._password


class FakeSession:
    """Session double recording added rows, commits, and rollbacks."""

    def __init__(
        self,
        users: list[FakeUser] | None = None,
        *,
        fail_on_flush: bool = False,
    ) -> None:
        self.users = list(users or [])
        self.added: list[Any] = []
        self.statements: list[Any] = []
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0
        self._fail_on_flush = fail_on_flush

    def get(self, model: Any, identifier: int) -> FakeUser | None:
        for user in self.users:
            if user.id == identifier:
                return user
        return None

    def scalars(self, statement: Any) -> list[FakeUser]:
        self.statements.append(statement)
        return list(self.users)

    def add(self, instance: Any) -> None:
        self.added.append(instance)

    def flush(self) -> None:
        self.flushes += 1
        if self._fail_on_flush:
            raise IntegrityError("INSERT audit_logs", {}, Exception("boom"))

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


def _logic(state: AuthState | None = None, session: Any = None) -> AuthLogic:
    return AuthLogic(state, session)


def test_to_operator_option_maps_enum_role() -> None:
    option = to_operator_option(
        FakeUser(7, "admin", "Ferry", UserRole.ADMIN)  # type: ignore[arg-type]
    )

    assert option.user_id == 7
    assert option.username == "admin"
    assert option.full_name == "Ferry"
    assert option.role == "ADMIN"


def test_to_operator_option_accepts_plain_string_role() -> None:
    user = FakeUser(8, "op", "Operator", UserRole.OPERATOR)
    user.role = "SUPERVISOR"  # type: ignore[assignment]

    option = to_operator_option(user)  # type: ignore[arg-type]

    assert option.role == "SUPERVISOR"


def test_authenticate_without_operator_fails_before_touching_the_session() -> None:
    with pytest.raises(ValueError, match="Pilih operator"):
        _logic(AuthState(), ExplodingSession()).authenticate(None, PASSWORD)


@pytest.mark.parametrize("password", [None, "", "   "])
def test_authenticate_without_password_fails_before_the_session(
    password: str | None,
) -> None:
    with pytest.raises(ValueError, match="Password wajib diisi"):
        _logic(AuthState(), ExplodingSession()).authenticate(1, password)


def test_authenticate_with_unknown_operator() -> None:
    with pytest.raises(ValueError, match="tidak ditemukan"):
        _logic(AuthState(), FakeSession()).authenticate(99, PASSWORD)


def test_authenticate_rejects_an_inactive_account() -> None:
    inactive = FakeUser(2, "nonaktif", "Non Aktif", is_active=False)

    with pytest.raises(ValueError, match="tidak aktif"):
        _logic(AuthState(), FakeSession([inactive])).authenticate(2, PASSWORD)


def test_authenticate_rejects_a_wrong_password() -> None:
    session = FakeSession([FakeUser(1, "admin", "Ferry", UserRole.ADMIN)])

    with pytest.raises(ValueError, match="Password salah"):
        _logic(AuthState(), session).authenticate(1, "PasswordLain#1")

    assert session.added == []
    assert session.commits == 0


def test_authenticate_returns_the_account_and_writes_the_audit_trail() -> None:
    state = AuthState()
    session = FakeSession([FakeUser(1, "admin", "Ferry", UserRole.ADMIN)])

    account = _logic(state, session).authenticate(1, PASSWORD)

    assert account.username == "admin"
    assert account.role == "ADMIN"
    assert session.commits == 1
    assert len(session.added) == 1
    audit = session.added[0]
    assert isinstance(audit, AuditLog)
    assert audit.action == auth_logic.ACTION_LOGIN
    assert audit.target_table == auth_logic.AUDIT_TARGET_TABLE
    assert audit.user_id == 1
    assert state.error_message == ""


def test_authenticate_trims_surrounding_spaces() -> None:
    session = FakeSession([FakeUser(1, "admin", "Ferry")])

    account = _logic(AuthState(), session).authenticate(1, f"  {PASSWORD}  ")

    assert account.user_id == 1


def test_load_operator_options_sets_the_state_and_orders_by_name() -> None:
    state = AuthState()
    session = FakeSession(
        [
            FakeUser(2, "op1", "Operator Satu"),
            FakeUser(1, "admin", "Ferry", UserRole.ADMIN),
        ]
    )

    options = _logic(state, session).load_operator_options()

    assert [option.username for option in options] == ["op1", "admin"]
    assert [option.username for option in state.operator_options] == [
        "op1",
        "admin",
    ]
    statement = str(session.statements[0])
    assert "users.is_active" in statement
    assert "ORDER BY users.full_name" in statement


def test_load_operator_options_without_state() -> None:
    session = FakeSession([FakeUser(1, "admin", "Ferry")])

    options = _logic(None, session).load_operator_options()

    assert len(options) == 1


def test_load_operator_options_translates_database_failures() -> None:
    class BrokenSession(FakeSession):
        def scalars(self, statement: Any) -> Any:
            raise SQLAlchemyError("server tidak dapat dihubungi")

    with pytest.raises(DatabaseError):
        _logic(AuthState(), BrokenSession()).load_operator_options()


def test_record_lock_and_logout_use_their_action_codes() -> None:
    state = AuthState()
    session = FakeSession()

    logic = _logic(state, session)
    logic.record_lock(5)
    logic.record_logout(5)

    assert [audit.action for audit in session.added] == [
        auth_logic.ACTION_LOCK_SCREEN,
        auth_logic.ACTION_LOGOUT,
    ]
    assert session.commits == 2


def test_audit_failure_does_not_raise_and_clears_messages() -> None:
    state = AuthState()
    state.error_message = "pesan lama"
    session = FakeSession(fail_on_flush=True)

    _logic(state, session).record_lock(3)

    assert session.rollbacks == 1
    assert state.error_message == ""


def test_role_can_access_settings_delegates_to_permissions() -> None:
    logic = _logic()

    assert logic.role_can_access_settings(permissions.ROLE_ADMIN) is True
    assert logic.role_can_access_settings(permissions.ROLE_SUPERVISOR) is True
    assert logic.role_can_access_settings(permissions.ROLE_OPERATOR) is False
    assert logic.role_can_access_settings(None) is False


def test_logic_layer_never_imports_flet() -> None:
    from pathlib import Path

    source = Path(auth_logic.__file__).read_text(encoding="utf-8")

    assert "import flet" not in source

