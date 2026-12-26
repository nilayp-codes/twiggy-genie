"""Small in-memory sliding-window rate limits (D-28).

Deliberately in process memory: they only slow down abuse, lose nothing that matters on a restart,
and a database write per request would cost more than they are worth. This is the one exception to
"no state in memory" (carts, confirmations, orders and conversations all live in the database).
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable

_PRUNE_ABOVE = 5000  # keys kept before the idle ones are dropped


class RateLimiter:
    def __init__(self, max_calls: int, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_calls = max_calls
        self.window_s = window_s
        self._clock = clock
        self._calls: dict[str, deque[float]] = {}
        self._lock = threading.Lock()  # sync routes run on worker threads

    def hit(self, key: str) -> int | None:
        """Count one call. Returns None if allowed, else the seconds to wait (a refused call is not counted)."""
        with self._lock:
            now = self._clock()
            if len(self._calls) > _PRUNE_ABOVE:
                self._calls = {k: v for k, v in self._calls.items() if v and now - v[-1] < self.window_s}
            calls = self._calls.setdefault(key, deque())
            while calls and now - calls[0] >= self.window_s:
                calls.popleft()
            if len(calls) >= self.max_calls:
                return max(1, math.ceil(self.window_s - (now - calls[0])))
            calls.append(now)
            return None

    def undo(self, key: str) -> None:
        """Take back the newest counted call: it turned out not to be the kind being limited."""
        with self._lock:
            calls = self._calls.get(key)
            if calls:
                calls.pop()


class Slots:
    """A cap on things running at once. Only used on the event loop, so it needs no lock."""

    def __init__(self, total: int) -> None:
        self.total = total
        self.used = 0

    def full(self) -> bool:
        return self.used >= self.total

    def take(self) -> None:
        self.used += 1

    def release(self) -> None:
        self.used -= 1
