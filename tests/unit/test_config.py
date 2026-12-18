"""Cấu hình: giá trị rỗng trong .env phải được hiểu đúng."""

from __future__ import annotations

from app.core.config import Settings

BASE = {"SECRET_KEY": "x" * 48}


def test_empty_trusted_proxy_means_zero():
    settings = Settings(**BASE, TRUSTED_PROXY="")
    assert settings.TRUSTED_PROXY == 0


def test_trusted_proxy_int_still_parsed():
    settings = Settings(**BASE, TRUSTED_PROXY="2")
    assert settings.TRUSTED_PROXY == 2


def test_empty_redis_url_means_disabled():
    settings = Settings(**BASE, REDIS_URL="")
    assert not settings.REDIS_URL
