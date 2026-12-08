"""Integration tests for the ``users`` table (Task 0.1.2).

Covers the happy path (role round trip), edge cases (inactive account, minimum
password length) and negative cases (duplicate username, invalid role rejected by
the ``CHECK`` constraint) against the isolated test database.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import User, UserRole

pytestmark = pytest.mark.integration

PASSWORD = "Rahasia#2026"
PIN = "123456"


def _add_user(
    session: Session,
    *,
    username: str = "operator1",
    role: UserRole = UserRole.OPERATOR,
    is_active: bool = True,
) -> User:
    user = User(
        username=username,
        full_name="Operator Satu",
        role=role,
        is_active=is_active,
    )
    user.set_password(PASSWORD)
    user.set_pin(PIN)
    session.add(user)
    return user


def test_user_round_trip_with_hashed_credentials(
    db_session: Session, fast_hashing: int
) -> None:
    _add_user(db_session)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(
        select(User).where(User.username == "operator1")
    ).one()

    assert stored.id is not None
    assert stored.role == UserRole.OPERATOR
    assert stored.is_active is True
    assert stored.password_hash.startswith("pbkdf2_sha256$")
    assert stored.pin_hash.startswith("pbkdf2_sha256$")
    assert PASSWORD not in stored.password_hash
    assert PIN not in stored.pin_hash
    assert stored.verify_password(PASSWORD) is True
    assert stored.verify_pin(PIN) is True
    assert stored.created_at is not None
    assert stored.created_at.tzinfo is not None


@pytest.mark.parametrize("role", list(UserRole))
def test_every_role_round_trips_through_the_database(
    db_session: Session, fast_hashing: int, role: UserRole
) -> None:
    _add_user(db_session, username=f"user_{role.value.lower()}", role=role)
    db_session.flush()
    db_session.expire_all()

    stored = db_session.scalars(
        select(User).where(User.username == f"user_{role.value.lower()}")
    ).one()

    assert stored.role is role
    assert stored.is_admin is (role is UserRole.ADMIN)
    assert stored.can_authorise_override is (role is not UserRole.OPERATOR)


def test_server_default_sets_operator_role_and_active_flag(
    db_session: Session, fast_hashing: int
) -> None:
    db_session.execute(
        text(
            "INSERT INTO users (username, full_name, password_hash, pin_hash) "
            "VALUES ('tanpa_peran', 'Tanpa Peran', 'x', 'y')"
        )
    )

    row = db_session.execute(
        text("SELECT role, is_active FROM users WHERE username = 'tanpa_peran'")
    ).one()

    assert row.role == "OPERATOR"
    assert row.is_active is True


def test_inactive_user_is_still_persisted(
    db_session: Session, fast_hashing: int
) -> None:
    _add_user(db_session, username="nonaktif", is_active=False)
    db_session.flush()

    stored = db_session.scalars(
        select(User.is_active).where(User.username == "nonaktif")
    ).one()

    assert stored is False


def test_duplicate_username_violates_unique_constraint(
    db_session: Session, fast_hashing: int
) -> None:
    _add_user(db_session, username="operator1")
    db_session.flush()
    _add_user(db_session, username="operator1")

    with pytest.raises(IntegrityError) as excinfo:
        db_session.flush()

    assert "uq_users_username" in str(excinfo.value)
    db_session.rollback()


def test_unknown_role_is_rejected_by_check_constraint(
    db_session: Session, fast_hashing: int
) -> None:
    _add_user(db_session, username="operator1")
    db_session.flush()

    with pytest.raises(IntegrityError) as excinfo:
        db_session.execute(
            text("UPDATE users SET role = 'SUPERADMIN' WHERE username = 'operator1'")
        )

    assert "ck_users_user_role" in str(excinfo.value)
    db_session.rollback()


def test_null_username_is_rejected(db_session: Session, fast_hashing: int) -> None:
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO users (username, full_name, password_hash, pin_hash) "
                "VALUES (NULL, 'Tanpa Nama', 'x', 'y')"
            )
        )
    db_session.rollback()


def test_short_password_is_rejected_before_touching_the_database(
    db_session: Session, fast_hashing: int
) -> None:
    user = User(username="pendek", full_name="Password Pendek")

    with pytest.raises(ValueError, match="minimal 8 karakter"):
        user.set_password("pendek")

    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_invalid_pin_is_rejected_before_touching_the_database(
    db_session: Session, fast_hashing: int
) -> None:
    user = User(username="pin_salah", full_name="PIN Salah")

    with pytest.raises(ValueError, match="angka"):
        user.set_pin("12ab")

    assert db_session.scalar(select(func.count()).select_from(User)) == 0
