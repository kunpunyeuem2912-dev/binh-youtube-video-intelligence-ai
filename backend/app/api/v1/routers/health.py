"""SYS-01 / SYS-02: health và readiness."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.common import HealthResponse, ReadyResponse
from app.services.health_signals import alert_storage_failure, maintenance_window
from app.services.storage import storage_health

router = APIRouter(tags=["system"])
APP_VERSION = "0.1.0"
logger = logging.getLogger("app.health")


@router.get("/health", response_model=HealthResponse)
async def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    return HealthResponse(status="ok", version=APP_VERSION, env=settings.APP_ENV)


@router.get("/health/ready", response_model=ReadyResponse)
async def ready(
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadyResponse:
    """Readiness thật: DB + migration + khả năng ghi báo cáo vào storage.

    Storage hỏng (bucket thiếu, thiếu quyền, thư mục không ghi được) mà vẫn trả 200 sẽ khiến
    orchestrator tưởng instance khoẻ, trong khi mọi analysis sẽ fail ở bước ghi báo cáo.
    """
    window = await maintenance_window(settings)
    if window["enabled"]:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadyResponse(
            status="maintenance",
            database="unknown",
            storage="unknown",
            maintenance=True,
            maintenance_detail=str(window["reason"] or "bảo trì"),
        )

    database_error: str | None = None
    revision: str | None = None
    try:
        await db.execute(text("SELECT 1"))
        revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception as exc:  # noqa: BLE001 - DB lỗi phải báo 503, không được thành 500
        database_error = _describe_db_error(exc)
        await db.rollback()

    storage_ok, storage_detail = await storage_health(settings)
    if not storage_ok:
        await _alert_storage(settings, storage_detail)
    if database_error or not storage_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadyResponse(
            status="error",
            database="error" if database_error else "ok",
            database_detail=database_error,
            migrations=revision,
            storage="ok" if storage_ok else "error",
            storage_detail=storage_detail or None,
        )
    return ReadyResponse(status="ok", database="ok", migrations=revision, storage="ok")


async def _alert_storage(settings: Settings, detail: str | None) -> None:
    """Cảnh báo storage hỏng nhưng không để việc gửi cảnh báo làm chậm/không ổn định readiness."""
    try:
        await asyncio.wait_for(alert_storage_failure(settings, detail), timeout=5)
    except Exception as exc:  # noqa: BLE001 - readiness vẫn phải trả lời
        logger.warning("health.storage_alert_failed", extra={"error": str(exc)[:200]})


def _describe_db_error(exc: Exception) -> str:
    """Mô tả ngắn gọn, không lộ DSN/credential: loại lỗi + thông điệp driver."""
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {message}"[:300]
