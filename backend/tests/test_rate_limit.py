import contextlib
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import ClientIp
from app.core.rate_limit import Limit, RateLimitedError, RateLimiter

ALICE = Limit(("email", "alice"), attempts=3)
BOB = Limit(("email", "bob"), attempts=3)
SHARED_IP = Limit(("ip", "203.0.113.7"), attempts=5)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def limiter(clock: Clock) -> RateLimiter:
    return RateLimiter(window_seconds=60, clock=clock)


def use_up(limiter: RateLimiter, limit: Limit) -> None:
    for _ in range(limit.attempts):
        limiter.take(limit)


def test_attempts_over_the_limit_are_refused(limiter: RateLimiter) -> None:
    use_up(limiter, ALICE)

    with pytest.raises(RateLimitedError):
        limiter.take(ALICE)
    limiter.take(BOB)


def test_attempts_are_allowed_again_as_old_ones_expire(
    limiter: RateLimiter, clock: Clock
) -> None:
    limiter.take(ALICE)
    clock.now += 40
    limiter.take(ALICE)
    limiter.take(ALICE)

    with pytest.raises(RateLimitedError) as error:
        limiter.take(ALICE)
    assert error.value.retry_after == 20

    # Only the first attempt has expired, so there is room for exactly one more.
    clock.now += 20
    limiter.take(ALICE)
    with pytest.raises(RateLimitedError):
        limiter.take(ALICE)


def test_refused_attempts_are_not_counted_anywhere(limiter: RateLimiter) -> None:
    use_up(limiter, ALICE)
    for _ in range(10):
        with pytest.raises(RateLimitedError):
            limiter.take(ALICE, SHARED_IP)

    use_up(limiter, SHARED_IP)


def test_given_back_attempts_do_not_count(limiter: RateLimiter) -> None:
    for _ in range(10):
        limiter.take(ALICE, SHARED_IP)
        limiter.give_back(ALICE, SHARED_IP)

    use_up(limiter, ALICE)


def test_simultaneous_attempts_cannot_exceed_the_limit(
    limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
) -> None:
    together = threading.Barrier(ALICE.attempts + 1)

    class SlowDict(OrderedDict):
        def get(self, *args: object) -> object:
            # Pauses between reading and writing the count. Without the lock, every
            # thread would read the same count here before any of them updated it.
            value = super().get(*args)
            with contextlib.suppress(threading.BrokenBarrierError):
                together.wait(timeout=0.2)
            return value

    monkeypatch.setattr(limiter, "_attempts", SlowDict())

    def is_allowed(_: int) -> bool:
        try:
            limiter.take(ALICE)
        except RateLimitedError:
            return False
        return True

    with ThreadPoolExecutor(together.parties) as pool:
        assert sum(pool.map(is_allowed, range(together.parties))) == ALICE.attempts


def test_memory_use_is_bounded(clock: Clock) -> None:
    limiter = RateLimiter(window_seconds=60, max_keys=100, clock=clock)
    for number in range(500):
        limiter.take(Limit(("email", str(number)), attempts=3))
    assert len(limiter._attempts) == 100

    clock.now += 61
    limiter.take(ALICE)
    assert len(limiter._attempts) == 1


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::2", "2001:db8:1:2::/64"),
    ],
)
def test_client_address(address: str, counted_as: str) -> None:
    app = FastAPI()

    @app.get("/")
    def show(client_ip: ClientIp) -> str:
        return client_ip

    assert TestClient(app, client=(address, 50000)).get("/").json() == counted_as
