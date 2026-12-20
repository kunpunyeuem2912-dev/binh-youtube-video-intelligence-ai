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
  `byvia_restore_drill_last_objects_verified`, `byvia_restore_drill_failures_total`,
  `byvia_restore_drill_last_success_age_seconds`, `byvia_restore_drill_stale`.
- `byvia_alert_deliveries_total{channel,ok}` và `byvia_alert_last_delivery_age_seconds`.
- `byvia_db_up`, `byvia_db_probe_duration_seconds`: probe `SELECT 1` ngay tại lần scrape.
- `byvia_storage_up`, `byvia_storage_probe_duration_seconds`: probe storage (có cache
  `STORAGE_HEALTH_CACHE_SECONDS` để không gọi S3 mỗi 15 giây).
- `byvia_backup_duration_total_seconds{status}`, `byvia_backup_bytes_total`,
  `byvia_backup_objects_total`, `byvia_restore_drill_duration_total_seconds{status}`: tổng luỹ kế để
  tính trung bình bằng `rate()`.
- `byvia_http_requests_total{method,route,status}`, histogram
  `byvia_http_request_duration_seconds{method,route}`, `byvia_http_in_flight`,
  `byvia_http_metrics_overflow_series`: đo trong tiến trình (xem `request_metrics.py`).
- `byvia_build_info{version,python,env}`, `byvia_process_start_time_seconds`,
  `byvia_process_uptime_seconds`, `byvia_process_resident_memory_bytes`,
  `byvia_process_cpu_seconds_total`, `byvia_process_open_fds`.
- `byvia_metrics_db_error`: 1 khi không đọc được DB ở lần scrape này (các series từ DB bị bỏ qua,
  không ghi 0 để tránh che sự cố).

Khi DB lỗi, `/metrics` **vẫn trả 200** với `byvia_db_up 0`: nếu endpoint chết theo DB thì Prometheus
mất luôn khả năng báo "DB đang chết".
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import platform
import resource
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import APP_VERSION
from app.core.config import Settings, get_settings
from app.models.ops import AlertDelivery, BackupRun, RestoreDrill
from app.services import request_metrics
from app.services.storage import storage_health

logger = logging.getLogger("app.metrics")
PROCESS_STARTED = time.time()


@dataclass
class MetricSample:
    name: str
    help: str
    kind: str  # gauge | counter | histogram
    value: float
    labels: dict[str, str] = field(default_factory=dict)
    # Histogram: `_bucket`/`_sum`/`_count` cùng một family, HELP/TYPE chỉ in một lần theo tên family.
    family: str | None = None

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
    """Render text exposition; gộp HELP/TYPE một lần cho mỗi family."""
    lines: list[str] = []
    seen: set[str] = set()
    for sample in samples:
        family = sample.family or sample.name
        if family not in seen:
            lines.append(f"# HELP {family} {sample.help}")
            lines.append(f"# TYPE {family} {sample.kind}")
            seen.add(family)
        lines.append(sample.render())
    return "\n".join(lines) + "\n"


