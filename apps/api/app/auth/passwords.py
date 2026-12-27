"""Password hashing with Argon2id (OWASP's first choice), via argon2-cffi's vetted defaults."""

from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 8  # NIST SP 800-63B: length over composition rules
MAX_LENGTH = 128  # bounds hashing cost per request

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """True if the password matches. An account without a password (or a missing account,
    see `burn_time`) never matches."""
    if not stored_hash:
        return False
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash("not-a-real-password")


def burn_time(password: str) -> None:
    """Spend the same time as a real check, so response time doesn't reveal which emails exist."""
    verify_password(_dummy_hash(), password)
