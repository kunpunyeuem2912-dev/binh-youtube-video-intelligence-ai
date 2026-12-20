"""Sổ ghi quota/token và hàng đợi job."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    job_status_enum,
    usage_kind_enum,
)


class UsageLedger(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "usage_ledger"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(usage_kind_enum, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    meta: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)

    __table_args__ = (Index("idx_usage_tenant_time", "tenant_id", "occurred_at"),)


class BackgroundJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "background_jobs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(job_status_enum, nullable=False, server_default=text("'queued'"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("3"))
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("idx_jobs_claim", "status", "run_after"),
        Index("idx_jobs_tenant", "tenant_id"),
    )


class BackupRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Một lượt backup object storage — nguồn số liệu cho metrics và cảnh báo tuổi backup.

    Bảng cấp nền tảng (không thuộc tenant): API chỉ đọc để xuất metrics/ops status, worker ghi.
    """

    __tablename__ = "backup_runs"

    run_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    destination_kind: Mapped[str | None] = mapped_column(String(10), nullable=True)
    object_count: Mapped[int | None] = mapped_column(nullable=True)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("idx_backup_runs_status_started", "status", "started_at"),)


class RestoreDrill(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Một lượt diễn tập restore: thời lượng, số object, kết quả xác minh SHA-256."""

    __tablename__ = "restore_drills"

    run_id: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(300), nullable=False)
    # Bản backup đã dùng để diễn tập (run_id, ví dụ `byvia-20261220T040609Z`) để đối chiếu
    # ngay với `backup_runs` mà không phải suy ra từ log.
    source_backup: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    objects_restored: Mapped[int | None] = mapped_column(nullable=True)
    bytes_restored: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    objects_verified: Mapped[int | None] = mapped_column(nullable=True)
    verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("idx_restore_drills_status_started", "status", "started_at"),)


class AlertDelivery(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Bản ghi mỗi lần gửi cảnh báo: dùng cho cooldown và để kiểm chứng không im lặng."""

    __tablename__ = "alert_deliveries"

    alert_key: Mapped[str] = mapped_column(String(120), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("idx_alert_deliveries_key_created", "alert_key", "created_at"),)


class OpsFlag(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Cờ vận hành dùng chung (maintenance mode, mốc xoay khoá RLS…)."""

    __tablename__ = "ops_flags"

    name: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
