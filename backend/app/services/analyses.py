"""Nghiệp vụ tạo/đọc phân tích và báo cáo (luôn trong tenant đang đăng nhập)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.db.base import AnalysisMode, AnalysisStatus, DataMode, JobStatus
from app.models.analysis import AgentArtifact, AgentRun, Analysis, EvidenceItem, Report
from app.models.ops import BackgroundJob
from app.schemas.analysis import AnalysisCreate
from app.services import jobs as jobs_service

logger = logging.getLogger("app.analyses")

ANALYSIS_JOB_KIND = "analysis.run"
ACTIVE_ANALYSIS_STATUSES = (
    AnalysisStatus.PLANNING.value,
    AnalysisStatus.RUNNING.value,
    AnalysisStatus.SYNTHESIZING.value,
)


def resolve_data_mode(payload: AnalysisCreate, settings: Settings) -> str:
    """Người dùng không được tự chọn live khi server không có khoá hoặc tắt live."""
    requested = payload.data_mode or (
        DataMode.MOCK.value if settings.FEATURE_MOCK_MODE else DataMode.LIVE.value
    )
    if requested == DataMode.MOCK.value and not settings.FEATURE_MOCK_MODE:
        raise ValidationAppError("Chế độ mock đang tắt trên máy chủ này.")
    if requested == DataMode.LIVE.value:
        if not settings.youtube_enabled:
            raise ValidationAppError("Chế độ live cần YOUTUBE_API_KEY trên máy chủ. Hãy chọn chế độ mock.")
        if settings.ai_provider == "gemini" and not settings.GEMINI_API_KEY.strip():
            raise ValidationAppError("Chế độ live cần GEMINI_API_KEY trên máy chủ.")
    return requested


async def create_analysis(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: AnalysisCreate,
    settings: Settings,
) -> tuple[Analysis, BackgroundJob]:
    data_mode = resolve_data_mode(payload, settings)
    params: dict[str, Any] = {
        "video_url": payload.video_url,
        "video_id": payload.video_id,
        "agents": payload.agents,
        "focus": payload.focus,
    }
    analysis = Analysis(
        tenant_id=tenant_id,
        created_by=user_id,
        mode=payload.mode,
        data_mode=data_mode,
        status=AnalysisStatus.QUEUED.value,
        params={key: value for key, value in params.items() if value is not None},
        competitor_channel_ids=None,
    )
    db.add(analysis)
    await db.flush()
    job = await jobs_service.enqueue(
        db,
        tenant_id=tenant_id,
        kind=ANALYSIS_JOB_KIND,
        payload={"analysis_id": str(analysis.id)},
        max_attempts=2,
    )
    return analysis, job


async def list_analyses(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    limit: int = 20,
    offset: int = 0,
    status: str | None = None,
) -> tuple[list[Analysis], int]:
    conditions = [Analysis.tenant_id == tenant_id]
    if status:
        conditions.append(Analysis.status == status)
    total = await db.scalar(select(func.count()).select_from(Analysis).where(*conditions)) or 0
    rows = (
        await db.scalars(
            select(Analysis)
            .where(*conditions)
            .order_by(Analysis.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return list(rows), int(total)


async def get_analysis(db: AsyncSession, *, tenant_id: uuid.UUID, analysis_id: uuid.UUID) -> Analysis:
    analysis = await db.scalar(
        select(Analysis).where(Analysis.tenant_id == tenant_id, Analysis.id == analysis_id)
    )
    if analysis is None:
        raise NotFoundError("Không tìm thấy phân tích.")
    return analysis


async def get_detail(db: AsyncSession, *, tenant_id: uuid.UUID, analysis_id: uuid.UUID) -> dict[str, Any]:
    analysis = await get_analysis(db, tenant_id=tenant_id, analysis_id=analysis_id)
    runs = (
        await db.scalars(
            select(AgentRun)
            .where(AgentRun.tenant_id == tenant_id, AgentRun.analysis_id == analysis_id)
            .order_by(AgentRun.step_no, AgentRun.attempt)
        )
    ).all()
    artifacts = (
        await db.scalars(
            select(AgentArtifact)
            .where(AgentArtifact.tenant_id == tenant_id, AgentArtifact.analysis_id == analysis_id)
            .order_by(AgentArtifact.created_at)
        )
    ).all()
    evidence_count = await db.scalar(
        select(func.count())
        .select_from(EvidenceItem)
        .where(EvidenceItem.tenant_id == tenant_id, EvidenceItem.analysis_id == analysis_id)
    )
    return {
        "analysis": analysis,
        "runs": list(runs),
        "artifacts": [
            {
                "agent_key": artifact.agent_key,
                "data_mode": artifact.data_mode,
                "confidence_avg": float(artifact.confidence_avg) if artifact.confidence_avg else None,
                "payload": artifact.payload,
            }
            for artifact in artifacts
        ],
        "evidence_count": int(evidence_count or 0),
    }


async def sweep_stale_analyses(
    db: AsyncSession, *, tenant_id: uuid.UUID, settings: Settings
) -> dict[str, int]:
    """Đánh dấu thất bại các analysis/job không có tiến triển (T4-R4).

    Chỉ dùng dữ liệu thật trong DB: analysis ở trạng thái đang chạy mà `updated_at` cũ hơn
    `ANALYSIS_STALE_MINUTES`, và job `running` bị bỏ quên (`locked_at` cũ). Trả về số bản ghi đã dọn.
    """
    if settings.ANALYSIS_STALE_MINUTES <= 0:
        return {"analyses": 0, "jobs": 0}
    cutoff = datetime.now(UTC) - timedelta(minutes=settings.ANALYSIS_STALE_MINUTES)

    stale = (
        await db.scalars(
            select(Analysis).where(
                Analysis.tenant_id == tenant_id,
                Analysis.status.in_(ACTIVE_ANALYSIS_STATUSES),
                Analysis.updated_at < cutoff,
            )
        )
    ).all()
    now = datetime.now(UTC)
    for analysis in stale:
        analysis.status = AnalysisStatus.FAILED.value
        analysis.error_code = "ANALYSIS_STALE"
        analysis.error_message = (
            f"Không có tiến triển trong {settings.ANALYSIS_STALE_MINUTES} phút. "
            "Đánh dấu thất bại để có thể tạo phân tích mới."
        )
        analysis.finished_at = now

    conditions = [
        BackgroundJob.tenant_id == tenant_id,
        BackgroundJob.status == JobStatus.RUNNING.value,
        BackgroundJob.locked_at < cutoff,
    ]
    if stale:
        conditions.append(
            BackgroundJob.payload["analysis_id"].astext.in_([str(item.id) for item in stale])
            | BackgroundJob.payload["analysis_id"].is_(None)
        )
    orphan_jobs = (await db.scalars(select(BackgroundJob).where(*conditions))).all()
    for job in orphan_jobs:
        job.status = JobStatus.FAILED.value
        job.last_error = "ANALYSIS_STALE: job bị bỏ quên, không có tiến triển"
        job.locked_at = None
    await db.flush()

    if stale or orphan_jobs:
        logger.warning(
            "analyses.swept",
            extra={
                "tenant_id": str(tenant_id),
                "analyses": len(stale),
                "jobs": len(orphan_jobs),
                "cutoff_minutes": settings.ANALYSIS_STALE_MINUTES,
            },
        )
    return {"analyses": len(stale), "jobs": len(orphan_jobs)}


async def get_report(db: AsyncSession, *, tenant_id: uuid.UUID, analysis_id: uuid.UUID) -> Report:
    report = await db.scalar(
        select(Report)
        .where(Report.tenant_id == tenant_id, Report.analysis_id == analysis_id)
        .order_by(Report.created_at.desc())
    )
    if report is None:
        raise NotFoundError("Phân tích này chưa có báo cáo.")
    return report


async def cancel_analysis(db: AsyncSession, *, tenant_id: uuid.UUID, analysis_id: uuid.UUID) -> Analysis:
    analysis = await get_analysis(db, tenant_id=tenant_id, analysis_id=analysis_id)
    if analysis.status not in {AnalysisStatus.QUEUED.value, AnalysisStatus.PLANNING.value}:
        raise ConflictError("Chỉ huỷ được phân tích đang chờ hoặc đang lập kế hoạch.")
    analysis.status = AnalysisStatus.CANCELLED.value
    await db.flush()
    return analysis


__all__ = [
    "ANALYSIS_JOB_KIND",
    "AnalysisMode",
    "cancel_analysis",
    "create_analysis",
    "get_analysis",
    "get_detail",
    "get_report",
    "list_analyses",
    "resolve_data_mode",
    "sweep_stale_analyses",
]
