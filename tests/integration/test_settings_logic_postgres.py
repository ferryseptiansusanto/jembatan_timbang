"""Integration tests for ``modules.settings.settings_logic`` on PostgreSQL (T1.2.1).

These cases run against the isolated test database of ``tests/conftest.py`` (one
transaction per test, rolled back afterwards) so the ``scale_configs`` upsert, the
audit trail, the JSON backup, and the password change are verified on the real
``psycopg`` backend described by ``05-2-db-postgresql.md``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.auth import User, UserRole
from models.master import ScaleConfig
from models.transaction import AuditLog
from modules.settings.settings_logic import (
    ACTION_CHANGE_PASSWORD,
    ACTION_EXPORT_BACKUP,
    ACTION_UPDATE_SETTINGS,
    SettingsLogic,
)
from modules.settings.settings_state import FIELD_COM_PORT, SettingsState
from tests.fakes import SETTINGS_FORM

PASSWORD = "Rahasia#2026"
NEW_PASSWORD = "Rahasia#2027"


@pytest.fixture
def settings_state() -> SettingsState:
    """State pre-filled with the default weighbridge parameters."""
    state = SettingsState()
    state.load_values(dict(SETTINGS_FORM))
    return state


@pytest.fixture
def settings_logic(
    settings_state: SettingsState,
    db_session: Session,
) -> SettingsLogic:
    """Settings Logic bound to the isolated PostgreSQL transaction."""
    return SettingsLogic(settings_state, session=db_session)


@pytest.fixture
def admin_user(db_session: Session, fast_hashing: int) -> Iterator[User]:
    """Active administrator account used as the audit actor."""
    account = User(
        username=f"settings-admin-{fast_hashing}",
        full_name="Administrator Pengujian",
        role=UserRole.ADMIN,
        is_active=True,
    )
    account.set_password(PASSWORD)
    account.set_pin("123456")
    db_session.add(account)
    db_session.flush()
    yield account


def test_save_settings_persists_the_row_and_the_audit(
    settings_logic: SettingsLogic,
    settings_state: SettingsState,
    db_session: Session,
    admin_user: User,
) -> None:
    assert settings_logic.save_settings(user_id=admin_user.id) is True

    config = db_session.scalars(
        select(ScaleConfig).where(ScaleConfig.id == settings_state.scale_config_id)
    ).one()
    assert config.com_port == "COM3"
    assert config.baudrate == 9600
    assert str(config.loadcell_capacity_kg) == "50000.00"
    logs = db_session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_UPDATE_SETTINGS)
    ).all()
    assert [log.user_id for log in logs] == [admin_user.id]


def test_save_settings_rejects_an_unknown_audit_user(
    settings_logic: SettingsLogic,
    settings_state: SettingsState,
) -> None:
    assert settings_logic.save_settings(user_id=2_000_000_000) is False

    assert settings_state.success_message == ""
    assert "Data gagal disimpan" in settings_state.error_message


def test_load_config_round_trips_the_saved_values(
    settings_logic: SettingsLogic,
    settings_state: SettingsState,
    admin_user: User,
) -> None:
    settings_state.set_input(FIELD_COM_PORT, "com8")
    settings_logic.save_settings(user_id=admin_user.id)

    settings_state.load_values({})
    loaded = settings_logic.load_config()

    assert loaded is not None
    assert settings_state.com_port == "COM8"
    assert settings_state.baudrate == "9600"
    assert settings_state.valid_threshold_kg is not None


def test_export_backup_writes_a_readable_snapshot(
    settings_logic: SettingsLogic,
    db_session: Session,
    admin_user: User,
    tmp_path: Path,
) -> None:
    settings_logic.save_settings(user_id=admin_user.id)

    result = settings_logic.export_backup(tmp_path, user_id=admin_user.id)

    payload = json.loads(result.path.read_text(encoding="utf-8"))
    usernames = [row["username"] for row in payload["tables"]["users"]]
    assert admin_user.username in usernames
    assert payload["tables"]["scale_configs"][0]["com_port"] == "COM3"
    logs = db_session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_EXPORT_BACKUP)
    ).all()
    assert len(logs) == 1


def test_change_password_round_trip(
    settings_logic: SettingsLogic,
    settings_state: SettingsState,
    db_session: Session,
    admin_user: User,
) -> None:
    assert settings_logic.change_password(
        admin_user.id, PASSWORD, NEW_PASSWORD, NEW_PASSWORD
    )

    db_session.refresh(admin_user)
    assert admin_user.verify_password(NEW_PASSWORD) is True
    assert settings_state.password_success_message == "Password berhasil diganti."
    logs = db_session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_CHANGE_PASSWORD)
    ).all()
    assert logs and logs[0].target_table == "users"
