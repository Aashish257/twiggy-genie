"""Password hashing with Argon2id."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import SecretStr

# The library defaults: Argon2id with 64 MiB of memory, 3 passes and 4 lanes (RFC 9106).
_hasher = PasswordHasher()

# Each hash uses 64 MiB and several CPU cores, so running more at once uses more memory
# without finishing sooner. These limits apply to each server process.
MAX_RUNNING = 2
MAX_WAITING = 8
_running = BoundedSemaphore(MAX_RUNNING)
_admitted = BoundedSemaphore(MAX_RUNNING + MAX_WAITING)


class HashingBusyError(Exception):
    """Too many passwords are already being hashed. The caller can try again shortly."""


@contextmanager
def _hashing_slot() -> Iterator[None]:
    """Wait for a turn to hash, or raise HashingBusyError if the queue is full."""
    if not _admitted.acquire(blocking=False):
        raise HashingBusyError
    try:
        with _running:
            yield
    finally:
        _admitted.release()


def hash_password(password: SecretStr) -> str:
    """Return a salted hash that also records the algorithm and its settings."""
    with _hashing_slot():
        return _hasher.hash(password.get_secret_value())


def verify_password(password: SecretStr, password_hash: str) -> bool:
    """Return whether the password matches.

    Raises argon2.exceptions.InvalidHashError if the stored hash is malformed, because
    that is corrupt data and not a wrong password.
    """
    with _hashing_slot():
        try:
            return _hasher.verify(password_hash, password.get_secret_value())
        except VerifyMismatchError:
            return False
def needs_rehash(password_hash: str) -> bool:
    """Return whether the hash was made with settings other than the current ones."""
    return _hasher.check_needs_rehash(password_hash)
