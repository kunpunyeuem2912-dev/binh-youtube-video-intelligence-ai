"""Theo dõi tuổi lần diễn tập restore **thành công** và cảnh báo khi quá hạn.

`RESTORE_DRILL_INTERVAL_HOURS` là nhịp chạy mong muốn; `RESTORE_DRILL_MAX_AGE_HOURS` là ngưỡng
báo động. Chỉ drill `ok` + `verified` mới tính là "đã kiểm chứng bản backup dùng được" — drill
`failed`/`skipped` không được phép che mất việc chưa có lần diễn tập thành công nào.

Bảng trống hoặc chỉ toàn `failed` ⇒ tuổi là "không xác định" và vẫn cảnh báo: im lặng vì
"chưa có dữ liệu" là kiểu hỏng tệ nhất của monitoring.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.ops import RestoreDrill
from app.services.alerting import Alert, send_alert

logger = logging.getLogger("app.restore_monitor")


@dataclass(frozen=True)
class RestoreDrillHealth:
    last_success_at: datetime | None
    last_success_backup: str | None
    age_seconds: float | None
    stale: bool
    max_age_hours: int
    interval_hours: int
    failed_runs: int
    total_runs: int

    def as_dict(self) -> dict[str, object]:
        return {
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
            "last_success_backup": self.last_success_backup,
            "age_seconds": self.age_seconds,
            "stale": self.stale,
            "max_age_hours": self.max_age_hours,
            "interval_hours": self.interval_hours,
            "failed_runs": self.failed_runs,
            "total_runs": self.total_runs,
        }


async def restore_drill_health(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> RestoreDrillHealth:
    moment = now or datetime.now(UTC)
    last_success = (
        await db.execute(
            select(RestoreDrill)
            .where(RestoreDrill.status == "ok", RestoreDrill.verified.is_(True))
            .order_by(RestoreDrill.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    failed = (
        await db.execute(
            select(func.count()).select_from(RestoreDrill).where(RestoreDrill.status == "failed")
        )
    ).scalar_one()
    total = (await db.execute(select(func.count()).select_from(RestoreDrill))).scalar_one()
    age = None if last_success is None else max(0.0, (moment - last_success.started_at).total_seconds())
    threshold = float(settings.RESTORE_DRILL_MAX_AGE_HOURS * 3600)
    stale = age is None or age > threshold
    return RestoreDrillHealth(
        last_success_at=None if last_success is None else last_success.started_at,
        last_success_backup=None if last_success is None else last_success.source_backup,
        age_seconds=age,
        stale=stale,
        max_age_hours=settings.RESTORE_DRILL_MAX_AGE_HOURS,
        interval_hours=settings.RESTORE_DRILL_INTERVAL_HOURS,
        failed_runs=int(failed),
        total_runs=int(total),
    )


async def check_restore_drill_staleness(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> dict[str, object]:
    """Cảnh báo nếu chưa có drill thành công trong ngưỡng; trả trạng thái + kết quả gửi."""
    health = await restore_drill_health(db, settings, now=now)
    result: dict[str, object] = {"health": health.as_dict(), "alert": None}
    if not health.stale:
        return result

    if health.age_seconds is None:
        title = "Chưa có diễn tập restore thành công nào"
        body = (
            "Không có hàng `restore_drills` nào ở trạng thái `ok` + `verified`.\n\n"
            f"Tổng lượt: {health.total_runs}, thất bại: {health.failed_runs}\n\n"
            "Bật `RESTORE_DRILL_ENABLED=true` (và `BACKUP_DESTINATION`), kiểm tra log "
            "`restore_drill.failed`, rồi chạy `python -m app.restore_drill_worker --once`.\n"
        )
    else:
        days = health.age_seconds / 86400
        title = f"Diễn tập restore quá hạn ({days:.1f} ngày)"
        body = (
            f"Lần diễn tập thành công gần nhất đã {days:.1f} ngày trước "
            f"(ngưỡng {health.max_age_hours} giờ, nhịp mong muốn {health.interval_hours} giờ).\n\n"
            f"Lần cuối: {health.last_success_at.isoformat() if health.last_success_at else '—'}\n"
            f"Bản backup đã kiểm chứng: {health.last_success_backup or '—'}\n"
            f"Tổng lượt: {health.total_runs}, thất bại: {health.failed_runs}\n\n"
            "Nghĩa là chưa có bằng chứng mới rằng bản backup gần nhất phục hồi được. "
            "Kiểm tra scheduler drill, đích backup rồi chạy "
            "`python -m app.restore_drill_worker --once`.\n"
        )

    alert = Alert(
        key="restore.drill_overdue",
        severity="warning",
        title=title,
        body=body,
        context=health.as_dict(),
    )
    result["alert"] = await send_alert(alert, settings, now=now)
    return result


__all__ = ["RestoreDrillHealth", "check_restore_drill_staleness", "restore_drill_health"]
