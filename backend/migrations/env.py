"""Môi trường Alembic (async) — migration chạy bằng role có quyền DDL."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

import app.models  # noqa: F401  (đăng ký metadata)
from alembic import context
from app.core.config import get_settings
from app.db.base import Base
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config
if config.config_file_name is not None:
    # Mặc định fileConfig tắt mọi logger đã tạo trước đó: chạy migration trong cùng process
    # (test, service migrate) sẽ làm câm toàn bộ log `app.*`.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def migration_url() -> str:
    """Chỉ dùng credential migration; không fallback sang role ứng dụng.

    Fallback trước đây khiến alembic chạy bằng `app_rw` (không có quyền DDL) và lỗi khó hiểu,
    đồng thời che mất việc thiếu cấu hình.
    """
    url = get_settings().MIGRATION_DATABASE_URL
    if not url:
        raise RuntimeError(
            "Thiếu MIGRATION_DATABASE_URL: alembic cần role sở hữu schema (không dùng DATABASE_URL của app)"
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=migration_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = migration_url()
    connectable = async_engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
