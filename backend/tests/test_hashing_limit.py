import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import islice

import pytest
from argon2.exceptions import InvalidHashError
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core import passwords
from app.core.config import Settings
from app.core.passwords import MAX_RUNNING, MAX_WAITING, HashingBusyError, hash_password
from app.main import create_app

PASSWORD = SecretStr("correct-password")
CAPACITY = MAX_RUNNING + MAX_WAITING


class PausedHasher:
    """Stands in for Argon2, and holds every hash until the test lets it finish."""

    def __init__(self) -> None:
        self.finish = threading.Event()
        self.most_at_once = 0
        self._running = 0
        self._lock = threading.Lock()

    def hash(self, password: str) -> str:
        with self._lock:
            self._running += 1
            self.most_at_once = max(self.most_at_once, self._running)
        self.finish.wait(timeout=10)
        with self._lock:
            self._running -= 1
        return "hash"


def test_extra_requests_are_refused_while_the_rest_take_turns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hasher = PausedHasher()
    monkeypatch.setattr(passwords, "_hasher", hasher)
    extra = 5

    with ThreadPoolExecutor(CAPACITY + extra) as pool:
        futures = [pool.submit(hash_password, PASSWORD) for _ in range(CAPACITY + extra)]
        try:
            # Nothing can finish yet, so the first to return must be the refused ones.
            for future in islice(as_completed(futures, timeout=5), extra):
                assert isinstance(future.exception(), HashingBusyError)
        finally:
            hasher.finish.set()

    assert [future.exception() for future in futures].count(None) == CAPACITY
    assert hasher.most_at_once == MAX_RUNNING


def test_failed_checks_give_their_turn_back() -> None:
    for _ in range(CAPACITY + 1):
        with pytest.raises(InvalidHashError):
            passwords.verify_password(PASSWORD, "not-a-hash")


def test_busy_server_returns_503() -> None:
    app = create_app(Settings(_env_file=None))

    @app.get("/busy")
    def busy() -> None:
        raise HashingBusyError

    response = TestClient(app).get("/busy")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
