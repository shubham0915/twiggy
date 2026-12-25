"""Limits repeated failures per key, in memory. Enough for a single-worker server."""

import time
from collections import deque
from collections.abc import Callable


class FailureThrottle:
    def __init__(
        self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}

    def is_blocked(self, key: str) -> bool:
        self._drop_expired()
        return len(self._failures.get(key, ())) >= self._limit

    def record_failure(self, key: str) -> None:
        self._failures.setdefault(key, deque()).append(self._clock())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)

    def _drop_expired(self) -> None:
        cutoff = self._clock() - self._window
        for key, times in list(self._failures.items()):
            while times and times[0] <= cutoff:
                times.popleft()
            if not times:
                del self._failures[key]
