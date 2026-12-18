"""Đơn vị: rate limiter in-process."""

from __future__ import annotations

import pytest
from app.core.errors import RateLimitedError
from app.core.rate_limit import InMemoryRateLimiter


def test_limiter_blocks_after_limit():
    limiter = InMemoryRateLimiter()
    for _ in range(3):
        limiter.check("ip:1", limit=3)
    with pytest.raises(RateLimitedError) as excinfo:
        limiter.check("ip:1", limit=3)
    assert excinfo.value.status_code == 429
    assert excinfo.value.details["retry_after_seconds"] >= 1


def test_limiter_isolated_per_key():
    limiter = InMemoryRateLimiter()
    limiter.check("ip:1", limit=1)
    limiter.check("ip:2", limit=1)
    with pytest.raises(RateLimitedError):
        limiter.check("ip:1", limit=1)


def test_limiter_reset():
    limiter = InMemoryRateLimiter()
    limiter.check("k", limit=1)
    limiter.reset()
    limiter.check("k", limit=1)
