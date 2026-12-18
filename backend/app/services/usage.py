"""Ghi nhận và kiểm tra quota (sổ cái usage_ledger)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import QuotaExceededError
from app.db.base import UsageKind
from app.models.ops import UsageLedger

YOUTUBE_QUOTA_PER_DAY = 10_000


async def record(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    kind: UsageKind,
    quantity: Decimal | float,
    unit: str,
    provider: str | None = None,
    model: str | None = None,
    analysis_id: uuid.UUID | None = None,
    meta: dict[str, Any] | None = None,
) -> UsageLedger:
    entry = UsageLedger(
        tenant_id=tenant_id,
        kind=kind.value,
        quantity=Decimal(str(quantity)),
        unit=unit,
        provider=provider,
        model=model,
        analysis_id=analysis_id,
        meta=meta,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _sum(db: AsyncSession, tenant_id: uuid.UUID, kind: UsageKind, since: datetime) -> Decimal:
    total = await db.scalar(
        select(func.coalesce(func.sum(UsageLedger.quantity), 0)).where(
            UsageLedger.tenant_id == tenant_id,
            UsageLedger.kind == kind.value,
            UsageLedger.occurred_at >= since,
        )
    )
    return Decimal(str(total or 0))


async def youtube_units_today(db: AsyncSession, tenant_id: uuid.UUID) -> Decimal:
    since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return await _sum(db, tenant_id, UsageKind.YOUTUBE_UNIT, since)


async def analyses_today(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    total = await _sum(db, tenant_id, UsageKind.ANALYSIS_RUN, since)
    return int(total)


async def llm_tokens_this_month(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    now = datetime.now(UTC)
    since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    tokens_in = await _sum(db, tenant_id, UsageKind.LLM_TOKEN_IN, since)
    tokens_out = await _sum(db, tenant_id, UsageKind.LLM_TOKEN_OUT, since)
    return int(tokens_in + tokens_out)


async def assert_youtube_quota(
    db: AsyncSession, tenant_id: uuid.UUID, settings: Settings, cost: int = 1
) -> None:
    """Chặn trước khi gọi API YouTube để không vượt quota miễn phí."""
    used = await youtube_units_today(db, tenant_id)
    if used + cost > YOUTUBE_QUOTA_PER_DAY:
        raise QuotaExceededError(
            "Đã dùng hết quota YouTube trong ngày.",
            details={"used": float(used), "limit": YOUTUBE_QUOTA_PER_DAY, "requested": cost},
        )


async def assert_analysis_quota(
    db: AsyncSession, tenant_id: uuid.UUID, settings: Settings, daily_limit: int = 60
) -> None:
    used = await analyses_today(db, tenant_id)
    if used >= daily_limit:
        raise QuotaExceededError(
            "Đã đạt giới hạn số lần phân tích trong ngày.",
            details={"used": used, "limit": daily_limit},
        )
