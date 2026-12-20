"""SYS-05: trạng thái vận hành cho platform admin (backup, restore drill, cảnh báo, bảo trì)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.deps import PlatformAdmin, TenantDb
from app.models.ops import BackupRun, RestoreDrill
from app.services import backup_monitor, maintenance, restore_monitor
from app.services.alerting import recent_alerts
from app.services.storage import storage_health

router = APIRouter(prefix="/admin/ops", tags=["ops"])


class MaintenanceRequest(BaseModel):
    enabled: bool
    minutes: int = Field(default=60, ge=1, le=24 * 60)
    reason: str = Field(default="bảo trì theo lịch", max_length=300)


@router.get("/status")
async def ops_status(
    _admin: PlatformAdmin,
    db: TenantDb,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    health = await backup_monitor.backup_health(db, settings)
    drill_health = await restore_monitor.restore_drill_health(db, settings)
    last_runs = (
        (await db.execute(select(BackupRun).order_by(BackupRun.started_at.desc()).limit(10))).scalars().all()
    )
    drills = (
        (await db.execute(select(RestoreDrill).order_by(RestoreDrill.started_at.desc()).limit(10)))
        .scalars()
        .all()
    )
    storage_ok, storage_detail = await storage_health(settings)
    alerts = await recent_alerts(limit=10)
    return {
        "backup": health.as_dict(),
        "restore_drill": drill_health.as_dict(),
        "backup_runs": [
            {
                "run_id": run.run_id,
                "status": run.status,
                "started_at": run.started_at.isoformat(),
                "duration_seconds": run.duration_seconds,
                "objects": run.object_count,
                "bytes": run.total_bytes,
                "error": run.error,
            }
            for run in last_runs
        ],
        "restore_drills": [
            {
                "run_id": drill.run_id,
                "status": drill.status,
                "source_backup": drill.source_backup,
                "started_at": drill.started_at.isoformat(),
                "duration_seconds": drill.duration_seconds,
                "objects_verified": drill.objects_verified,
                "verified": drill.verified,
                "error": drill.error,
            }
            for drill in drills
        ],
        "storage": {"ok": storage_ok, "detail": storage_detail},
        "alerts": [
            {
                "alert_key": item.alert_key,
                "channel": item.channel,
                "severity": item.severity,
                "ok": item.ok,
                "detail": item.detail,
                "created_at": item.created_at.isoformat(),
            }
            for item in alerts
        ],
        "maintenance": await maintenance.maintenance_state(db, settings),
    }


@router.post("/maintenance")
async def toggle_maintenance(
    payload: MaintenanceRequest,
    _admin: PlatformAdmin,
    db: TenantDb,
) -> dict[str, Any]:
    """Mở/đóng cửa sổ bảo trì; cửa sổ tự hết hạn nên không quên tắt."""
    return await maintenance.set_maintenance(
        db,
        enabled=payload.enabled,
        minutes=payload.minutes,
        reason=payload.reason,
    )
