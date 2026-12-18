"""Đơn vị: rate limiter in-process và chọn backend theo cấu hình."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from app.core.errors import RateLimitedError
from app.core.rate_limit import (
    InMemoryRateLimiter,
    RedisRateLimiter,
    get_rate_limiter,
    reset_rate_limiter,
)

pytestmark = pytest.mark.asyncio


async def test_limiter_blocks_after_limit():
    limiter = InMemoryRateLimiter()
    for _ in range(3):
        await limiter.check("ip:1", limit=3)
    with pytest.raises(RateLimitedError) as excinfo:
        await limiter.check("ip:1", limit=3)
    assert excinfo.value.status_code == 429
    assert excinfo.value.details["retry_after_seconds"] >= 1


async def test_limiter_isolated_per_key():
    limiter = InMemoryRateLimiter()
    await limiter.check("ip:1", limit=1)
    await limiter.check("ip:2", limit=1)
    with pytest.raises(RateLimitedError):
        await limiter.check("ip:1", limit=1)


async def test_limiter_reset():
    limiter = InMemoryRateLimiter()
    await limiter.check("k", limit=1)
    limiter.reset()
    await limiter.check("k", limit=1)


async def test_factory_uses_memory_without_redis_url():
    reset_rate_limiter()
    limiter = get_rate_limiter(Settings(SECRET_KEY="x" * 48, REDIS_URL=None))
    assert isinstance(limiter, InMemoryRateLimiter)
    reset_rate_limiter()


async def test_factory_uses_redis_when_configured():
    reset_rate_limiter()
    limiter = get_rate_limiter(Settings(SECRET_KEY="x" * 48, REDIS_URL="redis://localhost:6379/9"))
    assert isinstance(limiter, RedisRateLimiter)
    await limiter.close()
    reset_rate_limiter()
