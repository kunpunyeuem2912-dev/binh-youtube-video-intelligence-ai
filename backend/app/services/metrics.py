"""Prometheus metrics cho vận hành backup/restore/readiness.

Không dùng thư viện ngoài: số liệu được tính từ database (`backup_runs`, `restore_drills`,
`alert_deliveries`) tại thời điểm scrape và render theo Prometheus text exposition format
(`text/plain; version=0.0.4`). Cách này tránh phải đồng bộ counter giữa nhiều tiến trình
(api/worker/backup/restore-drill) — mọi tiến trình đọc cùng một nguồn sự thật.

Metric chính:

- `byvia_backup_age_seconds`: tuổi bản backup thành công gần nhất (NaN nếu chưa có).
- `byvia_backup_stale`: 1 nếu tuổi > `BACKUP_MAX_AGE_HOURS`.
- `byvia_backup_runs_total{status=...}`: số lượt theo trạng thái.
- `byvia_backup_failures_total`: số lượt `failed`.
- `byvia_backup_last_run_seconds{phase="duration|started|finished"}`.
- `byvia_backup_last_object_count`, `byvia_backup_last_total_bytes`.
- `byvia_restore_drill_age_seconds`, `byvia_restore_drill_duration_seconds{result=...}`,
  `byvia_restore_drill_last_objects_verified`, `byvia_restore_drill_failures_total`.
- `byvia_alert_deliveries_total{channel,ok}` và `byvia_alert_last_delivery_age_seconds`.
- `byvia_readiness_tier{tier="database|storage"}` từ lần probe gần nhất (xem `ops_status`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.ops import AlertDelivery, BackupRun, RestoreDrill


@dataclass
class MetricSample:
    name: str
    help: str
    kind: str  # gauge | counter
    value: float
    labels: dict[str, str] = field(default_factory=dict)

    def render(self) -> str:
        labels = ",".join(f'{key}="{_escape(value)}"' for key, value in sorted(self.labels.items()))
        suffix = f"{{{labels}}}" if labels else ""
        if math.isnan(self.value):
            return f"{self.name}{suffix} NaN"
        if self.value == int(self.value):
            return f"{self.name}{suffix} {int(self.value)}"
        return f"{self.name}{suffix} {self.value}"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render(samples: list[MetricSample]) -> str:
    """Render text exposition; gộp HELP/TYPE một lần cho mỗi metric name."""
    lines: list[str] = []
    seen: set[str] = set()
    for sample in samples:
        if sample.name not in seen:
            lines.append(f"# HELP {sample.name} {sample.help}")
            lines.append(f"# TYPE {sample.name} {sample.kind}")
            seen.add(sample.name)
        lines.append(sample.render())
    return "\n".join(lines) + "\n"


async def collect(db: AsyncSession, settings: Settings, now: datetime | None = None) -> list[MetricSample]:
    moment = now or datetime.now(UTC)
    samples: list[MetricSample] = []

    status_rows = (await db.execute(select(BackupRun.status, func.count()).group_by(BackupRun.status))).all()
    counts = {status: int(total) for status, total in status_rows}
    # Luôn expose đủ trạng thái: series biến mất khi count = 0 làm alert `absent()` hiểu sai.
    for status in sorted({"ok", "failed", "skipped"} | set(counts)):
        samples.append(
            MetricSample(
                "byvia_backup_runs_total",
                "Số lượt backup theo trạng thái (ok, failed, skipped).",
                "counter",
                float(counts.get(status, 0)),
                {"status": status},
            )
        )
    samples.append(
        MetricSample(
            "byvia_backup_failures_total",
            "Số lượt backup thất bại.",
            "counter",
            float(counts.get("failed", 0)),
        )
    )

    last_ok = (
        await db.execute(
            select(BackupRun).where(BackupRun.status == "ok").order_by(BackupRun.started_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    age = math.nan if last_ok is None else max(0.0, (moment - last_ok.started_at).total_seconds())
    samples.append(
        MetricSample(
            "byvia_backup_age_seconds",
            "Tuổi bản backup thành công gần nhất (giây); NaN nếu chưa có bản nào.",
            "gauge",
            age,
        )
    )
    max_age = float(settings.BACKUP_MAX_AGE_HOURS * 3600)
    # Không có bản backup nào cũng là "quá hạn": đừng để 0 che mất sự cố.
    stale = 1.0 if math.isnan(age) or age > max_age else 0.0
    samples.append(
        MetricSample(
            "byvia_backup_stale",
            "1 nếu tuổi backup vượt BACKUP_MAX_AGE_HOURS.",
            "gauge",
            stale,
        )
    )

    last_any = (
        await db.execute(select(BackupRun).order_by(BackupRun.started_at.desc()).limit(1))
    ).scalar_one_or_none()
    if last_any is not None:
        started_age = max(0.0, (moment - last_any.started_at).total_seconds())
        samples.append(
            MetricSample(
                "byvia_backup_last_run_age_seconds",
                "Tuổi lượt backup gần nhất (bất kể trạng thái).",
                "gauge",
                started_age,
            )
        )
        samples.append(
            MetricSample(
                "byvia_backup_last_run_duration_seconds",
                "Thời lượng lượt backup gần nhất.",
                "gauge",
                float(last_any.duration_seconds or 0.0),
            )
        )
        samples.append(
            MetricSample(
                "byvia_backup_last_object_count",
                "Số object của lượt backup gần nhất.",
                "gauge",
                float(last_any.object_count or 0),
            )
        )
        samples.append(
            MetricSample(
                "byvia_backup_last_total_bytes",
                "Tổng byte của lượt backup gần nhất.",
                "gauge",
                float(last_any.total_bytes or 0),
            )
        )

    drill_rows = (
        await db.execute(select(RestoreDrill.status, func.count()).group_by(RestoreDrill.status))
    ).all()
    drill_counts = {status: int(total) for status, total in drill_rows}
    for status in sorted({"ok", "failed", "skipped"} | set(drill_counts)):
        samples.append(
            MetricSample(
                "byvia_restore_drills_total",
                "Số lượt diễn tập restore theo trạng thái.",
                "counter",
                float(drill_counts.get(status, 0)),
                {"status": status},
            )
        )
    samples.append(
        MetricSample(
            "byvia_restore_drill_failures_total",
            "Số lượt diễn tập restore thất bại.",
            "counter",
            float(drill_counts.get("failed", 0)),
        )
    )

    last_drill = (
        await db.execute(select(RestoreDrill).order_by(RestoreDrill.started_at.desc()).limit(1))
    ).scalar_one_or_none()
    if last_drill is None:
        # Vẫn expose series (NaN) để dashboard/alert không thấy "metric biến mất".
        samples.append(
            MetricSample(
                "byvia_restore_drill_age_seconds",
                "Tuổi lần diễn tập restore gần nhất (giây); NaN nếu chưa có.",
                "gauge",
                math.nan,
            )
        )
        samples.append(
            MetricSample(
                "byvia_restore_drill_last_duration_seconds",
                "Thời lượng lần diễn tập restore gần nhất.",
                "gauge",
                math.nan,
                {"result": "none"},
            )
        )
        samples.append(
            MetricSample(
                "byvia_restore_drill_last_objects_verified",
                "Số object đã xác minh SHA-256 ở lần diễn tập gần nhất.",
                "gauge",
                math.nan,
            )
        )
    else:
        samples.append(
            MetricSample(
                "byvia_restore_drill_age_seconds",
                "Tuổi lần diễn tập restore gần nhất (giây); NaN nếu chưa có.",
                "gauge",
                max(0.0, (moment - last_drill.started_at).total_seconds()),
            )
        )
        samples.append(
            MetricSample(
                "byvia_restore_drill_last_duration_seconds",
                "Thời lượng lần diễn tập restore gần nhất.",
                "gauge",
                float(last_drill.duration_seconds or 0.0),
                {"result": last_drill.status},
            )
        )
        samples.append(
            MetricSample(
                "byvia_restore_drill_last_objects_verified",
                "Số object đã xác minh SHA-256 ở lần diễn tập gần nhất.",
                "gauge",
                float(last_drill.objects_verified or 0),
            )
        )

    alert_rows = (
        await db.execute(
            select(AlertDelivery.channel, AlertDelivery.ok, func.count()).group_by(
                AlertDelivery.channel, AlertDelivery.ok
            )
        )
    ).all()
    for channel, ok, total in alert_rows:
        samples.append(
            MetricSample(
                "byvia_alert_deliveries_total",
                "Số lần gửi cảnh báo theo kênh và kết quả.",
                "counter",
                float(total),
                {"channel": channel, "ok": "true" if ok else "false"},
            )
        )
    last_alert = (
        await db.execute(select(AlertDelivery).order_by(AlertDelivery.created_at.desc()).limit(1))
    ).scalar_one_or_none()
    if last_alert is not None:
        samples.append(
            MetricSample(
                "byvia_alert_last_delivery_age_seconds",
                "Tuổi lần gửi cảnh báo gần nhất.",
                "gauge",
                max(0.0, (moment - last_alert.created_at).total_seconds()),
            )
        )

    return samples


__all__ = ["MetricSample", "collect", "render"]
