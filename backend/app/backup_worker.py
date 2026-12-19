"""Scheduler backup object storage.

Chạy thường trực: `python -m app.backup_worker`
Chạy một lượt (cron ngoài): `python -m app.backup_worker --once`
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import ROLE_WORKER, get_session_factory
from app.services.backup_monitor import check_backup_staleness
from app.services.backup_runner import run_backup_once

logger = logging.getLogger("app.backup_worker")


async def check_staleness(settings: Settings) -> None:
    """Cảnh báo nếu tuổi backup vượt ngưỡng (có cooldown nên gọi mỗi vòng là an toàn)."""
    async with get_session_factory(ROLE_WORKER)() as session:
        result = await check_backup_staleness(session, settings)
    alert = result["alert"]
    if isinstance(alert, dict) and alert.get("sent"):
        logger.warning("backup.stale_alerted", extra={"health": result["health"]})


async def main_loop(interval_hours: int) -> None:
    settings = get_settings()
    if not settings.BACKUP_ENABLED:
        # Thoát sẽ khiến `restart: unless-stopped` khởi động lại liên tục; giữ container
        # sống nhưng không backup cho tới khi bật BACKUP_ENABLED.
        logger.warning("backup.disabled", extra={"reason": "BACKUP_ENABLED=false"})
        await asyncio.Event().wait()
        return
    interval_seconds = max(1, interval_hours) * 3600
    logger.info(
        "backup.scheduler_started",
        extra={"interval_hours": interval_hours, "destination": settings.BACKUP_DESTINATION},
    )
    while True:
        try:
            status = await run_backup_once(settings)
            if status["status"] == "failed":
                logger.error("backup.run_failed", extra={"run_id": status["run_id"]})
            await check_staleness(settings)
        except Exception:  # noqa: BLE001 - scheduler phải sống tiếp
            logger.exception("backup.loop_error")
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    settings = get_settings()
    if "--once" in sys.argv:
        result = asyncio.run(run_backup_once(settings))
        print(f"{result['status']}: {result.get('error', result.get('destination_location', ''))}")
        sys.exit(0 if result["status"] in {"ok", "skipped"} else 1)
    asyncio.run(main_loop(settings.BACKUP_INTERVAL_HOURS))
