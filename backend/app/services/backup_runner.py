"""Chạy backup định kỳ: khoá single-flight, logging, cảnh báo khi thất bại, dọn bản cũ.

Một lượt backup = đọc storage → ghi manifest SHA-256 → verify → đẩy sang `BACKUP_DESTINATION`
→ dọn bản cũ hơn `BACKUP_RETENTION_DAYS`. Bất kỳ bước nào lỗi đều ghi log `backup.failed`
và gửi email tới `BACKUP_ALERT_EMAIL` (nếu cấu hình), rồi trả trạng thái `failed`.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.core.config import Settings
from app.db.session import ROLE_WORKER, get_engine
from app.services.backup_destination import (
    parse_destination,
    prune_destination,
    push_backup,
    run_name,
)
from app.services.email import EmailSender, get_email_sender
from app.services.storage import StorageError, get_storage
from app.services.storage_backup import backup_storage, verify_backup

logger = logging.getLogger("app.backup")

# Khoá advisory toàn cụm: hai instance backup không được chạy cùng lúc (tốn quota, ghi trùng).
BACKUP_LOCK_ID = 0x42594A41  # "BYJA"
STATUS_FILE = "last_status.json"


async def _try_lock() -> tuple[Any, bool]:
    """Giữ connection suốt lượt backup vì advisory lock gắn với session."""
    engine = get_engine(ROLE_WORKER)
    connection = await engine.connect()
    try:
        acquired = bool(
            await connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": BACKUP_LOCK_ID})
        )
    except Exception:
        await connection.close()
        raise
    if not acquired:
        await connection.close()
    return connection, acquired


async def _unlock(connection: Any) -> None:
    try:
        await connection.scalar(text("SELECT pg_advisory_unlock(:key)"), {"key": BACKUP_LOCK_ID})
    finally:
        await connection.close()


def _write_status(work_dir: Path, status: dict[str, Any]) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / STATUS_FILE).write_text(json.dumps(status, ensure_ascii=False, indent=2), "utf-8")


async def _alert(settings: Settings, status: dict[str, Any], sender: EmailSender | None) -> None:
    recipient = settings.BACKUP_ALERT_EMAIL.strip()
    if not recipient:
        logger.warning("backup.alert_skipped", extra={"reason": "BACKUP_ALERT_EMAIL rỗng"})
        return
    body = (
        "Backup object storage thất bại.\n\n"
        f"Thời điểm: {status['started_at']}\n"
        f"Mã lượt: {status['run_id']}\n"
        f"Đích: {status['destination']}\n"
        f"Lỗi: {status['error']}\n\n"
        "Báo cáo phân tích vẫn nằm trong storage chính; bản backup này KHÔNG dùng được.\n"
        "Kiểm tra: BACKUP_DESTINATION, credential BACKUP_S3_*, dung lượng đích, rồi chạy lại "
        "`python -m app.backup_worker --once`.\n"
    )
    try:
        email_sender = sender or get_email_sender(settings)
        await email_sender.send(
            to=recipient,
            subject=f"[BINH YOUTUBE] Backup thất bại — {status['run_id']}",
            body=body,
        )
    except Exception as exc:  # noqa: BLE001 - cảnh báo lỗi không được che lỗi backup gốc
        logger.error("backup.alert_failed", extra={"error": str(exc)[:300]})


async def run_backup_once(
    settings: Settings,
    *,
    now: datetime | None = None,
    sender: EmailSender | None = None,
) -> dict[str, Any]:
    """Chạy một lượt backup; luôn trả dict trạng thái (không ném ra ngoài)."""
    moment = now or datetime.now(UTC)
    status: dict[str, Any] = {
        "run_id": run_name(moment),
        "started_at": moment.isoformat(),
        "destination": settings.BACKUP_DESTINATION,
        "status": "running",
    }
    work_root = Path(settings.BACKUP_WORK_DIR).expanduser().resolve()

    connection, acquired = await _try_lock()
    if not acquired:
        logger.info("backup.skipped", extra={"reason": "another run holds the lock"})
        status.update(status="skipped", reason="một lượt backup khác đang chạy")
        return status

    run_dir = work_root / status["run_id"]
    try:
        destination = parse_destination(settings.BACKUP_DESTINATION)
        backend = get_storage(settings)

        manifest = await backup_storage(backend, run_dir)
        verification = await verify_backup(run_dir)
        if not verification["ok"]:
            raise StorageError(
                f"backup không toàn vẹn: thiếu {len(verification['missing'])}, "
                f"hỏng {len(verification['corrupted'])}"
            )
        pushed = await push_backup(settings, destination, run_dir)
        pruned = await prune_destination(
            settings, destination, keep_days=settings.BACKUP_RETENTION_DAYS, now=moment
        )

        status.update(
            status="ok",
            finished_at=datetime.now(UTC).isoformat(),
            object_count=manifest["object_count"],
            total_bytes=manifest["total_bytes"],
            destination_kind=pushed["kind"],
            destination_location=pushed["location"],
            files_pushed=pushed["files"],
            removed_runs=pruned["removed_runs"],
            kept_runs=pruned["kept_runs"],
        )
        logger.info(
            "backup.ok",
            extra={
                "run_id": status["run_id"],
                "objects": manifest["object_count"],
                "bytes": manifest["total_bytes"],
                "destination": pushed["location"],
                "pruned": len(pruned["removed_runs"]),
            },
        )
    except Exception as exc:  # noqa: BLE001 - một lượt lỗi không được làm chết scheduler
        status.update(
            status="failed",
            finished_at=datetime.now(UTC).isoformat(),
            error=f"{type(exc).__name__}: {exc}"[:500],
        )
        logger.error(
            "backup.failed",
            extra={
                "run_id": status["run_id"],
                "error": status["error"],
                "destination": status["destination"],
            },
        )
        await _alert(settings, status, sender)
    finally:
        await _unlock(connection)

    try:
        _write_status(work_root, status)
    except OSError as exc:
        logger.warning("backup.status_write_failed", extra={"error": str(exc)})
    return status


__all__ = ["BACKUP_LOCK_ID", "run_backup_once"]
