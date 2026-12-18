"""Rate limit: Redis khi có nhiều instance, in-process khi chạy một instance.

`REDIS_URL` có → dùng Redis (bộ đếm dùng chung, chính xác khi scale ngang).
Không có → in-process (chỉ đúng trong 1 tiến trình) và log cảnh báo một lần.
Redis lỗi giữa chừng → fail-open có log, vì khoá tài khoản + audit vẫn bảo vệ
đăng nhập; đổi sang fail-closed bằng `RATE_LIMIT_FAIL_CLOSED=true`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Protocol

from app.core.config import Settings
from app.core.errors import RateLimitedError

logger = logging.getLogger("app.rate_limit")

AUTH_RATE_LIMIT_PER_MINUTE = 10


class RateLimiter(Protocol):
    async def check(self, key: str, *, limit: int, window_seconds: int = 60) -> None: ...


class InMemoryRateLimiter:
    """Cửa sổ trượt theo tiến trình; không chia sẻ giữa các instance."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _check_sync(self, key: str, limit: int, window_seconds: int) -> None:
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

    async def check(self, key: str, *, limit: int, window_seconds: int = 60) -> None:
        self._check_sync(key, limit, window_seconds)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RedisRateLimiter:
    """Cửa sổ cố định dùng INCR + EXPIRE: nhiều instance chia sẻ cùng bộ đếm."""

    def __init__(self, url: str, *, fail_closed: bool = False) -> None:
        from redis.asyncio import Redis

        self._redis = Redis.from_url(url, decode_responses=True)
        self._fail_closed = fail_closed

    async def check(self, key: str, *, limit: int, window_seconds: int = 60) -> None:
        bucket = int(time.time() // window_seconds)
        redis_key = f"ratelimit:{key}:{bucket}"
        try:
            count = await self._redis.incr(redis_key)
            if count == 1:
                await self._redis.expire(redis_key, window_seconds + 1)
            if count > limit:
                ttl = await self._redis.ttl(redis_key)
                raise RateLimitedError(
                    "Bạn thao tác quá nhanh, vui lòng thử lại sau.",
                    details={"retry_after_seconds": max(1, int(ttl))},
                )
        except RateLimitedError:
            raise
        except Exception as exc:  # noqa: BLE001 - lỗi hạ tầng, không phải lỗi nghiệp vụ
            logger.warning("rate_limit.redis_unavailable", extra={"error": type(exc).__name__})
            if self._fail_closed:
                raise RateLimitedError(
                    "Tạm thời không kiểm tra được giới hạn truy cập, vui lòng thử lại.",
                    details={"retry_after_seconds": 5},
                ) from exc

    async def close(self) -> None:
        await self._redis.aclose()


_limiter: RateLimiter | None = None
_warned = False


def get_rate_limiter(settings: Settings | None = None) -> RateLimiter:
    global _limiter, _warned
    if _limiter is not None:
        return _limiter
    from app.core.config import get_settings

    settings = settings or get_settings()
    if settings.REDIS_URL:
        _limiter = RedisRateLimiter(settings.REDIS_URL, fail_closed=settings.RATE_LIMIT_FAIL_CLOSED)
        logger.info("rate_limit.backend", extra={"backend": "redis"})
    else:
        if not _warned:
            logger.warning(
                "rate_limit.backend",
                extra={
                    "backend": "memory",
                    "warning": "chỉ đúng với 1 instance; đặt REDIS_URL khi scale ngang",
                },
            )
            _warned = True
        _limiter = InMemoryRateLimiter()
    return _limiter


def reset_rate_limiter() -> None:
    """Dùng cho test và khi đổi cấu hình."""
    global _limiter, _warned
    _limiter = None
    _warned = False
