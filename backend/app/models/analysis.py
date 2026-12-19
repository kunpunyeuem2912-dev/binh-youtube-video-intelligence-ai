"""Analysis, lần chạy agent, artifact, bằng chứng và báo cáo."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    agent_key_enum,
    agent_run_status_enum,
    analysis_mode_enum,
    analysis_status_enum,
    data_mode_enum,
    evidence_source_enum,
    report_format_enum,
)


class Analysis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "analyses"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    mode: Mapped[str] = mapped_column(analysis_mode_enum, nullable=False)
    data_mode: Mapped[str] = mapped_column(data_mode_enum, nullable=False, server_default=text("'live'"))
    status: Mapped[str] = mapped_column(analysis_status_enum, nullable=False, server_default=text("'queued'"))
    target_video_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("videos.id", ondelete="SET NULL"), nullable=True
    )
    target_channel_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True
    )
    competitor_channel_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(PGUUID(as_uuid=True)), nullable=True
    )
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    partial: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("idx_analyses_tenant_created", "tenant_id", "created_at"),
        Index("idx_analyses_status", "status"),
        CheckConstraint(
            "mode <> 'competitor' OR (competitor_channel_ids IS NOT NULL "
            "AND array_length(competitor_channel_ids, 1) > 0)",
            name="competitor_requires_channels",
        ),
        CheckConstraint(
            "mode <> 'channel_owned' OR target_channel_id IS NOT NULL",
            name="channel_owned_requires_channel",
        ),
    )


class AgentRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "agent_runs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    agent_key: Mapped[str] = mapped_column(agent_key_enum, nullable=False)
    step_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        agent_run_status_enum, nullable=False, server_default=text("'pending'")
    )
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    # Bước lấy lại từ checkpoint của lần chạy trước (job bị thử lại) — không gọi lại LLM.
    resumed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("analysis_id", "step_no", "attempt", name="uq_agent_runs_analysis_step_attempt"),
        Index("idx_agent_runs_analysis", "analysis_id"),
        Index("idx_agent_runs_tenant", "tenant_id"),
        Index("idx_agent_runs_step_status", "analysis_id", "step_no", "status"),
    )


class AgentArtifact(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "agent_artifacts"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    agent_key: Mapped[str] = mapped_column(agent_key_enum, nullable=False)
    artifact_version: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'1.0'"))
    data_mode: Mapped[str] = mapped_column(data_mode_enum, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    confidence_avg: Mapped[float | None] = mapped_column(Numeric(4, 3), nullable=True)

    __table_args__ = (
        UniqueConstraint("agent_run_id", name="uq_agent_artifacts_agent_run_id"),
        CheckConstraint("payload->>'agent_key' = agent_key::text", name="agent_key_matches_payload"),
        Index("idx_agent_artifacts_analysis", "analysis_id"),
        Index("idx_agent_artifacts_tenant", "tenant_id"),
    )


class EvidenceItem(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "evidence_items"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(evidence_source_enum, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    api_params: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("idx_evidence_analysis", "analysis_id"),
        Index("idx_evidence_tenant", "tenant_id"),
    )


class Report(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "reports"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    format: Mapped[str] = mapped_column(report_format_enum, nullable=False, server_default=text("'markdown'"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'ready'"))
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    watermark: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'none'"))
    created_by: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('pending','ready','failed')", name="status_allowed"),
        CheckConstraint("watermark IN ('none','mock')", name="watermark_allowed"),
        Index("idx_reports_tenant_created", "tenant_id", "created_at"),
    )
