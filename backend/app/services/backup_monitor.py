"""Theo dõi tuổi bản backup và cảnh báo khi quá hạn (`BACKUP_MAX_AGE_HOURS`).

Nguồn sự thật là bảng `backup_runs` (mỗi lượt backup ghi một hàng). Nếu bảng trống (chưa từng
chạy hoặc migration mới), tuổi được coi là "không xác định" và mức `critical` được cảnh báo —
im lặng vì "chưa có dữ liệu" là kiểu hỏng tệ nhất của monitoring.

Cảnh báo có cooldown theo `alert_key` (xem `alerting.send_alert`), nên một sự cố kéo dài không
làm ngập kênh nhận.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.ops import BackupRun
from app.services.alerting import Alert, send_alert

logger = logging.getLogger("app.backup_monitor")


@dataclass(frozen=True)
class BackupHealth:
    last_success_at: datetime | None
    age_seconds: float | None
    stale: bool
    max_age_hours: int
    failed_runs: int
    total_runs: int

    def as_dict(self) -> dict[str, object]:
        return {
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
            "age_seconds": self.age_seconds,
            "stale": self.stale,
            "max_age_hours": self.max_age_hours,
            "failed_runs": self.failed_runs,
            "total_runs": self.total_runs,
        }


async def backup_health(db: AsyncSession, settings: Settings, *, now: datetime | None = None) -> BackupHealth:
    moment = now or datetime.now(UTC)
    last_success = (
        await db.execute(
            select(BackupRun.started_at)
            .where(BackupRun.status == "ok")
            .order_by(BackupRun.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    failed = (
        await db.execute(select(func.count()).select_from(BackupRun).where(BackupRun.status == "failed"))
    ).scalar_one()
    total = (await db.execute(select(func.count()).select_from(BackupRun))).scalar_one()
    age = None if last_success is None else max(0.0, (moment - last_success).total_seconds())
    threshold = float(settings.BACKUP_MAX_AGE_HOURS * 3600)
    stale = age is None or age > threshold
    return BackupHealth(
        last_success_at=last_success,
        age_seconds=age,
        stale=stale,
        max_age_hours=settings.BACKUP_MAX_AGE_HOURS,
        failed_runs=int(failed),
        total_runs=int(total),
    )


async def check_backup_staleness(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> dict[str, object]:
    """Kiểm tra tuổi backup và gửi cảnh báo nếu quá hạn; trả trạng thái + kết quả gửi."""
    health = await backup_health(db, settings, now=now)
    result: dict[str, object] = {"health": health.as_dict(), "alert": None}
    if not health.stale:
        return result

    if health.age_seconds is None:
        body = (
            "Chưa có bản backup thành công nào trong `backup_runs`.\n\n"
            "Kiểm tra: BACKUP_ENABLED, BACKUP_DESTINATION, log của service backup "
            "(`backup.failed`), rồi chạy `python -m app.backup_worker --once`.\n"
        )
        title = "Chưa có bản backup nào"
    else:
        hours = health.age_seconds / 3600
        body = (
            f"Bản backup thành công gần nhất đã {hours:.1f} giờ trước "
            f"(ngưỡng {health.max_age_hours} giờ).\n\n"
            f"Lần cuối: {health.last_success_at.isoformat() if health.last_success_at else '—'}\n"
            f"Tổng lượt: {health.total_runs}, thất bại: {health.failed_runs}\n\n"
            "Kiểm tra scheduler backup, đích ngoài và log `backup.failed`; "
            "chạy lại `python -m app.backup_worker --once` sau khi sửa.\n"
        )
        title = f"Backup quá hạn ({hours:.1f} giờ)"

    alert = Alert(
        key="backup.stale",
        severity="critical",
        title=title,
        body=body,
        context=health.as_dict(),
    )
    result["alert"] = await send_alert(alert, settings, now=now)
    return result


__all__ = ["BackupHealth", "backup_health", "check_backup_staleness"]
