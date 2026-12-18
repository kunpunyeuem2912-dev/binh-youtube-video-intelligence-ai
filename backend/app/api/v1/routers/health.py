"""SYS-01 / SYS-02: health và readiness."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.common import HealthResponse, ReadyResponse
from app.services.storage import storage_health

router = APIRouter(tags=["system"])
APP_VERSION = "0.1.0"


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
    await db.execute(text("SELECT 1"))
    revision = None
    try:
        revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception:  # noqa: BLE001 - chưa migrate thì bảng không tồn tại
        revision = None

    storage_ok, storage_detail = await storage_health(settings)
    if not storage_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadyResponse(
            status="error",
            database="ok",
            migrations=revision,
            storage="error",
            storage_detail=storage_detail,
        )
    return ReadyResponse(status="ok", database="ok", migrations=revision, storage="ok")
