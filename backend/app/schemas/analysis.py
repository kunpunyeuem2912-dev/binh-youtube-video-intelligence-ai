"""Schema cho phân tích video, agent và báo cáo."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ORMModel

AnalysisModeLiteral = Literal["video_public", "channel_owned", "competitor"]
DataModeLiteral = Literal["live", "mock"]


class AnalysisCreate(BaseModel):
    mode: AnalysisModeLiteral = "video_public"
    video_url: str | None = Field(default=None, max_length=2048)
    video_id: str | None = Field(default=None, max_length=64)
    data_mode: DataModeLiteral | None = Field(
        default=None,
        description="Bỏ trống thì lấy theo cấu hình server (mặc định mock khi bật FEATURE_MOCK_MODE)",
    )
    agents: list[str] | None = Field(default=None, max_length=12)
    competitor_channel_ids: list[str] | None = Field(default=None, max_length=10)
    focus: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _require_target(self) -> AnalysisCreate:
        if not (self.video_url or self.video_id):
            raise ValueError("Cần video_url hoặc video_id")
        return self


class VideoSummary(BaseModel):
    id: str | None = None
    title: str | None = None
    views: int | None = None
    duration_seconds: int | None = None


class AnalysisCreated(BaseModel):
    id: uuid.UUID
    status: str
    data_mode: str
    mode: str
    job_id: uuid.UUID


class AnalysisOut(ORMModel):
    id: uuid.UUID
    mode: str
    data_mode: str
    status: str
    partial: bool
    error_code: str | None
    error_message: str | None
    params: dict[str, Any]
    plan: dict[str, Any] | None
    summary: dict[str, Any] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentRunOut(ORMModel):
    id: uuid.UUID
    agent_key: str
    step_no: int
    status: str
    attempt: int
    resumed: bool = False
    skip_reason: str | None
    error_code: str | None
    error_message: str | None
    tokens_in: int | None
    tokens_out: int | None
    duration_ms: int | None
    started_at: datetime | None
    finished_at: datetime | None


class ArtifactOut(BaseModel):
    agent_key: str
    data_mode: str
    confidence_avg: float | None
    payload: dict[str, Any]


class EvidenceOut(ORMModel):
    id: uuid.UUID
    source_type: str
    source_url: str | None
    api_method: str | None
    retrieved_at: datetime
    excerpt: str | None


class AnalysisDetail(BaseModel):
    analysis: AnalysisOut
    runs: list[AgentRunOut]
    artifacts: list[ArtifactOut]
    evidence_count: int


class ReportOut(ORMModel):
    id: uuid.UUID
    analysis_id: uuid.UUID
    title: str
    format: str
    status: str
    watermark: str
    created_at: datetime


class ReportContent(BaseModel):
    report: ReportOut
    markdown: str
    data_mode: str


class AgentCatalogItem(BaseModel):
    key: str
    name_vi: str
    role_vi: str
    order: int
    mission: str
    requires: list[str]
    depends_on: list[str]
    limitations: list[str]
    tags: list[str]
