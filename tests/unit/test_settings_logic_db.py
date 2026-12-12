"""Unit tests for the database behaviour of ``SettingsLogic`` (Task T1.2.1).

An isolated in-memory SQLite database (``StaticPool`` plus ``PRAGMA
foreign_keys=ON``) keeps these cases fast and independent of the PostgreSQL test
server; ``06-testing-pytest.md`` allows ``Base.metadata.create_all()`` inside a
test fixture only. They cover the ``scale_configs`` upsert, the audit trail, the
JSON backup export, and the password change rules.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from core import base_logic, security
from core.exceptions import BackupError, DatabaseError
from models.auth import User, UserRole
from models.base import Base
from models.master import Camera, CameraRole, CameraTrigger, ScaleConfig
from models.transaction import AuditLog
from modules.settings.settings_logic import (
    ACTION_CHANGE_PASSWORD,
    ACTION_DELETE_CAMERA,
    ACTION_EXPORT_BACKUP,
    ACTION_SAVE_CAMERA,
    ACTION_UPDATE_SETTINGS,
    AUDIT_TARGET_CAMERA,
    ERROR_CAMERA_CODE_TAKEN,
    ERROR_CAMERA_NOT_FOUND,
    ERROR_CAMERA_ROLE_INVALID,
    ERROR_CAMERA_ROLE_TAKEN,
    ERROR_CAMERA_SOURCE_REQUIRED,
    SUCCESS_CAMERA_DELETED,
    SUCCESS_CAMERA_SAVED,
    ScaleConnection,
    SettingsLogic,
)
from modules.settings.settings_state import (
    CAMERA_ROLE_DO,
    CAMERA_ROLE_LOAD,
    CAMERA_ROLE_PLATE,
    CAMERA_TRIGGER_BOTH,
    FIELD_CAMERA_CODE,
    FIELD_CAMERA_ENABLED,
    FIELD_CAMERA_NAME,
    FIELD_CAMERA_ROLE,
    FIELD_CAMERA_SOURCE,
    FIELD_CAMERA_TIMEOUT,
    FIELD_CAMERA_TRIGGER,
    FIELD_COM_PORT,
    FIELD_DATA_BITS,
    FIELD_FLOW_CONTROL,
    FIELD_LOADCELL_CAPACITY_KG,
    FIELD_PARITY,
    FIELD_STOP_BITS,
    SettingsState,
)
from tests.fakes import SETTINGS_FORM

FAST_ROUNDS = 1_000
PASSWORD = "Rahasia#2026"
NEW_PASSWORD = "Rahasia#2027"


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lower the PBKDF2 work factor so credential cases stay fast."""
    monkeypatch.setattr(security, "ITERATIONS", FAST_ROUNDS)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Isolated in-memory SQLite engine with every model table created."""
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, future=True
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Session bound to the isolated engine."""
    with Session(bind=engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def user(session: Session) -> User:
    """Active administrator account used as the audit actor."""
    account = User(
        username="admin",
        full_name="Administrator",
        role=UserRole.ADMIN,
        is_active=True,
    )
    account.set_password(PASSWORD)
    account.set_pin("123456")
    session.add(account)
    session.commit()
    return account


@pytest.fixture
def state() -> SettingsState:
    """State pre-filled with the default weighbridge parameters."""
    state = SettingsState()
    state.load_values(dict(SETTINGS_FORM))
    return state


@pytest.fixture
def logic(state: SettingsState, session: Session) -> SettingsLogic:
    """Settings Logic bound to the isolated session."""
    return SettingsLogic(state, session=session)


# ---------------------------------------------------------------------------
# Persistence of the scale configuration
# ---------------------------------------------------------------------------
def test_save_settings_creates_the_config_row(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    assert logic.save_settings(user_id=user.id) is True

    config = session.scalars(select(ScaleConfig)).one()
    assert config.com_port == "COM3"
    assert config.baudrate == 9600
    assert config.base_image_url == "D:/timbang/images"
    assert config.loadcell_count == 4
    assert Decimal(config.loadcell_capacity_kg) == Decimal("50000.00")
    assert Decimal(config.loadcell_error_percent) == Decimal("0.1000")
    assert Decimal(config.min_net_weight_kg) == Decimal("50.00")
    assert state.scale_config_id == config.id
    assert state.success_message.startswith("Pengaturan timbangan berhasil")
    assert state.error_message == ""
    assert state.margin_error_kg == Decimal("200.00")
    assert state.valid_threshold_kg == Decimal("250.00")


def test_save_settings_updates_the_existing_row(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    logic.save_settings(user_id=user.id)
    state.set_input(FIELD_COM_PORT, "com12")
    state.set_input(FIELD_LOADCELL_CAPACITY_KG, "60000")

    assert logic.save_settings(user_id=user.id) is True

    configs = session.scalars(select(ScaleConfig)).all()
    assert len(configs) == 1
    assert configs[0].com_port == "COM12"
    assert Decimal(configs[0].loadcell_capacity_kg) == Decimal("60000")


def test_save_settings_accepts_the_empty_image_folder(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    state.set_input("base_image_url", "   ")

    assert logic.save_settings(user_id=user.id) is True

    config = session.scalars(select(ScaleConfig)).one()
    assert config.base_image_url is None


def test_save_settings_writes_the_audit_entry(
    logic: SettingsLogic,
    session: Session,
    user: User,
) -> None:
    logic.save_settings(user_id=user.id)

    logs = session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_UPDATE_SETTINGS)
    ).all()
    assert len(logs) == 1
    assert logs[0].user_id == user.id
    assert logs[0].target_table == "scale_configs"
    assert "250.00 kg" in (logs[0].details or "")


def test_save_settings_rolls_back_on_foreign_key_violation(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    unknown_user_id = 999_999

    assert logic.save_settings(user_id=unknown_user_id) is False

    assert session.scalars(select(ScaleConfig)).all() == []
    assert state.error_message.startswith("Data gagal disimpan")
    assert state.success_message == ""


def test_load_config_reads_the_stored_row(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    config = ScaleConfig(
        com_port="COM5",
        baudrate=19200,
        base_image_url="//nas-timbang/foto",
        loadcell_count=6,
        loadcell_capacity_kg=Decimal("30000.00"),
        loadcell_error_percent=Decimal("0.2500"),
        min_net_weight_kg=Decimal("80.00"),
    )
    session.add(config)
    session.commit()

    loaded = logic.load_config()

    assert loaded is not None
    assert state.scale_config_id == config.id
    assert state.com_port == "COM5"
    assert state.baudrate == "19200"
    assert state.base_image_url == "//nas-timbang/foto"
    assert state.loadcell_count == "6"
    assert state.loadcell_capacity_kg == "30000.00"
    assert state.loadcell_error_percent == "0.2500"
    assert state.min_net_weight_kg == "80.00"
    assert state.valid_threshold_kg == Decimal("530.00")


def test_load_config_without_a_row_uses_the_defaults(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    assert logic.load_config() is None

    assert state.scale_config_id is None
    assert state.com_port == "COM1"
    assert state.loadcell_count == "4"
    assert state.has_thresholds is True


# ---------------------------------------------------------------------------
# File > Export Backup Data
# ---------------------------------------------------------------------------
def test_export_backup_writes_a_json_snapshot(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
    tmp_path: Path,
) -> None:
    logic.save_settings(user_id=user.id)

    result = logic.export_backup(tmp_path, user_id=user.id)

    assert result.path.is_file()
    assert result.path.parent == tmp_path
    assert result.path.name.startswith("backup-jembatan-timbang-")
    assert result.path.suffix == ".json"
    assert state.last_backup_name == result.file_name
    assert state.success_message.startswith("Backup data berhasil dibuat")
    payload = json.loads(result.path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["application"]
    assert payload["generated_at"]
    assert set(payload["tables"]) >= {"users", "scale_configs", "audit_logs"}
    assert payload["tables"]["users"][0]["username"] == "admin"
    assert payload["tables"]["users"][0]["password_hash"].startswith(
        "pbkdf2_sha256$"
    )
    assert isinstance(payload["tables"]["scale_configs"][0]["com_port"], str)
    assert result.table_counts["scale_configs"] == 1
    assert result.total_rows >= 3


def test_export_backup_records_the_audit_trail(
    logic: SettingsLogic,
    session: Session,
    user: User,
    tmp_path: Path,
) -> None:
    result = logic.export_backup(tmp_path, user_id=user.id)

    logs = session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_EXPORT_BACKUP)
    ).all()
    assert len(logs) == 1
    assert logs[0].user_id == user.id
    assert result.file_name in (logs[0].details or "")


def test_export_backup_uses_a_unique_file_name(
    logic: SettingsLogic,
    tmp_path: Path,
) -> None:
    first = logic.export_backup(tmp_path)
    second = logic.export_backup(tmp_path)

    assert first.path != second.path
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_unique_path_appends_a_counter(tmp_path: Path) -> None:
    moment = datetime(2026, 1, 1, 10, 10, 10)
    existing = tmp_path / "backup-jembatan-timbang-20260101-101010.json"
    existing.write_text("{}", encoding="utf-8")

    candidate = SettingsLogic._unique_path(tmp_path, moment)

    assert candidate.name == "backup-jembatan-timbang-20260101-101010-2.json"


def test_export_backup_reports_a_write_failure(
    logic: SettingsLogic,
    state: SettingsState,
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "bukan-folder"
    blocker.write_text("x", encoding="utf-8")

    with pytest.raises(BackupError):
        logic.export_backup(blocker)

    assert state.error_message.startswith("Gagal membuat berkas cadangan")
    assert state.success_message == ""


def test_export_backup_without_state_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        SettingsLogic().export_backup(tmp_path)


# ---------------------------------------------------------------------------
# File > Ganti Password
# ---------------------------------------------------------------------------
def test_change_password_stores_the_new_digest(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    previous_hash = user.password_hash

    changed = logic.change_password(
        user.id, PASSWORD, NEW_PASSWORD, NEW_PASSWORD
    )

    assert changed is True
    session.refresh(user)
    assert user.password_hash != previous_hash
    assert user.verify_password(NEW_PASSWORD) is True
    assert user.verify_password(PASSWORD) is False
    assert state.password_success_message == "Password berhasil diganti."
    assert state.password_error_message == ""
    assert state.has_password_secret is False


def test_change_password_writes_the_audit_entry(
    logic: SettingsLogic,
    session: Session,
    user: User,
) -> None:
    logic.change_password(user.id, PASSWORD, NEW_PASSWORD, NEW_PASSWORD)

    logs = session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_CHANGE_PASSWORD)
    ).all()
    assert len(logs) == 1
    assert logs[0].user_id == user.id
    assert logs[0].target_table == "users"


@pytest.mark.parametrize(
    ("current", "new", "confirm", "expected"),
    [
        ("", NEW_PASSWORD, NEW_PASSWORD, "Password lama wajib diisi."),
        (PASSWORD, "", "", "Password baru wajib diisi."),
        (PASSWORD, "pendek", "pendek", "minimal 8 karakter"),
        (PASSWORD, NEW_PASSWORD, "Rahasia#9999", "tidak sama"),
        (PASSWORD, PASSWORD, PASSWORD, "harus berbeda"),
    ],
)
def test_change_password_rejects_invalid_input(
    logic: SettingsLogic,
    state: SettingsState,
    user: User,
    current: str,
    new: str,
    confirm: str,
    expected: str,
) -> None:
    changed = logic.change_password(user.id, current, new, confirm)

    assert changed is False
    assert expected.lower() in state.password_error_message.lower()
    assert state.password_success_message == ""


def test_change_password_rejects_a_wrong_current_password(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    changed = logic.change_password(
        user.id, "Salah#12345", NEW_PASSWORD, NEW_PASSWORD
    )

    assert changed is False
    assert state.password_error_message == "Password lama salah."
    session.refresh(user)
    assert user.verify_password(PASSWORD) is True


def test_change_password_requires_a_session(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    changed = logic.change_password(
        None, PASSWORD, NEW_PASSWORD, NEW_PASSWORD
    )

    assert changed is False
    assert "login" in state.password_error_message.lower()


def test_change_password_rejects_an_unknown_account(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    changed = logic.change_password(
        999_999, PASSWORD, NEW_PASSWORD, NEW_PASSWORD
    )

    assert changed is False
    assert state.password_error_message == "Akun pengguna tidak ditemukan."


def test_change_password_rejects_an_inactive_account(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    user.is_active = False
    session.add(user)
    session.commit()

    changed = logic.change_password(
        user.id, PASSWORD, NEW_PASSWORD, NEW_PASSWORD
    )

    assert changed is False
    assert "tidak aktif" in state.password_error_message



# ---------------------------------------------------------------------------
# Reading the saved indicator connection (scale reader bootstrap)
# ---------------------------------------------------------------------------
def test_read_connection_returns_none_without_a_config_row(
    logic: SettingsLogic,
) -> None:
    assert logic.read_connection() is None


def test_read_connection_returns_the_saved_port(
    logic: SettingsLogic,
    user: User,
) -> None:
    assert logic.save_settings(user_id=user.id) is True

    connection = logic.read_connection()

    assert connection == ScaleConnection(
        com_port="COM3",
        baudrate=9600,
        data_bits=8,
        parity="N",
        stop_bits="1",
        flow_control="NONE",
    )


def test_read_connection_projects_the_7e1_frame(
    logic: SettingsLogic,
    state: SettingsState,
    user: User,
) -> None:
    """A legacy 7-E-1 indicator must survive the round trip to ``ScaleConnection``."""
    state.set_input(FIELD_DATA_BITS, "7")
    state.set_input(FIELD_PARITY, "e")
    state.set_input(FIELD_STOP_BITS, "1")
    state.set_input(FIELD_FLOW_CONTROL, "rtscts")
    assert logic.save_settings(user_id=user.id) is True

    connection = logic.read_connection()

    assert connection is not None
    assert connection.data_bits == 7
    assert connection.parity == "E"
    assert connection.stop_bits == "1"
    assert connection.flow_control == "RTSCTS"


def test_read_connection_translates_a_database_failure(
    state: SettingsState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_scope() -> Any:
        raise SQLAlchemyError("server mati")

    monkeypatch.setattr(base_logic, "session_scope", broken_scope)

    with pytest.raises(DatabaseError):
        SettingsLogic(state, session=None).read_connection()


# ---------------------------------------------------------------------------
# Role based cameras (Task 5.5.2)
# ---------------------------------------------------------------------------
def _fill_camera_form(
    state: SettingsState,
    *,
    code: str = "CAM-PLAT",
    name: str = "Kamera Nomor Polisi",
    role: str = CAMERA_ROLE_PLATE,
    trigger: str = CAMERA_TRIGGER_BOTH,
    source: str = "http://kamera.local/snapshot.jpg",
    enabled: bool = True,
) -> None:
    """Typical camera form used by the persistence cases."""
    state.start_new_camera()
    state.set_camera_input(FIELD_CAMERA_CODE, code)
    state.set_camera_input(FIELD_CAMERA_NAME, name)
    state.set_camera_input(FIELD_CAMERA_ROLE, role)
    state.set_camera_input(FIELD_CAMERA_TRIGGER, trigger)
    state.set_camera_input(FIELD_CAMERA_SOURCE, source)
    state.set_camera_input(FIELD_CAMERA_TIMEOUT, "5.00")
    state.set_camera_flag(FIELD_CAMERA_ENABLED, enabled)


def test_save_camera_creates_the_row_and_the_audit_entry(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    _fill_camera_form(state)

    assert logic.save_camera(user_id=user.id) is True

    stored = session.scalars(select(Camera)).one()
    assert stored.code == "CAM-PLAT"
    assert stored.name == "Kamera Nomor Polisi"
    assert stored.role is CameraRole.PLATE
    assert stored.trigger_stage is CameraTrigger.BOTH
    assert stored.source == "http://kamera.local/snapshot.jpg"
    assert stored.is_enabled is True
    assert stored.sort_order == 1
    assert state.success_message == SUCCESS_CAMERA_SAVED.format(code="CAM-PLAT")
    assert state.selected_camera_id == stored.id
    assert state.camera_count == 1

    audit = session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_SAVE_CAMERA)
    ).one()
    assert audit.target_table == AUDIT_TARGET_CAMERA
    assert audit.target_id == stored.id
    assert audit.user_id == user.id


def test_save_camera_normalises_the_code_and_the_source(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state, code="cam-plat", source="  webcam:0  ")

    assert logic.save_camera() is True

    stored = session.scalars(select(Camera)).one()
    assert stored.code == "CAM-PLAT"
    assert stored.source == "webcam:0"


def test_save_camera_updates_the_selected_row(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera() is True
    stored_id = state.selected_camera_id
    assert stored_id is not None

    state.set_camera_input(FIELD_CAMERA_NAME, "Kamera Plat Depan")
    state.set_camera_input(FIELD_CAMERA_SOURCE, "rtsp://kamera/stream")
    state.set_camera_flag(FIELD_CAMERA_ENABLED, False)

    assert logic.save_camera() is True

    assert len(list(session.scalars(select(Camera)))) == 1
    stored = session.get(Camera, stored_id)
    assert stored is not None
    assert stored.name == "Kamera Plat Depan"
    assert stored.source == "rtsp://kamera/stream"
    assert stored.is_enabled is False
    assert state.success_message == SUCCESS_CAMERA_SAVED.format(code="CAM-PLAT")


def test_save_camera_rejects_a_duplicate_code(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera() is True
    _fill_camera_form(state, role=CAMERA_ROLE_LOAD)

    assert logic.save_camera() is False

    assert state.error_message == ERROR_CAMERA_CODE_TAKEN.format(code="CAM-PLAT")
    assert len(list(session.scalars(select(Camera)))) == 1


def test_save_camera_rejects_a_role_already_in_use(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera() is True
    _fill_camera_form(state, code="CAM-PLAT-DUA")

    assert logic.save_camera() is False

    assert state.error_message == ERROR_CAMERA_ROLE_TAKEN.format(
        label="Nomor Polisi", code="CAM-PLAT"
    )
    assert len(list(session.scalars(select(Camera)))) == 1


def test_save_camera_requires_a_source_for_an_enabled_camera(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state, source="")

    assert logic.save_camera() is False

    assert state.error_message == ERROR_CAMERA_SOURCE_REQUIRED.format(
        code="CAM-PLAT"
    )
    assert list(session.scalars(select(Camera))) == []


def test_save_camera_accepts_a_disabled_camera_without_source(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state, source="", enabled=False)

    assert logic.save_camera() is True

    stored = session.scalars(select(Camera)).one()
    assert stored.source in (None, "")
    assert stored.is_enabled is False


def test_save_camera_rejects_an_unknown_role(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    _fill_camera_form(state, role="GATE")

    assert logic.save_camera() is False

    assert state.error_message == ERROR_CAMERA_ROLE_INVALID


def test_delete_camera_removes_the_row_and_writes_an_audit_entry(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
    user: User,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera(user_id=user.id) is True
    camera_id = state.selected_camera_id
    assert camera_id is not None

    assert logic.delete_camera(user_id=user.id) is True

    assert session.get(Camera, camera_id) is None
    assert state.camera_count == 0
    assert state.selected_camera_id is None
    assert state.success_message == SUCCESS_CAMERA_DELETED.format(code="CAM-PLAT")
    audit = session.scalars(
        select(AuditLog).where(AuditLog.action == ACTION_DELETE_CAMERA)
    ).one()
    assert audit.target_table == AUDIT_TARGET_CAMERA
    assert audit.target_id == camera_id


def test_delete_camera_requires_a_selection(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    state.start_new_camera()

    assert logic.delete_camera() is False

    assert state.error_message == ERROR_CAMERA_NOT_FOUND


def test_delete_camera_translates_a_missing_row(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    state.selected_camera_id = 999

    assert logic.delete_camera() is False

    assert state.error_message == ERROR_CAMERA_NOT_FOUND
    assert list(session.scalars(select(Camera))) == []


def test_load_cameras_orders_the_rows_by_sort_order(
    logic: SettingsLogic,
    state: SettingsState,
    session: Session,
) -> None:
    _fill_camera_form(state, code="CAM-SJ", role=CAMERA_ROLE_DO)
    session.add(
        Camera(
            code="CAM-MUAT",
            name="Kamera Muatan",
            role=CameraRole.LOAD,
            trigger_stage=CameraTrigger.IN,
            source="webcam:1",
            is_enabled=True,
            sort_order=0,
        )
    )
    session.commit()
    assert logic.save_camera() is True

    rows = logic.load_cameras()

    assert [row.code for row in rows] == ["CAM-MUAT", "CAM-SJ"]
    assert state.camera_count == 2
    assert rows[0].role_label == "Muatan"
    assert rows[1].trigger_label == "Timbang 1 & 2"


def test_open_camera_fills_the_editor_and_unknown_ids_raise(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera() is True
    camera_id = state.selected_camera_id
    state.start_new_camera()

    row = logic.open_camera(camera_id)

    assert row is not None
    assert state.camera_code == "CAM-PLAT"
    assert state.selected_camera_id == row.id

    with pytest.raises(ValueError, match="tidak ditemukan"):
        logic.open_camera(999)


def test_new_camera_resets_the_editor_to_a_blank_form(
    logic: SettingsLogic,
    state: SettingsState,
) -> None:
    _fill_camera_form(state)
    assert logic.save_camera() is True

    logic.new_camera()

    assert state.selected_camera_id is None
    assert state.camera_code == ""
    assert state.camera_role == CAMERA_ROLE_LOAD


