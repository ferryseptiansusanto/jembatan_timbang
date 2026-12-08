"""Integration tests for the auth Logic layer against PostgreSQL (Task 0.2.1).

Covers the happy path (valid credentials + audit row), the edge cases (inactive
account, unknown id) and the negative cases (wrong password, empty selection) using
the isolated test database and the transactional ``db_session`` fixture.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core import permissions
from models import User, UserRole
from models.transaction import AuditLog
from modules.auth import auth_logic
from modules.auth.auth_logic import AuthLogic
from modules.auth.auth_state import AuthState

pytestmark = pytest.mark.integration

PASSWORD = "Rahasia#2026"
PIN = "123456"


def _add_user(
    session: Session,
    *,
    username: str,
    full_name: str,
    role: UserRole = UserRole.OPERATOR,
    is_active: bool = True,
) -> User:
    user = User(
        username=username,
        full_name=full_name,
        role=role,
        is_active=is_active,
    )
    user.set_password(PASSWORD)
    user.set_pin(PIN)
    session.add(user)
    return user


def _audit_count(session: Session, action: str | None = None) -> int:
    statement = select(func.count()).select_from(AuditLog)
    if action is not None:
        statement = statement.where(AuditLog.action == action)
    return int(session.scalar(statement) or 0)


def test_load_operator_options_returns_active_users_ordered_by_name(
    db_session: Session, fast_hashing: int
) -> None:
    _add_user(
        db_session,
        username="op_b",
        full_name="Budi Operator",
        role=UserRole.OPERATOR,
    )
    _add_user(
        db_session,
        username="admin",
        full_name="Ani Admin",
        role=UserRole.ADMIN,
    )
    _add_user(
        db_session,
        username="nonaktif",
        full_name="Aaa Nonaktif",
        is_active=False,
    )
    db_session.flush()
    state = AuthState()

    options = AuthLogic(state, db_session).load_operator_options()

    assert [option.full_name for option in options] == [
        "Ani Admin",
        "Budi Operator",
    ]
    assert [option.username for option in state.operator_options] == [
        "admin",
        "op_b",
    ]
    assert options[0].role == permissions.ROLE_ADMIN


def test_authenticate_with_valid_credentials_records_the_audit_trail(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(
        db_session, username="admin", full_name="Ani Admin", role=UserRole.ADMIN
    )
    db_session.flush()

    account = AuthLogic(AuthState(), db_session).authenticate(user.id, PASSWORD)

    assert account.user_id == user.id
    assert account.full_name == "Ani Admin"
    assert account.role == permissions.ROLE_ADMIN
    assert _audit_count(db_session, auth_logic.ACTION_LOGIN) == 1
    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.action == auth_logic.ACTION_LOGIN)
    ).one()
    assert audit.user_id == user.id
    assert audit.target_table == auth_logic.AUDIT_TARGET_TABLE
    assert audit.details is not None
    assert "Login sebagai Administrator" in audit.details


def test_authenticate_with_wrong_password_writes_no_audit_row(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(db_session, username="op1", full_name="Operator Satu")
    db_session.flush()

    with pytest.raises(ValueError, match="Password salah"):
        AuthLogic(AuthState(), db_session).authenticate(user.id, "Salah#12345")

    assert _audit_count(db_session) == 0


def test_authenticate_with_inactive_account_is_rejected(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(
        db_session,
        username="nonaktif",
        full_name="Non Aktif",
        is_active=False,
    )
    db_session.flush()

    with pytest.raises(ValueError, match="tidak aktif"):
        AuthLogic(AuthState(), db_session).authenticate(user.id, PASSWORD)

    assert _audit_count(db_session) == 0


def test_authenticate_with_unknown_id_is_rejected(
    db_session: Session, fast_hashing: int
) -> None:
    with pytest.raises(ValueError, match="tidak ditemukan"):
        AuthLogic(AuthState(), db_session).authenticate(999_999, PASSWORD)


@pytest.mark.parametrize(
    ("operator_id", "password", "message"),
    [
        (None, PASSWORD, "Pilih operator"),
        (1, None, "Password wajib diisi"),
        (1, "   ", "Password wajib diisi"),
    ],
)
def test_authenticate_validates_before_querying_the_database(
    db_session: Session,
    fast_hashing: int,
    operator_id: int | None,
    password: str | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        AuthLogic(AuthState(), db_session).authenticate(operator_id, password)


def test_record_lock_and_logout_persist_audit_rows(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(db_session, username="op1", full_name="Operator Satu")
    db_session.flush()
    logic = AuthLogic(AuthState(), db_session)

    logic.record_lock(user.id)
    logic.record_logout(user.id)

    actions = db_session.scalars(
        select(AuditLog.action).order_by(AuditLog.id)
    ).all()
    assert list(actions) == [
        auth_logic.ACTION_LOCK_SCREEN,
        auth_logic.ACTION_LOGOUT,
    ]
    assert _audit_count(db_session) == 2


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (permissions.ROLE_ADMIN, True),
        (permissions.ROLE_SUPERVISOR, True),
        (permissions.ROLE_OPERATOR, False),
    ],
)
def test_role_can_access_settings(role: str, allowed: bool) -> None:
    logic = AuthLogic()

    assert logic.role_can_access_settings(role) is allowed


def test_password_hash_is_never_exposed_by_the_option(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(db_session, username="op1", full_name="Operator Satu")
    db_session.flush()

    account = AuthLogic(AuthState(), db_session).authenticate(user.id, PASSWORD)

    assert not hasattr(account, "password_hash")
    assert PASSWORD not in repr(account)

