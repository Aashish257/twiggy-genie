"""Limits on repeated attempts, such as password guesses."""

import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    # What is being limited, for example ("login-ip", "203.0.113.7").
    key: tuple[str, ...]
    attempts: int


class RateLimitedError(Exception):
    """There were too many attempts. The caller can try again after retry_after seconds."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many attempts")
        self.retry_after = retry_after


class RateLimiter:
    """Counts attempts over a sliding window.

    Counts are kept in memory, so they reset on restart and are not shared between
    server processes.
    """

    def __init__(
        self,
        window_seconds: float = 15 * 60,
        max_keys: int = 100_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window = window_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._lock = threading.Lock()
        # Attempt times for each key. The key with the oldest last attempt comes first.
        self._attempts: OrderedDict[tuple[str, ...], list[float]] = OrderedDict()

    def take(self, *limits: Limit) -> None:
        """Count one attempt against every limit, or raise RateLimitedError.

        A refused attempt is not counted, so waiting always works.
        """
        with self._lock:
            now = self._clock()
            self._forget_old_keys(now)
            recent = {
                limit.key: [
                    attempt
                    for attempt in self._attempts.get(limit.key, [])
                    if attempt > now - self._window
                ]
                for limit in limits
            }
            waits = [
                recent[limit.key][-limit.attempts] + self._window - now
                for limit in limits
                if len(recent[limit.key]) >= limit.attempts
            ]
            if waits:
                raise RateLimitedError(math.ceil(max(waits)))
            for key, attempts in recent.items():
                self._attempts[key] = [*attempts, now]
                self._attempts.move_to_end(key)
            while len(self._attempts) > self._max_keys:
                self._attempts.popitem(last=False)

    def give_back(self, *limits: Limit) -> None:
        """Uncount one attempt, for example because the password was correct."""
        with self._lock:
            for limit in limits:
                if attempts := self._attempts.get(limit.key):
                    attempts.pop()

    def _forget_old_keys(self, now: float) -> None:
        while self._attempts:
            key, attempts = next(iter(self._attempts.items()))
            if attempts and attempts[-1] > now - self._window:
                return
            del self._attempts[key]
