"""Idempotent seeding of the default administrator and the default cameras.

Run with ``uv run python -m core.seeder``. The script may be executed on every
deployment: it looks up the account by ``username`` (and the cameras by ``role``)
first and only inserts what is missing, inside a single ``session_scope()``
transaction.

Credentials come from ``.env`` (``DEFAULT_ADMIN_USERNAME``,
``DEFAULT_ADMIN_PASSWORD``, ``DEFAULT_ADMIN_PIN``) with a safe local fallback;
only the PBKDF2 digests are stored.

Task 5.5.1 adds the three functional cameras of ``20-1``/``20-3``. They are
seeded disabled and without a ``source``, so nothing touches the hardware until
an administrator configures them in the Settings menu.
"""

from __future__ import annotations

import logging
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.config import get_settings
from core.database import session_scope
from core.exceptions import ConfigurationError
from models.auth import User, UserRole
from models.master import Camera, CameraRole, CameraTrigger

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_CAMERAS",
    "seed_default_admin",
    "seed_default_cameras",
    "main",
]

FALLBACK_USERNAME = "admin"
FALLBACK_FULL_NAME = "Administrator"
FALLBACK_PASSWORD = "Admin#12345"
FALLBACK_PIN = "123456"

DEFAULT_CAMERAS: Final[tuple[dict[str, object], ...]] = (
    {
        "code": "CAM-PLAT",
        "name": "Kamera Nomor Polisi",
        "role": CameraRole.PLATE,
        "trigger_stage": CameraTrigger.BOTH,
        "sort_order": 1,
    },
    {
        "code": "CAM-MUATAN",
        "name": "Kamera Isi Muatan",
        "role": CameraRole.LOAD,
        "trigger_stage": CameraTrigger.BOTH,
        "sort_order": 2,
    },
    {
        "code": "CAM-SJ",
        "name": "Kamera Surat Jalan",
        "role": CameraRole.DO,
        "trigger_stage": CameraTrigger.IN,
        "sort_order": 3,
    },
)


def _resolve_credentials() -> tuple[str, str, str, str]:
    """Return ``(username, full_name, password, pin)`` from the environment."""
    settings = get_settings()
    username = (settings.default_admin_username or FALLBACK_USERNAME).strip()
    full_name = (settings.default_admin_full_name or FALLBACK_FULL_NAME).strip()
    password = settings.default_admin_password or FALLBACK_PASSWORD
    pin = settings.default_admin_pin or FALLBACK_PIN

    if not username:
        raise ConfigurationError(
            "DEFAULT_ADMIN_USERNAME belum diatur pada berkas .env."
        )
    if password == FALLBACK_PASSWORD or pin == FALLBACK_PIN:
        logger.warning(
            "Akun admin '%s' memakai kredensial bawaan. Ganti password/PIN "
            "melalui menu File > Ganti Password setelah login pertama.",
            username,
        )
    return username, full_name, password, pin


def _create_admin_if_missing(
    session: Session,
    *,
    username: str,
    full_name: str,
    password: str,
    pin: str,
) -> bool:
    """Insert the admin row when ``username`` does not exist yet."""
    existing = session.scalars(
        select(User).where(func.lower(User.username) == username.lower())
    ).first()
    if existing is not None:
        logger.info("Akun admin '%s' sudah ada; seeding dilewati.", username)
        return False

    admin = User(
        username=username,
        full_name=full_name,
        role=UserRole.ADMIN,
        is_active=True,
    )
    admin.set_password(password)
    admin.set_pin(pin)
    session.add(admin)
    session.flush()
    logger.info("Akun admin '%s' berhasil dibuat.", username)
    return True


def seed_default_admin(session: Session | None = None) -> bool:
    """Seed the default admin account and report whether a row was created.

    ``session`` lets tests reuse an isolated transaction; when it is omitted the
    seeder opens its own ``session_scope()`` that commits on success.
    """
    username, full_name, password, pin = _resolve_credentials()
    arguments = {
        "username": username,
        "full_name": full_name,
        "password": password,
        "pin": pin,
    }
    if session is not None:
        return _create_admin_if_missing(session, **arguments)
    with session_scope() as own_session:
        return _create_admin_if_missing(own_session, **arguments)


def _create_cameras_if_missing(session: Session) -> int:
    """Insert the default camera rows that are still missing.

    The lookup uses ``role`` (unique in ``cameras``), so an administrator who
    renamed or reconfigured a seeded camera never gets a duplicate row.
    """
    existing_roles = set(session.scalars(select(Camera.role)).all())
    created = 0
    for specification in DEFAULT_CAMERAS:
        role = specification["role"]
        if role in existing_roles:
            continue
        session.add(Camera(**specification, is_enabled=False))
        created += 1
    if created:
        session.flush()
    logger.info(
        "Seeding kamera: %s baris baru, %s baris dilewati.",
        created,
        len(DEFAULT_CAMERAS) - created,
    )
    return created


def seed_default_cameras(session: Session | None = None) -> int:
    """Seed the three functional cameras and return the number of new rows."""
    if session is not None:
        return _create_cameras_if_missing(session)
    with session_scope() as own_session:
        return _create_cameras_if_missing(own_session)


def main() -> int:
    """Command line entry point; returns a process exit code."""
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        created_admin = seed_default_admin()
        created_cameras = seed_default_cameras()
    except (ValueError, ConfigurationError) as exc:
        logger.error("Seeding data awal gagal: %s", exc)
        return 1
    except SQLAlchemyError:
        logger.exception("Seeding data awal gagal karena kesalahan database.")
        return 1
    logger.info(
        "Seeding selesai: akun admin %s, kamera %s.",
        "dibuat" if created_admin else "tidak berubah",
        f"{created_cameras} baris baru" if created_cameras else "tidak berubah",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI wiring
    raise SystemExit(main())
