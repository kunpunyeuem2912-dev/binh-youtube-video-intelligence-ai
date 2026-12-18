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