async def _db_samples(db: AsyncSession, settings: Settings, moment: datetime) -> list[MetricSample]:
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

    last_success_drill = (
        await db.execute(
            select(RestoreDrill)
            .where(RestoreDrill.status == "ok", RestoreDrill.verified.is_(True))
            .order_by(RestoreDrill.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    success_age = (
        math.nan
        if last_success_drill is None
        else max(0.0, (moment - last_success_drill.started_at).total_seconds())
    )
    samples.append(
        MetricSample(
            "byvia_restore_drill_last_success_age_seconds",
            "Tuổi lần diễn tập restore THÀNH CÔNG gần nhất (giây); NaN nếu chưa có.",
            "gauge",
            success_age,
        )
    )
    # Chưa từng có drill thành công cũng là "quá hạn": 0 không được che mất sự cố.
    drill_max_age = float(settings.RESTORE_DRILL_MAX_AGE_HOURS * 3600)
    samples.append(
        MetricSample(
            "byvia_restore_drill_stale",
            "1 nếu chưa có diễn tập restore thành công trong RESTORE_DRILL_MAX_AGE_HOURS.",
            "gauge",
            1.0 if math.isnan(success_age) or success_age > drill_max_age else 0.0,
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

    backup_totals = (
        await db.execute(
            select(
                BackupRun.status,
                func.coalesce(func.sum(BackupRun.duration_seconds), 0.0),
                func.coalesce(func.sum(BackupRun.total_bytes), 0),
                func.coalesce(func.sum(BackupRun.object_count), 0),
            ).group_by(BackupRun.status)
        )
    ).all()
    for status, duration_sum, bytes_sum, objects_sum in backup_totals:
        samples.append(
            MetricSample(
                "byvia_backup_duration_total_seconds",
                "Tổng thời lượng backup luỹ kế theo trạng thái.",
                "counter",
                float(duration_sum),
                {"status": status},
            )
        )
        samples.append(
            MetricSample(
                "byvia_backup_bytes_total",
                "Tổng byte đã backup luỹ kế theo trạng thái.",
                "counter",
                float(bytes_sum),
                {"status": status},
            )
        )
        samples.append(
            MetricSample(
                "byvia_backup_objects_total",
                "Tổng số object đã backup luỹ kế theo trạng thái.",
                "counter",
                float(objects_sum),
                {"status": status},
            )
        )

    drill_totals = (
        await db.execute(
            select(
                RestoreDrill.status,
                func.coalesce(func.sum(RestoreDrill.duration_seconds), 0.0),
            ).group_by(RestoreDrill.status)
        )
    ).all()
    for status, duration_sum in drill_totals:
        samples.append(
            MetricSample(
                "byvia_restore_drill_duration_total_seconds",
                "Tổng thời lượng diễn tập restore luỹ kế theo trạng thái.",
                "counter",
                float(duration_sum),
                {"status": status},
            )
        )

    alert_failures = int(
        (
            await db.execute(
                select(func.count()).select_from(AlertDelivery).where(AlertDelivery.ok.is_(False))
            )
        ).scalar_one()
    )
    samples.append(
        MetricSample(
            "byvia_alert_failures_total",
            "Số lần gửi cảnh báo thất bại trên mọi kênh.",
            "counter",
            float(alert_failures),
        )
    )

    return samples


async def _db_probe(db: AsyncSession) -> tuple[bool, float]:
    """`SELECT 1` thật; lỗi thì rollback để session không ở trạng thái failed."""
    started = time.perf_counter()
    try:
        await db.execute(text("SELECT 1"))
        return True, time.perf_counter() - started
    except Exception as exc:  # noqa: BLE001 - probe phải nuốt lỗi để /metrics còn trả lời
        logger.warning("metrics.db_probe_failed", extra={"error": str(exc)[:200]})
        with contextlib.suppress(Exception):
            await db.rollback()
        return False, time.perf_counter() - started


def _process_samples(settings: Settings, moment: datetime) -> list[MetricSample]:
    uptime = max(0.0, moment.timestamp() - PROCESS_STARTED)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    cpu_seconds = usage.ru_utime + usage.ru_stime
    samples = [
        MetricSample(
            "byvia_build_info",
            "Thông tin bản chạy (luôn bằng 1).",
            "gauge",
            1.0,
            {
                "version": APP_VERSION,
                "python": platform.python_version(),
                "env": str(settings.APP_ENV),
            },
        ),
        MetricSample(
            "byvia_process_start_time_seconds",
            "Thời điểm tiến trình khởi động (epoch giây).",
            "gauge",
            PROCESS_STARTED,
        ),
        MetricSample(
            "byvia_process_uptime_seconds",
            "Thời gian tiến trình đã chạy.",
            "gauge",
            uptime,
        ),
        MetricSample(
            "byvia_process_resident_memory_bytes",
            "Bộ nhớ thường trú của tiến trình (max RSS theo getrusage).",
            "gauge",
            float(usage.ru_maxrss * 1024),
        ),
        MetricSample(
            "byvia_process_cpu_seconds_total",
            "Tổng thời gian CPU đã dùng (user + system).",
            "counter",
            float(cpu_seconds),
        ),
    ]
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError):
            samples.append(
                MetricSample(
                    "byvia_process_open_fds",
                    "Số file descriptor đang mở.",
                    "gauge",
                    float(len(os.listdir("/proc/self/fd"))),
                )
            )
    return samples


def _http_samples() -> list[MetricSample]:
    settings = get_settings()
    enabled = settings.METRICS_HTTP_SERIES
    samples: list[MetricSample] = [
        MetricSample(
            "byvia_http_metrics_enabled",
            "1 nếu series HTTP đang bật (chỉ đúng khi API chạy một worker).",
            "gauge",
            1.0 if enabled else 0.0,
            {"workers": str(settings.WEB_CONCURRENCY)},
        )
    ]
    if not enabled:
        return samples
    requests, durations = request_metrics.snapshot()
    for request_series in requests:
        samples.append(
            MetricSample(
                "byvia_http_requests_total",
                "Số request HTTP theo method, route template và mã trạng thái.",
                "counter",
                float(request_series.count),
                {
                    "method": request_series.method,
                    "route": request_series.route,
                    "status": request_series.status,
                },
            )
        )
    help_text = "Phân bố độ trễ request HTTP (giây) theo method và route template."
    for duration_series in durations:
        labels = {"method": duration_series.method, "route": duration_series.route}
        for bound, count in zip(request_metrics.BUCKETS, duration_series.buckets, strict=True):
            samples.append(
                MetricSample(
                    "byvia_http_request_duration_seconds_bucket",
                    help_text,
                    "histogram",
                    float(count),
                    {**labels, "le": f"{bound:g}"},
                    family="byvia_http_request_duration_seconds",
                )
            )
        samples.append(
            MetricSample(
                "byvia_http_request_duration_seconds_bucket",
                help_text,
                "histogram",
                float(duration_series.total),
                {**labels, "le": "+Inf"},
                family="byvia_http_request_duration_seconds",
            )
        )
        samples.append(
            MetricSample(
                "byvia_http_request_duration_seconds_sum",
                help_text,
                "histogram",
                duration_series.sum_seconds,
                labels,
                family="byvia_http_request_duration_seconds",
            )
        )
        samples.append(
            MetricSample(
                "byvia_http_request_duration_seconds_count",
                help_text,
                "histogram",
                float(duration_series.total),
                labels,
                family="byvia_http_request_duration_seconds",
            )
        )
    samples.append(
        MetricSample(
            "byvia_http_in_flight",
            "Số request đang xử lý tại thời điểm scrape.",
            "gauge",
            float(request_metrics.in_flight()),
        )
    )
    samples.append(
        MetricSample(
            "byvia_http_metrics_overflow_series",
            "Số series HTTP bị gộp vào route=__other__ do chạm trần cardinality.",
            "counter",
            float(request_metrics.overflow_series()),
        )
    )
    return samples


async def collect(db: AsyncSession, settings: Settings, now: datetime | None = None) -> list[MetricSample]:
    """Thu thập toàn bộ metric; lỗi DB/storage không được làm hỏng endpoint."""
    moment = now or datetime.now(UTC)
    samples = _process_samples(settings, moment)

    started = time.perf_counter()
    try:
        storage_ok, _detail = await storage_health(settings)
    except Exception as exc:  # noqa: BLE001 - probe hỏng vẫn phải render
        logger.warning("metrics.storage_probe_failed", extra={"error": str(exc)[:200]})
        storage_ok = False
    storage_seconds = time.perf_counter() - started
    samples.append(
        MetricSample(
            "byvia_storage_up",
            "1 nếu storage dùng được (probe thật, có cache).",
            "gauge",
            1.0 if storage_ok else 0.0,
        )
    )
    samples.append(
        MetricSample(
            "byvia_storage_probe_duration_seconds",
            "Thời gian probe storage ở lần scrape này (có thể là cache).",
            "gauge",
            storage_seconds,
        )
    )

    db_ok, db_seconds = await _db_probe(db)
    if db_ok:
        try:
            samples.extend(await _db_samples(db, settings, moment))
        except Exception as exc:  # noqa: BLE001 - thiếu số liệu còn hơn mất endpoint
            logger.warning("metrics.db_collect_failed", extra={"error": str(exc)[:200]})
            db_ok = False
    samples.append(
        MetricSample("byvia_db_up", "1 nếu database trả lời `SELECT 1`.", "gauge", 1.0 if db_ok else 0.0)
    )
    samples.append(
        MetricSample(
            "byvia_db_probe_duration_seconds",
            "Thời gian probe database ở lần scrape này.",
            "gauge",
            db_seconds,
        )
    )
    samples.append(
        MetricSample(
            "byvia_metrics_db_error",
            "1 nếu lần scrape này không đọc được số liệu từ database.",
            "gauge",
            0.0 if db_ok else 1.0,
        )
    )

    samples.extend(_http_samples())
    return samples


__all__ = ["MetricSample", "collect", "render"]
