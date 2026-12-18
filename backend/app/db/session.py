"""Engine async và cơ chế đặt context RLS cho từng transaction."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings

RLS_KEYS = {"app.tenant_id", "app.user_id", "app.invitation_token", "app.refresh_token"}


@event.listens_for(Session, "after_begin")
def _apply_rls_context(session: Session, transaction: Any, connection: Any) -> None:
    """Đặt biến phiên Postgres trước truy vấn đầu tiên của transaction."""
    context: dict[str, str] | None = session.info.get("rls")
    if not context:
        return
    for key, value in context.items():
        if key not in RLS_KEYS:
            raise ValueError(f"RLS key không hợp lệ: {key}")
        connection.execute(text("SELECT set_config(:key, :value, true)"), {"key": key, "value": str(value)})


def build_engine(settings: Settings | None = None) -> AsyncEngine:
    settings = settings or get_settings()
    return create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_POOL_SIZE,
        pool_pre_ping=True,
    )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False, autoflush=False)
    return _session_factory


def set_rls_context(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
) -> None:
    context: dict[str, str] = {}
    if tenant_id:
        context["app.tenant_id"] = str(tenant_id)
    if user_id:
        context["app.user_id"] = str(user_id)
    if invitation_token:
        context["app.invitation_token"] = invitation_token
    session.sync_session.info["rls"] = context


async def apply_rls(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
    invitation_token: str | None = None,
    refresh_token: str | None = None,
) -> None:
    """Đặt biến RLS ngay trong transaction hiện tại (khi id chỉ biết sau khi query)."""
    pairs = {
        "app.tenant_id": tenant_id,
        "app.user_id": user_id,
        "app.invitation_token": invitation_token,
        "app.refresh_token": refresh_token,
    }
    for key, value in pairs.items():
        if value:
            await session.execute(
                text("SELECT set_config(:key, :value, true)"), {"key": key, "value": str(value)}
            )


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope(
    *,
    tenant_id: uuid.UUID | str | None = None,
    user_id: uuid.UUID | str | None = None,
) -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        set_rls_context(session, tenant_id=tenant_id, user_id=user_id)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@contextmanager
def sync_session_info(session: Session, **context: str) -> Iterator[Session]:
    session.info["rls"] = {f"app.{key}": value for key, value in context.items()}
    yield session


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
