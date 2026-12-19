"""SYS-02 mở rộng: readiness phản ánh cửa sổ bảo trì và tự cảnh báo khi storage hỏng.

Storage hỏng ở đây là sự cố hạ tầng (bucket mất, hết quyền, đĩa đầy) — không tự khỏi. Cảnh báo
được gửi kèm cooldown để không lặp mỗi 15 giây Prometheus scrape.
"""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.db.session import ROLE_WORKER, get_session_factory
from app.services import maintenance
from app.services.alerting import Alert, send_alert

logger = logging.getLogger("app.health")


async def maintenance_window(settings: Settings) -> dict[str, object]:
    """Đọc cờ bảo trì bằng session riêng; lỗi DB không được biến readiness thành 500."""
    try:
        async with get_session_factory(ROLE_WORKER)() as session:
            return await maintenance.maintenance_state(session, settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("health.maintenance_check_failed", extra={"error": str(exc)[:200]})
        return {"enabled": False, "source": None, "reason": None, "until": None}


async def alert_storage_failure(settings: Settings, detail: str | None) -> None:
    alert = Alert(
        key="storage.unavailable",
        severity="critical",
        title="Object storage không dùng được",
        body=(
            "Readiness báo storage lỗi: mọi analysis sẽ không ghi được báo cáo.\n\n"
            f"Chi tiết: {detail or 'không có'}\n\n"
            "Kiểm tra: STORAGE_BACKEND, STORAGE_S3_BUCKET/credential, quyền ghi, dung lượng đĩa.\n"
        ),
        context={"detail": detail},
    )
    await send_alert(alert, settings)


__all__ = ["alert_storage_failure", "maintenance_window"]
