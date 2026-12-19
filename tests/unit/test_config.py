"""Cấu hình: giá trị rỗng trong .env phải được hiểu đúng."""

from __future__ import annotations

import pytest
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


def test_production_rejects_migration_credential_in_app():
    """API/worker ở production không được mang credential migration."""
    settings = Settings(
        **BASE,
        APP_ENV="production",
        DATABASE_URL="postgresql+asyncpg://app_rw:pw@db:5432/byvia",
        CORS_ORIGINS="https://app.example.com",
        MIGRATION_DATABASE_URL="postgresql+asyncpg://postgres:pw@db:5432/byvia",
    )
    with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL"):
        settings.validate_for_startup()


def test_production_accepts_config_without_migration_credential():
    settings = Settings(
        **BASE,
        APP_ENV="production",
        DATABASE_URL="postgresql+asyncpg://app_rw:pw@db:5432/byvia",
        CORS_ORIGINS="https://app.example.com",
        MIGRATION_DATABASE_URL="",
    )
    settings.validate_for_startup()


def test_multiple_workers_reject_in_process_http_metrics():
    """Số liệu HTTP nằm trong tiến trình: nhiều worker mà vẫn bật là số liệu sai."""
    settings = Settings(**BASE, DATABASE_URL="postgresql+asyncpg://u:p@h/db", WEB_CONCURRENCY=4)
    with pytest.raises(RuntimeError, match="METRICS_HTTP_SERIES"):
        settings.validate_for_startup()


def test_multiple_workers_allowed_when_http_series_disabled():
    settings = Settings(
        **BASE,
        DATABASE_URL="postgresql+asyncpg://u:p@h/db",
        WEB_CONCURRENCY=4,
        METRICS_HTTP_SERIES=False,
    )
    settings.validate_for_startup()


def test_web_concurrency_must_be_positive():
    settings = Settings(**BASE, DATABASE_URL="postgresql+asyncpg://u:p@h/db", WEB_CONCURRENCY=0)
    with pytest.raises(RuntimeError, match="WEB_CONCURRENCY"):
        settings.validate_for_startup()
