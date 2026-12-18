"""Rate limit dùng Redis: nhiều instance chia sẻ bộ đếm (bỏ qua nếu không có Redis)."""

from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("redis")

from app.core.errors import RateLimitedError  # noqa: E402
from app.core.rate_limit import RedisRateLimiter  # noqa: E402

pytestmark = pytest.mark.asyncio

REDIS_URL = os.environ.get("TEST_REDIS_URL")


async def _redis_available(url: str) -> bool:
    from redis.asyncio import Redis

    client = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
    try:
        await client.ping()
        return True
    except Exception:  # noqa: BLE001 - môi trường không có Redis thì bỏ qua
        return False
    finally:
        await client.aclose()


@pytest.fixture
async def limiter_pair():
    if not REDIS_URL or not await _redis_available(REDIS_URL):
        pytest.skip("Không có Redis (đặt TEST_REDIS_URL để chạy test này)")
    first = RedisRateLimiter(REDIS_URL)
    second = RedisRateLimiter(REDIS_URL)
    key = f"test:{uuid.uuid4()}"
    try:
        yield first, second, key
    finally:
        await first._redis.delete(f"ratelimit:{key}:{_bucket()}")
        await first.close()
        await second.close()


def _bucket() -> int:
    import time

    return int(time.time() // 60)


async def test_counter_is_shared_between_instances(limiter_pair):
    first, second, key = limiter_pair
    await first.check(key, limit=2)
    await second.check(key, limit=2)
    with pytest.raises(RateLimitedError) as excinfo:
        await first.check(key, limit=2)
    assert excinfo.value.details["retry_after_seconds"] >= 1


async def test_separate_keys_do_not_interfere(limiter_pair):
    first, second, key = limiter_pair
    await first.check(f"{key}:a", limit=1)
    await second.check(f"{key}:b", limit=1)
    with pytest.raises(RateLimitedError):
        await first.check(f"{key}:a", limit=1)
    await first._redis.delete(f"ratelimit:{key}:a:{_bucket()}", f"ratelimit:{key}:b:{_bucket()}")
