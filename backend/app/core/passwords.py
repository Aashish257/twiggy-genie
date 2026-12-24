"""Password hashing with Argon2id."""

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import SecretStr

# The library defaults: Argon2id with 64 MiB of memory, 3 passes and 4 lanes (RFC 9106).
_hasher = PasswordHasher()


def hash_password(password: SecretStr) -> str:
    """Return a salted hash that also records the algorithm and its settings."""
    return _hasher.hash(password.get_secret_value())


def verify_password(password: SecretStr, password_hash: str) -> bool:
    """Return whether the password matches.

    Raises argon2.exceptions.InvalidHashError if the stored hash is malformed, because
    that is corrupt data and not a wrong password.
    """
    try:
        return _hasher.verify(password_hash, password.get_secret_value())
    except VerifyMismatchError:
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return whether the hash was made with settings other than the current ones."""
    return _hasher.check_needs_rehash(password_hash)
