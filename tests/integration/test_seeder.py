"""Integration tests for the idempotent default admin seeder (Task 0.1.2)."""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.config import get_settings
from core.seeder import (
    DEFAULT_CAMERAS,
    FALLBACK_PASSWORD,
    FALLBACK_PIN,
    seed_default_admin,
    seed_default_cameras,
)
from models import Camera, CameraRole, CameraTrigger, User, UserRole

pytestmark = pytest.mark.integration


def _user_count(db_session: Session) -> int:
    return db_session.scalar(select(func.count()).select_from(User)) or 0


def test_seeder_creates_the_default_admin(
    db_session: Session, fast_hashing: int
) -> None:
    created = seed_default_admin(db_session)
    settings = get_settings()

    admin = db_session.scalars(select(User)).one()

    assert created is True
    assert admin.username == settings.default_admin_username
    assert admin.full_name == settings.default_admin_full_name
    assert admin.role == UserRole.ADMIN
    assert admin.is_active is True
    assert admin.verify_password(settings.default_admin_password) is True
    assert admin.verify_pin(settings.default_admin_pin) is True


def test_seeder_is_idempotent(db_session: Session, fast_hashing: int) -> None:
    first = seed_default_admin(db_session)
    second = seed_default_admin(db_session)
    third = seed_default_admin(db_session)

    assert (first, second, third) == (True, False, False)
    assert _user_count(db_session) == 1


def test_seeder_skips_case_insensitive_duplicate(
    db_session: Session, fast_hashing: int
) -> None:
    settings = get_settings()
    existing = User(
        username=settings.default_admin_username.upper(),
        full_name="Admin Sudah Ada",
        role=UserRole.ADMIN,
    )
    existing.set_password("Rahasia#2026")
    existing.set_pin("123456")
    db_session.add(existing)
    db_session.flush()

    assert seed_default_admin(db_session) is False
    assert _user_count(db_session) == 1


def test_seeder_uses_configured_credentials(
    db_session: Session, fast_hashing: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "default_admin_username", "admin.uji")
    monkeypatch.setattr(settings, "default_admin_full_name", "Admin Pengujian")
    monkeypatch.setattr(settings, "default_admin_password", "Rahasia#2026")
    monkeypatch.setattr(settings, "default_admin_pin", "654321")

    assert seed_default_admin(db_session) is True

    admin = db_session.scalars(select(User)).one()

    assert admin.username == "admin.uji"
    assert admin.full_name == "Admin Pengujian"
    assert admin.verify_password("Rahasia#2026") is True
    assert admin.verify_pin("654321") is True


def test_seeder_stores_only_digests(db_session: Session, fast_hashing: int) -> None:
    seed_default_admin(db_session)
    settings = get_settings()

    admin = db_session.scalars(select(User)).one()

    assert settings.default_admin_password not in admin.password_hash
    assert settings.default_admin_pin not in admin.pin_hash
    assert admin.password_hash.startswith("pbkdf2_sha256$")
    assert admin.pin_hash.startswith("pbkdf2_sha256$")


def test_seeder_warns_when_fallback_credentials_are_used(
    db_session: Session,
    fast_hashing: int,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "default_admin_password", FALLBACK_PASSWORD)
    monkeypatch.setattr(settings, "default_admin_pin", FALLBACK_PIN)

    with caplog.at_level(logging.WARNING, logger="core.seeder"):
        seed_default_admin(db_session)

    assert "kredensial bawaan" in caplog.text


def test_seeder_rejects_short_password(
    db_session: Session, fast_hashing: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "default_admin_password", "pendek")

    with pytest.raises(ValueError, match="minimal 8 karakter"):
        seed_default_admin(db_session)

    assert _user_count(db_session) == 0


def test_seeder_rejects_invalid_pin(
    db_session: Session, fast_hashing: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "default_admin_pin", "12345")

    with pytest.raises(ValueError, match="6 digit"):
        seed_default_admin(db_session)

    assert _user_count(db_session) == 0


# ---------------------------------------------------------------------------
# Task 5.5.1 - three functional cameras (PLATE / LOAD / DO)
# ---------------------------------------------------------------------------
def _camera_count(db_session: Session) -> int:
    return db_session.scalar(select(func.count()).select_from(Camera)) or 0


def test_camera_seeder_creates_the_three_roles(db_session: Session) -> None:
    created = seed_default_cameras(db_session)
    db_session.expire_all()

    cameras = {
        camera.role: camera for camera in db_session.scalars(select(Camera)).all()
    }

    assert created == len(DEFAULT_CAMERAS) == 3
    assert set(cameras) == {CameraRole.PLATE, CameraRole.LOAD, CameraRole.DO}
    assert cameras[CameraRole.PLATE].code == "CAM-PLAT"
    assert cameras[CameraRole.LOAD].code == "CAM-MUATAN"
    assert cameras[CameraRole.DO].code == "CAM-SJ"


def test_camera_seeder_starts_disabled_without_a_source(db_session: Session) -> None:
    seed_default_cameras(db_session)
    db_session.expire_all()

    cameras = db_session.scalars(select(Camera)).all()

    assert cameras
    for camera in cameras:
        assert camera.is_enabled is False
        assert camera.source is None
        assert camera.trigger_stage in {
            CameraTrigger.IN,
            CameraTrigger.OUT,
            CameraTrigger.BOTH,
        }


def test_camera_seeder_uses_the_locked_trigger_stages(db_session: Session) -> None:
    seed_default_cameras(db_session)
    db_session.expire_all()

    triggers = {
        camera.role: camera.trigger_stage
        for camera in db_session.scalars(select(Camera)).all()
    }

    assert triggers[CameraRole.PLATE] is CameraTrigger.BOTH
    assert triggers[CameraRole.LOAD] is CameraTrigger.BOTH
    assert triggers[CameraRole.DO] is CameraTrigger.IN


def test_camera_seeder_is_idempotent(db_session: Session) -> None:
    first = seed_default_cameras(db_session)
    second = seed_default_cameras(db_session)
    third = seed_default_cameras(db_session)

    assert (first, second, third) == (3, 0, 0)
    assert _camera_count(db_session) == 3


def test_camera_seeder_keeps_an_already_configured_role(db_session: Session) -> None:
    existing = Camera(
        code="CAM-PLAT-LAMA",
        name="Kamera Nomor Polisi Lama",
        role=CameraRole.PLATE,
        source="rtsp://192.168.1.10:554/stream1",
        is_enabled=True,
    )
    db_session.add(existing)
    db_session.flush()

    created = seed_default_cameras(db_session)
    db_session.expire_all()

    plates = db_session.scalars(
        select(Camera).where(Camera.role == CameraRole.PLATE)
    ).all()

    assert created == 2
    assert [camera.code for camera in plates] == ["CAM-PLAT-LAMA"]
    assert plates[0].is_enabled is True
    assert _camera_count(db_session) == 3
