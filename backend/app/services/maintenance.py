"""Chế độ bảo trì có cửa sổ thời gian.

Hai nguồn: `MAINTENANCE_MODE=true` (tĩnh, cho restart có kiểm soát) và hàng `ops_flags` tên
`maintenance_mode` có `expires_at` (mở cửa sổ tạm thời, tự hết hạn nên không quên tắt).

Trong cửa sổ bảo trì, API trả `503 MAINTENANCE_MODE` kèm `Retry-After` cho mọi route nghiệp vụ,
trừ health/metrics (để orchestrator và Prometheus vẫn quan sát được). Readiness trả
`status=maintenance` để load balancer rút instance ra thay vì đẩy traffic vào.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.ops import OpsFlag

logger = logging.getLogger("app.maintenance")

FLAG_NAME = "maintenance_mode"
CACHE_SECONDS = 5.0
# Đường dẫn vẫn phục vụ trong bảo trì: quan sát, kiểm tra sức khoẻ và chính công cụ điều khiển
# bảo trì (nếu chặn nó, admin không thể tắt cửa sổ đang mở).
ALWAYS_ALLOWED = (
    "/api/v1/health",
    "/api/v1/metrics",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/api/v1/admin/ops",
)


async def maintenance_state(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> dict[str, Any]:
    moment = now or datetime.now(UTC)
    if settings.MAINTENANCE_MODE:
        return {"enabled": True, "source": "env", "reason": "MAINTENANCE_MODE=true", "until": None}

    flag = (await db.execute(select(OpsFlag).where(OpsFlag.name == FLAG_NAME))).scalar_one_or_none()
    if flag is None or not flag.value.get("enabled"):
        return {"enabled": False, "source": None, "reason": None, "until": None}
    if flag.expires_at is not None and flag.expires_at <= moment:
        return {"enabled": False, "source": None, "reason": None, "until": None}
    return {
        "enabled": True,
        "source": "flag",
        "reason": str(flag.value.get("reason") or "bảo trì theo lịch"),
        "until": flag.expires_at.isoformat() if flag.expires_at else None,
    }


_cache: dict[str, Any] = {"at": 0.0, "state": None}


def invalidate_cache() -> None:
    """Bỏ cache để thay đổi cờ có hiệu lực ngay ở request kế tiếp."""
    _cache["at"] = 0.0
    _cache["state"] = None


async def cached_state(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> dict[str, Any]:
    """`maintenance_state` có cache ngắn: gate chạy trên mọi request, không query DB mỗi lần."""
    cached = _cache["state"]
    if isinstance(cached, dict) and time.monotonic() - float(_cache["at"]) < CACHE_SECONDS:
        return cached
    state = await maintenance_state(db, settings, now=now)
    _cache["state"] = state
    _cache["at"] = time.monotonic()
    return state


async def set_maintenance(
    db: AsyncSession,
    *,
    enabled: bool,
    minutes: int,
    reason: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Bật/tắt cờ bảo trì. Bật mà không có `minutes` thì mặc định 60 phút."""
    moment = now or datetime.now(UTC)
    expires = moment + timedelta(minutes=max(1, minutes)) if enabled else None
    flag = (await db.execute(select(OpsFlag).where(OpsFlag.name == FLAG_NAME))).scalar_one_or_none()
    value = {"enabled": enabled, "reason": reason[:300]}
    if flag is None:
        flag = OpsFlag(name=FLAG_NAME, value=value, expires_at=expires)
        db.add(flag)
    else:
        flag.value = value
        flag.expires_at = expires
    await db.commit()
    invalidate_cache()
    logger.warning(
        "maintenance.toggled",
        extra={
            "enabled": enabled,
            "until": expires.isoformat() if expires else None,
            "reason": reason,
        },
    )
    return {"enabled": enabled, "until": expires.isoformat() if expires else None, "reason": reason}


def is_allowed_path(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in ALWAYS_ALLOWED)


__all__ = [
    "CACHE_SECONDS",
    "FLAG_NAME",
    "cached_state",
    "invalidate_cache",
    "is_allowed_path",
    "maintenance_state",
    "set_maintenance",
]
