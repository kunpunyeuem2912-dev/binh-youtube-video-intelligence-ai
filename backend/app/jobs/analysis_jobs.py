"""Job chạy phân tích: worker gọi Master Director trong tenant của job."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import AnalysisStatus
from app.models.analysis import Analysis
from app.models.ops import BackgroundJob
from app.orchestration.master_director import MasterDirector

logger = logging.getLogger("app.jobs.analysis")


async def handle_analysis_run(db: AsyncSession, job: BackgroundJob) -> None:
    raw_id = (job.payload or {}).get("analysis_id")
    if not raw_id:
        raise RuntimeError("analysis_id thiếu trong payload")
    analysis_id = uuid.UUID(str(raw_id))
    analysis = await db.scalar(select(Analysis).where(Analysis.id == analysis_id))
    if analysis is None:
        raise RuntimeError(f"không tìm thấy phân tích {analysis_id} trong tenant của job")

    director = MasterDirector(get_settings())
    try:
        outcome = await director.run(db, analysis)
    except Exception as exc:
        await _mark_failed(db, analysis, exc)
        raise
    logger.info(
        "analysis.finished",
        extra={
            "analysis_id": str(analysis_id),
            "status": outcome.status,
            "partial": outcome.partial,
            "failed_agents": len(outcome.agents_failed),
            "skipped_agents": len(outcome.agents_skipped),
        },
    )


__all__ = ["handle_analysis_run"]


async def _mark_failed(db: AsyncSession, analysis: Analysis, exc: Exception) -> None:
    """Ghi trạng thái thất bại rồi commit: transaction ngoài có thể bị rollback khi raise."""
    analysis.status = AnalysisStatus.FAILED.value
    analysis.error_code = "ANALYSIS_ERROR"
    analysis.error_message = f"{type(exc).__name__}: {exc}"[:500]
    analysis.finished_at = datetime.now(UTC)
    await db.commit()
