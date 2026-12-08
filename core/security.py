"""Password and PIN hashing helpers.

The application stores only salted PBKDF2-HMAC-SHA256 digests; plain text
passwords or PINs never reach the database, the logs, or the exception messages.
The algorithm is implemented with the standard library so no extra dependency is
required, and the stored format is self describing::

    pbkdf2_sha256$<iterations>$<salt_hex>$<digest_hex>

Business validation (minimum password length, numeric six digit PIN) lives here
as well so the ``Logic`` layer and the seeder raise the same Indonesian
``ValueError`` messages.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets

logger = logging.getLogger(__name__)

__all__ = [
    "ALGORITHM",
    "ITERATIONS",
    "PASSWORD_MIN_LENGTH",
    "PIN_LENGTH",
    "hash_password",
    "hash_pin",
    "hash_secret",
    "normalise_pin",
    "validate_password",
    "verify_password",
    "verify_pin",
    "verify_secret",
]

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000
SALT_BYTES = 16
PASSWORD_MIN_LENGTH = 8
PIN_LENGTH = 6
_SEPARATOR = "$"


def hash_secret(secret: str, *, iterations: int | None = None) -> str:
    """Return a salted digest for ``secret`` using PBKDF2-HMAC-SHA256.

    ``iterations`` is resolved at call time so tests can lower the work factor
    through ``monkeypatch`` while production keeps :data:`ITERATIONS`.
    """
    if not secret:
        raise ValueError("Nilai yang akan di-hash tidak boleh kosong.")
    rounds = ITERATIONS if iterations is None else iterations
    if rounds <= 0:
        raise ValueError("Jumlah iterasi hashing harus lebih besar dari nol.")
    salt = secrets.token_hex(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt.encode("utf-8"), rounds
    ).hex()
    return f"{ALGORITHM}{_SEPARATOR}{rounds}{_SEPARATOR}{salt}{_SEPARATOR}{digest}"


def verify_secret(secret: str | None, stored_hash: str | None) -> bool:
    """Return ``True`` when ``secret`` matches ``stored_hash``."""
    if not secret or not stored_hash:
        return False
    try:
        algorithm, iterations_text, salt, digest = stored_hash.split(_SEPARATOR, 3)
    except ValueError:
        logger.warning("Hash tidak dikenali (format tidak valid); verifikasi gagal.")
        return False
    if algorithm != ALGORITHM:
        logger.warning("Algoritma hash tidak didukung: %s", algorithm)
        return False
    try:
        iterations = int(iterations_text)
    except ValueError:
        logger.warning("Jumlah iterasi hash tidak valid; verifikasi gagal.")
        return False
    if iterations <= 0 or not salt or not digest:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt.encode("utf-8"), iterations
    ).hex()
    return hmac.compare_digest(candidate, digest)


def validate_password(raw_password: str | None) -> None:
    """Raise ``ValueError`` when ``raw_password`` breaks the password policy."""
    if raw_password is None or not raw_password.strip():
        raise ValueError("Password tidak boleh kosong.")
    if len(raw_password) < PASSWORD_MIN_LENGTH:
        raise ValueError(
            f"Password minimal {PASSWORD_MIN_LENGTH} karakter."
        )


def hash_password(raw_password: str) -> str:
    """Validate and hash a plain text password."""
    validate_password(raw_password)
    return hash_secret(raw_password)


def verify_password(raw_password: str | None, password_hash: str | None) -> bool:
    """Return ``True`` when ``raw_password`` matches ``password_hash``."""
    return verify_secret(raw_password, password_hash)


def normalise_pin(raw_pin: str | None) -> str:
    """Return the stripped numeric PIN, or raise ``ValueError`` when invalid."""
    if raw_pin is None:
        raise ValueError("PIN tidak boleh kosong.")
    pin = raw_pin.strip()
    if not pin:
        raise ValueError("PIN tidak boleh kosong.")
    if not pin.isdigit():
        raise ValueError("PIN hanya boleh berisi angka.")
    if len(pin) != PIN_LENGTH:
        raise ValueError(f"PIN harus tepat {PIN_LENGTH} digit angka.")
    return pin


def hash_pin(raw_pin: str) -> str:
    """Validate and hash a plain text PIN."""
    return hash_secret(normalise_pin(raw_pin))


def verify_pin(raw_pin: str | None, pin_hash: str | None) -> bool:
    """Return ``True`` when ``raw_pin`` matches ``pin_hash``."""
    try:
        pin = normalise_pin(raw_pin)
    except ValueError:
        return False
    return verify_secret(pin, pin_hash)
