"""Scheduler diễn tập restore.

Chạy thường trực: `python -m app.restore_drill_worker`
Chạy một lượt: `python -m app.restore_drill_worker --once`

Từ chối chạy ở production trừ khi `RESTORE_DRILL_ALLOW_PRODUCTION=true`; khi `RESTORE_DRILL_ENABLED=false`
tiến trình vẫn sống (không để `restart: unless-stopped` quay vòng) nhưng không làm gì.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import ROLE_WORKER, get_session_factory
from app.services.restore_drill import run_restore_drill
from app.services.restore_monitor import check_restore_drill_staleness

logger = logging.getLogger("app.restore_drill_worker")


async def check_staleness(settings: Settings) -> None:
    """Cảnh báo nếu chưa có drill thành công trong ngưỡng (có cooldown nên gọi mỗi vòng là an toàn)."""
    async with get_session_factory(ROLE_WORKER)() as session:
        result = await check_restore_drill_staleness(session, settings)
    alert = result["alert"]
    if isinstance(alert, dict) and alert.get("sent"):
        logger.warning("restore_drill.stale_alerted", extra={"health": result["health"]})


async def main_loop(interval_hours: int) -> None:
    settings = get_settings()
    if not settings.RESTORE_DRILL_ENABLED:
        logger.warning("restore_drill.disabled", extra={"reason": "RESTORE_DRILL_ENABLED=false"})
        await asyncio.Event().wait()
        return
    if settings.is_production and not settings.RESTORE_DRILL_ALLOW_PRODUCTION:
        logger.error(
            "restore_drill.blocked",
            extra={"reason": "production cần RESTORE_DRILL_ALLOW_PRODUCTION=true"},
        )
        await asyncio.Event().wait()
        return

    interval_seconds = max(1, interval_hours) * 3600
    logger.info(
        "restore_drill.scheduler_started",
        extra={"interval_hours": interval_hours, "destination": settings.BACKUP_DESTINATION},
    )
    while True:
        try:
            result = await run_restore_drill(settings)
            if result["status"] == "failed":
                logger.error("restore_drill.run_failed", extra={"run_id": result["run_id"]})
            await check_staleness(settings)
        except Exception:  # noqa: BLE001 - scheduler phải sống tiếp
            logger.exception("restore_drill.loop_error")
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    settings = get_settings()
    if "--once" in sys.argv:
        result = asyncio.run(run_restore_drill(settings))
        print(f"{result['status']}: {result.get('detail', '')}")
        sys.exit(0 if result["status"] in {"ok", "skipped"} else 1)
    asyncio.run(main_loop(settings.RESTORE_DRILL_INTERVAL_HOURS))
