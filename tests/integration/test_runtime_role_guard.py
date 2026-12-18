"""Chặn chạy API/worker bằng role có quyền cao (superuser/BYPASSRLS/CREATEROLE)."""

from __future__ import annotations

import os

import pytest
from app.db.session import verify_runtime_role
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio


async def test_app_role_passes_verification():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        assert await verify_runtime_role(engine) == "app_rw"
    finally:
        await engine.dispose()


async def test_worker_role_passes_verification():
    engine = create_async_engine(os.environ["WORKER_DATABASE_URL"])
    try:
        assert await verify_runtime_role(engine) == "app_worker"
    finally:
        await engine.dispose()


async def test_superuser_role_is_rejected():
    """Cấu hình sai (trỏ DATABASE_URL vào postgres) phải fail-fast, không chạy với RLS bị bỏ qua."""
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        with pytest.raises(RuntimeError, match="rolsuper"):
            await verify_runtime_role(engine)
    finally:
        await engine.dispose()
