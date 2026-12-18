"""Hàng đợi job trong Postgres với FOR UPDATE SKIP LOCKED."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import JobStatus
from app.models.ops import BackgroundJob


async def enqueue(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any] | None = None,
    run_after: datetime | None = None,
    max_attempts: int = 3,
) -> BackgroundJob:
    job = BackgroundJob(
        tenant_id=tenant_id,
        kind=kind,
        payload=payload or {},
        max_attempts=max_attempts,
        run_after=run_after or datetime.now(UTC),
    )
    db.add(job)
    await db.flush()
    return job


async def claim_next_for_tenant(
    db: AsyncSession, *, tenant_id: uuid.UUID, worker_id: str
) -> BackgroundJob | None:
    """Claim một job queued của tenant; session phải có RLS context của tenant."""
    job_id = await db.scalar(
        text(
            """
            SELECT id FROM background_jobs
            WHERE status = 'queued' AND run_after <= now() AND tenant_id = :tenant_id
            ORDER BY run_after
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        ),
        {"tenant_id": tenant_id},
    )
    if job_id is None:
        return None
    job = await db.get(BackgroundJob, job_id)
    if job is None:
        return None
    job.status = JobStatus.RUNNING.value
    job.locked_at = datetime.now(UTC)
    job.locked_by = worker_id
    job.attempts += 1
    await db.flush()
    return job


async def mark_succeeded(db: AsyncSession, job: BackgroundJob) -> None:
    job.status = JobStatus.SUCCEEDED.value
    job.locked_at = None
    job.last_error = None
    await db.flush()


async def mark_failed(db: AsyncSession, job_id: uuid.UUID, error: str) -> None:
    job = await db.get(BackgroundJob, job_id, populate_existing=True)
    if job is None:
        return
    job.last_error = error[:2000]
    job.locked_at = None
    if job.attempts >= job.max_attempts:
        job.status = JobStatus.FAILED.value
    else:
        job.status = JobStatus.QUEUED.value
        job.run_after = datetime.now(UTC) + timedelta(seconds=min(300, 5 * 2**job.attempts))
    await db.flush()


async def count_pending(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(text("count(*)"))
            .select_from(BackgroundJob)
            .where(
                BackgroundJob.tenant_id == tenant_id,
                BackgroundJob.status == JobStatus.QUEUED.value,
            )
        )
        or 0
    )
