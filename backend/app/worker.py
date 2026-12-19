"""Worker xử lý background_jobs theo tenant (FOR UPDATE SKIP LOCKED).

Chạy: python -m app.worker [--once]
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import sys
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import ROLE_WORKER, get_engine, session_scope, verify_runtime_role
from app.jobs.registry import get_handler, load_handlers
from app.models.ops import BackgroundJob
from app.services import analyses as analyses_service
from app.services import jobs as jobs_service

logger = logging.getLogger("app.worker")


async def tenants_with_due_jobs() -> list:
    """Chỉ tenant_id của job đến hạn — worker không đọc được dữ liệu tenant nào."""
    async with session_scope(role=ROLE_WORKER) as db:
        rows = await db.execute(text("SELECT tenant_id FROM worker_tenant_ids_with_jobs()"))
        return list(rows.scalars().all())


async def tenants_with_stale_work(stale_minutes: int) -> list:
    """Tenant có analysis/job chạy quá lâu — worker không đọc trực tiếp bảng của tenant."""
    if stale_minutes <= 0:
        return []
    cutoff = datetime.now(UTC) - timedelta(minutes=stale_minutes)
    async with session_scope(role=ROLE_WORKER) as db:
        rows = await db.execute(
            text("SELECT tenant_id FROM worker_tenant_ids_with_stale_work(:cutoff)"),
            {"cutoff": cutoff},
        )
        return list(rows.scalars().all())


async def sweep_tenant(tenant_id: uuid.UUID) -> dict[str, int]:
    async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
        return await analyses_service.sweep_stale_analyses(db, tenant_id=tenant_id, settings=get_settings())


async def process_tenant(tenant_id: uuid.UUID, worker_id: str, max_jobs: int = 100) -> int:
    """Nhận job, xử lý và ghi kết quả trong ba transaction riêng.

    Claim phải commit trước khi xử lý: nếu handler lỗi và transaction bị rollback, job vẫn
    giữ trạng thái running + attempts đã tăng, nên lần thử lại không bị đếm hai lần.
    """
    processed = 0
    while processed < max_jobs:
        async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
            claimed = await jobs_service.claim_next_for_tenant(db, tenant_id=tenant_id, worker_id=worker_id)
            job_id = claimed.id if claimed is not None else None
            job_kind = claimed.kind if claimed is not None else ""
        if job_id is None:
            return processed

        handler = get_handler(job_kind)
        try:
            if handler is None:
                raise RuntimeError(f"no_handler:{job_kind}")
            async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
                job = await db.get(BackgroundJob, job_id)
                if job is None:
                    raise RuntimeError(f"job_bien_mat:{job_id}")
                await handler(db, job)
                await jobs_service.mark_succeeded(db, job)
        except Exception as exc:  # noqa: BLE001 - job lỗi không được làm chết worker
            logger.warning(
                "job.failed",
                extra={"tenant_id": str(tenant_id), "job_id": str(job_id), "error": str(exc)[:300]},
            )
            async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
                await jobs_service.mark_failed(db, job_id, f"{type(exc).__name__}: {exc}")
        processed += 1
    return processed


async def run_once(worker_id: str | None = None) -> int:
    load_handlers()
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
    stale_minutes = get_settings().ANALYSIS_STALE_MINUTES
    due_tenants = await tenants_with_due_jobs()
    stale_tenants = await tenants_with_stale_work(stale_minutes)
    for tenant_id in stale_tenants:
        await sweep_tenant(tenant_id)

    total = 0
    for tenant_id in due_tenants:
        if tenant_id not in stale_tenants:
            await sweep_tenant(tenant_id)
        total += await process_tenant(tenant_id, worker_id)
    return total


async def main_loop(interval_seconds: int = 5) -> None:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    load_handlers()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    role = await verify_runtime_role(get_engine(ROLE_WORKER))
    logger.info("worker.started", extra={"user_id": worker_id, "db_role": role})
    while True:
        try:
            processed = await run_once(worker_id)
            if processed:
                logger.info("worker.batch", extra={"status": processed})
        except Exception:
            logger.exception("worker.loop_error")
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    if "--once" in sys.argv:
        configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
        print(asyncio.run(run_once()))
    else:
        asyncio.run(main_loop())
