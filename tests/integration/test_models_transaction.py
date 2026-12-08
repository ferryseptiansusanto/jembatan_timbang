"""Integration tests for the ``audit_logs`` table (Task 0.1.2).

The audit trail must survive account deletion (``ondelete="SET NULL"``), accept
optional target information, and reject rows that point at a non existent user.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import AuditLog, User, UserRole

pytestmark = pytest.mark.integration


def _add_user(db_session: Session, username: str = "admin1") -> User:
    user = User(username=username, full_name="Admin Satu", role=UserRole.ADMIN)
    user.set_password("Rahasia#2026")
    user.set_pin("123456")
    db_session.add(user)
    db_session.flush()
    return user


def test_audit_log_is_persisted_with_actor(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(db_session)
    entry = AuditLog(
        user_id=user.id,
        action="VOID_TICKET",
        target_table="weighing_tickets",
        target_id=42,
        details="Tiket dibatalkan karena salah input material.",
    )
    db_session.add(entry)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(AuditLog)).one()

    assert stored.id is not None
    assert stored.action == "VOID_TICKET"
    assert stored.target_table == "weighing_tickets"
    assert stored.target_id == 42
    assert stored.user_id == user.id
    assert stored.created_at.tzinfo is not None
    assert stored.user is not None
    assert stored.user.username == "admin1"


def test_optional_columns_accept_null(db_session: Session) -> None:
    entry = AuditLog(action="APP_START")
    db_session.add(entry)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(AuditLog)).one()

    assert stored.user_id is None
    assert stored.user is None
    assert stored.target_table is None
    assert stored.target_id is None
    assert stored.details is None


def test_details_accept_long_text(db_session: Session) -> None:
    long_details = "Perubahan konfigurasi: " + ("x" * 500)
    entry = AuditLog(action="UPDATE_SETTINGS", details=long_details)
    db_session.add(entry)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(AuditLog.details)).one()

    assert stored == long_details


def test_deleting_the_user_keeps_the_audit_row(
    db_session: Session, fast_hashing: int
) -> None:
    user = _add_user(db_session)
    db_session.add(AuditLog(user_id=user.id, action="LOGIN"))
    db_session.flush()

    db_session.delete(user)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(select(AuditLog)).one()

    assert stored.user_id is None
    assert stored.user is None
    assert stored.action == "LOGIN"


def test_unknown_user_reference_is_rejected(db_session: Session) -> None:
    db_session.add(AuditLog(user_id=999_999, action="LOGIN"))

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "fk_audit_logs_user_id_users" in str(excinfo.value)
    db_session.rollback()


def test_action_is_required(db_session: Session) -> None:
    db_session.add(AuditLog(action=None))  # type: ignore[arg-type]

    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_audit_trail_keeps_every_row(db_session: Session) -> None:
    for action in ("LOGIN", "LOGOUT", "PRINT_TICKET"):
        db_session.add(AuditLog(action=action))
    db_session.flush()

    total = db_session.scalar(select(func.count()).select_from(AuditLog))

    assert total == 3


def test_repr_mentions_action_and_target() -> None:
    entry = AuditLog(id=1, action="PRINT_TICKET", target_table="weighing_tickets")

    assert "action='PRINT_TICKET'" in repr(entry)
    assert "target_table='weighing_tickets'" in repr(entry)
