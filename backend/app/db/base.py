"""Base khai báo, enum và mixin dùng chung cho toàn bộ schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, MetaData, SmallInteger, func, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TenantPlan(StrEnum):
    FREE = "free"


class MembershipRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


class AnalysisMode(StrEnum):
    VIDEO_PUBLIC = "video_public"
    CHANNEL_OWNED = "channel_owned"
    COMPETITOR = "competitor"


class DataMode(StrEnum):
    LIVE = "live"
    MOCK = "mock"


class AnalysisStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    RUNNING = "running"
    SYNTHESIZING = "synthesizing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentKey(StrEnum):
    MASTER_DIRECTOR = "master_director"
    VIDEO_INTELLIGENCE = "video_intelligence"
    HOOK_ANALYST = "hook_analyst"
    RETENTION_ANALYST = "retention_analyst"
    VIRAL_TITLE = "viral_title"
    SEO_SPECIALIST = "seo_specialist"
    THUMBNAIL_EXPERT = "thumbnail_expert"
    CTA_ENGAGEMENT = "cta_engagement"
    ANALYTICS_DETECTIVE = "analytics_detective"
    COMPETITOR_INTELLIGENCE = "competitor_intelligence"
    CONTENT_STRATEGIST = "content_strategist"


class AgentRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class EvidenceSource(StrEnum):
    YOUTUBE_DATA_API = "youtube_data_api"
    YOUTUBE_ANALYTICS_API = "youtube_analytics_api"
    USER_UPLOAD = "user_upload"
    DERIVED = "derived"
    MANUAL = "manual"


class ChannelSource(StrEnum):
    PUBLIC_API = "public_api"
    ANALYTICS_API = "analytics_api"


class ReportFormat(StrEnum):
    MARKDOWN = "markdown"
    JSON = "json"
    PDF = "pdf"


class UsageKind(StrEnum):
    YOUTUBE_UNIT = "youtube_unit"
    LLM_TOKEN_IN = "llm_token_in"  # nosec B105 - tên enum, không phải mật khẩu
    LLM_TOKEN_OUT = "llm_token_out"  # nosec B105 - tên enum, không phải mật khẩu
    ANALYSIS_RUN = "analysis_run"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AttemptMixin:
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))


def make_enum(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Enum native PostgreSQL dùng chung, tránh tạo trùng TYPE."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=True,
        values_callable=lambda members: [member.value for member in members],
        validate_strings=True,
    )


tenant_plan_enum = make_enum(TenantPlan, "tenant_plan")
membership_role_enum = make_enum(MembershipRole, "membership_role")
analysis_mode_enum = make_enum(AnalysisMode, "analysis_mode")
data_mode_enum = make_enum(DataMode, "data_mode")
analysis_status_enum = make_enum(AnalysisStatus, "analysis_status")
agent_key_enum = make_enum(AgentKey, "agent_key")
agent_run_status_enum = make_enum(AgentRunStatus, "agent_run_status")
evidence_source_enum = make_enum(EvidenceSource, "evidence_source")
channel_source_enum = make_enum(ChannelSource, "channel_source")
report_format_enum = make_enum(ReportFormat, "report_format")
usage_kind_enum = make_enum(UsageKind, "usage_kind")
job_status_enum = make_enum(JobStatus, "job_status")
