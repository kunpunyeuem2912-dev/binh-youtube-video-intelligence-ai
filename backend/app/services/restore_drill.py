"""Diễn tập restore tự động: tải bản backup mới nhất về thư mục tạm và xác minh SHA-256.

Mục tiêu là chứng minh **bản backup dùng được**, không chỉ tồn tại: mỗi lượt drill tải toàn bộ
object của bản backup gần nhất từ đích ngoài, đối chiếu hash/kích thước với manifest, ghi kết quả
vào `restore_drills` (thời lượng, số object, số object xác minh) rồi xoá thư mục tạm.

An toàn:

- Chỉ ghi vào `RESTORE_DRILL_WORK_DIR`, không ghi đè storage chính và không đụng dữ liệu tenant.
- Từ chối chạy ở `APP_ENV=production` trừ khi `RESTORE_DRILL_ALLOW_PRODUCTION=true`.
- Thất bại (không tải được, hash lệch, manifest thiếu) → ghi `failed` + gửi cảnh báo đa kênh.
"""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import ROLE_WORKER, get_session_factory
from app.models.ops import RestoreDrill
from app.services.alerting import Alert, send_alert
from app.services.backup_destination import download_run, list_runs, parse_destination, run_moment
from app.services.storage_backup import verify_backup, verify_restored_tree

logger = logging.getLogger("app.restore_drill")


@dataclass(frozen=True)
class DrillOutcome:
    status: str
    run_id: str
    source: str
    detail: str
    duration_seconds: float
    objects_restored: int = 0
    bytes_restored: int = 0
    objects_verified: int = 0
    verified: bool = False
    source_backup: str | None = None


