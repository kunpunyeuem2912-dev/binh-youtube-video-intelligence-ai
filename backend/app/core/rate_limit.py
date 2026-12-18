"""Rate limit in-process (thay được bằng Redis khi scale, xem SECURITY_PLAN §11)."""

from __future__ import annotations

import threading
import time
from collections import deque

from app.core.errors import RateLimitedError


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, *, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = int(window_seconds - (now - bucket[0])) + 1
                raise RateLimitedError(
                    "Bạn thao tác quá nhanh, vui lòng thử lại sau.",
                    details={"retry_after_seconds": retry_after},
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = InMemoryRateLimiter()
AUTH_RATE_LIMIT_PER_MINUTE = 10
