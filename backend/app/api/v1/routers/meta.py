"""SYS-03: giới hạn và mức sử dụng của workspace hiện tại."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.db.deps import CurrentPrincipal, TenantDb
from app.schemas.common import LimitsResponse
from app.services import usage

router = APIRouter(tags=["meta"])


@router.get("/meta/limits", response_model=LimitsResponse)
async def limits(
    principal: CurrentPrincipal,
    db: TenantDb,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LimitsResponse:
    return LimitsResponse(
        plan="free",
        limits={
            "analyses_per_day": 60,
            "concurrent_analyses": 1,
            "max_video_duration_seconds": 7200,
            "max_upload_mb": settings.MAX_UPLOAD_MB,
            "youtube_units_per_day": usage.YOUTUBE_QUOTA_PER_DAY,
            "llm_tokens_per_month": 2_000_000,
        },
        usage={
            "analyses_today": await usage.analyses_today(db, principal.tenant_id),
            "youtube_units_today": float(await usage.youtube_units_today(db, principal.tenant_id)),
            "llm_tokens_month": await usage.llm_tokens_this_month(db, principal.tenant_id),
        },
        features={
            "mock_mode": settings.FEATURE_MOCK_MODE,
            "channel_analytics": settings.FEATURE_CHANNEL_ANALYTICS,
            "competitor_mode": settings.FEATURE_COMPETITOR_MODE,
            "thumbnail_vision": settings.FEATURE_THUMBNAIL_VISION,
        },
        data_modes_available=["live", "mock"] if settings.FEATURE_MOCK_MODE else ["live"],
    )
