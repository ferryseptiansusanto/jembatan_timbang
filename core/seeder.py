"""Idempotent seeding of the default administrator account.

Run with ``uv run python -m core.seeder``. The script may be executed on every
deployment: it looks up the account by ``username`` first and only inserts when
it is missing, inside a single ``session_scope()`` transaction.

Credentials come from ``.env`` (``DEFAULT_ADMIN_USERNAME``,
``DEFAULT_ADMIN_PASSWORD``, ``DEFAULT_ADMIN_PIN``) with a safe local fallback;
only the PBKDF2 digests are stored.
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.config import get_settings
from core.database import session_scope
from core.exceptions import ConfigurationError
from models.auth import User, UserRole

logger = logging.getLogger(__name__)

__all__ = ["seed_default_admin", "main"]

FALLBACK_USERNAME = "admin"
FALLBACK_FULL_NAME = "Administrator"
FALLBACK_PASSWORD = "Admin#12345"
FALLBACK_PIN = "123456"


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


def main() -> int:
    """Command line entry point; returns a process exit code."""
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        created = seed_default_admin()
    except (ValueError, ConfigurationError) as exc:
        logger.error("Seeding akun admin gagal: %s", exc)
        return 1
    except SQLAlchemyError:
        logger.exception("Seeding akun admin gagal karena kesalahan database.")
        return 1
    logger.info(
        "Seeding selesai: %s",
        "akun admin dibuat" if created else "tidak ada perubahan",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI wiring
    raise SystemExit(main())