def _dir_size(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def _cleanup_old(work_root: Path, keep: int) -> None:
    if keep < 0:
        return
    drills = sorted(
        (entry for entry in work_root.iterdir() if entry.is_dir() and entry.name.startswith("drill-")),
        reverse=True,
    )
    for entry in drills[keep:]:
        shutil.rmtree(entry, ignore_errors=True)


async def _record(
    session_factory: async_sessionmaker[AsyncSession], outcome: DrillOutcome, started_at: datetime
) -> None:
    async with session_factory() as session:
        session.add(
            RestoreDrill(
                run_id=outcome.run_id,
                source=outcome.source,
                source_backup=outcome.source_backup,
                status=outcome.status,
                started_at=started_at,
                finished_at=datetime.now(UTC),
                duration_seconds=outcome.duration_seconds,
                objects_restored=outcome.objects_restored,
                bytes_restored=outcome.bytes_restored,
                objects_verified=outcome.objects_verified,
                verified=outcome.verified,
                error=None if outcome.status == "ok" else outcome.detail[:500],
            )
        )
        await session.commit()


async def _alert_failure(settings: Settings, outcome: DrillOutcome) -> None:
    alert = Alert(
        key="restore.drill_failed",
        severity="critical",
        title=f"Diễn tập restore thất bại — {outcome.run_id}",
        body=(
            "Diễn tập restore tự động không xác minh được bản backup.\n\n"
            f"Bản backup: {outcome.run_id}\n"
            f"Đích: {outcome.source}\n"
            f"Thời lượng: {outcome.duration_seconds:.1f}s\n"
            f"Lỗi: {outcome.detail}\n\n"
            "Bản backup này KHÔNG được coi là dùng được để phục hồi. Kiểm tra đích backup, "
            "dung lượng, quyền đọc và chạy lại drill."
        ),
        context={"run_id": outcome.run_id, "source": outcome.source},
    )
    await send_alert(alert, settings)


async def run_restore_drill(
    settings: Settings,
    *,
    now: datetime | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict[str, Any]:
    """Chạy một lượt diễn tập restore; luôn trả dict, không ném lỗi ra ngoài."""
    moment = now or datetime.now(UTC)
    factory = session_factory or get_session_factory(ROLE_WORKER)
    run_id = f"drill-{moment.strftime('%Y%m%dT%H%M%SZ')}"
    work_root = Path(settings.RESTORE_DRILL_WORK_DIR).expanduser().resolve()
    started = time.perf_counter()
    source = settings.BACKUP_DESTINATION
    outcome: DrillOutcome

    if settings.is_production and not settings.RESTORE_DRILL_ALLOW_PRODUCTION:
        outcome = DrillOutcome(
            status="skipped",
            run_id=run_id,
            source=source,
            detail="APP_ENV=production và RESTORE_DRILL_ALLOW_PRODUCTION=false",
            duration_seconds=0.0,
        )
        logger.warning("restore_drill.skipped", extra={"reason": outcome.detail})
        await _record(factory, outcome, moment)
        return outcome.__dict__

    target = work_root / run_id
    # Giữ lại bản backup đã chọn để hàng `failed` vẫn có dấu vết đối chiếu.
    source_backup: str | None = None
    try:
        destination = parse_destination(source)
        runs = await list_runs(settings, destination)
        if not runs:
            raise RuntimeError(f"không có bản backup nào ở {source}")
        latest = runs[0]
        source_backup = latest
        downloaded = await download_run(settings, destination, latest, target)
        report = await verify_backup(target)
        integrity = await verify_restored_tree(target)
        size = _dir_size(target)
        duration = time.perf_counter() - started
        if not report["ok"]:
            raise RuntimeError(
                f"backup không toàn vẹn: thiếu {len(report['missing'])}, hỏng {len(report['corrupted'])}"
            )
        if not integrity["ok"]:
            raise RuntimeError(
                "dữ liệu sau restore không toàn vẹn: "
                f"thiếu {len(integrity['missing'])}, hỏng {len(integrity['corrupted'])}, "
                f"thừa {len(integrity['unexpected'])}, "
                f"byte {integrity['actual_bytes']}/{integrity['declared_bytes']}, "
                f"manifest nhất quán: {integrity['manifest_consistent']}"
            )
        outcome = DrillOutcome(
            status="ok",
            run_id=run_id,
            source=source,
            detail=(
                f"backup {latest}: {integrity['object_count']} object khớp SHA-256, "
                f"{integrity['actual_bytes']} byte khớp manifest trong {duration:.1f}s"
            ),
            duration_seconds=round(duration, 3),
            objects_restored=int(downloaded["files"]),
            bytes_restored=size,
            objects_verified=int(integrity["object_count"]),
            verified=True,
            source_backup=latest,
        )
        logger.info(
            "restore_drill.ok",
            extra={
                "drill_id": run_id,
                "backup": latest,
                "objects": outcome.objects_verified,
                "bytes": size,
                "duration_seconds": outcome.duration_seconds,
            },
        )
    except Exception as exc:  # noqa: BLE001 - drill lỗi phải được ghi nhận, không làm chết scheduler
        duration = time.perf_counter() - started
        outcome = DrillOutcome(
            status="failed",
            run_id=run_id,
            source=source,
            detail=f"{type(exc).__name__}: {exc}"[:500],
            duration_seconds=round(duration, 3),
            source_backup=source_backup,
        )
        logger.error("restore_drill.failed", extra={"error": outcome.detail, "source": source})
        await _alert_failure(settings, outcome)
    finally:
        shutil.rmtree(target, ignore_errors=True)
        try:
            work_root.mkdir(parents=True, exist_ok=True)
            _cleanup_old(work_root, settings.RESTORE_DRILL_KEEP_DIRS)
        except OSError as exc:
            logger.warning("restore_drill.cleanup_failed", extra={"error": str(exc)})

    await _record(factory, outcome, moment)
    return outcome.__dict__


def latest_backup_moment(runs: list[str]) -> datetime | None:
    for name in runs:
        moment = run_moment(name)
        if moment is not None:
            return moment
    return None


__all__ = ["DrillOutcome", "latest_backup_moment", "run_restore_drill"]
