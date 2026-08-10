"""
rate_limit.py — a hand-rolled, fixed-window rate limiter.

Deliberately not Flask-Limiter: the whole mechanism fits in ~30 lines,
which is small enough to explain line-by-line in an interview and avoids
a dependency for something this simple.

Known trade-off (documented, not hidden): state lives in-process, so a
multi-worker deployment would need this moved to Redis or similar shared
storage. Thread safety within a single process is handled with a lock.
"""

import threading
import time
from collections import deque


class RateLimiter:
    """Fixed-window-per-key limiter: at most `max_requests` calls to
    `allow(key)` within any trailing `window_seconds` for that key."""

    def __init__(self, max_requests: int, window_seconds: int):
        if max_requests <= 0 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True

    def remaining(self, key: str) -> int:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.get(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            return max(0, self.max_requests - len(bucket))

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
