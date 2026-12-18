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
from collections.abc import Awaitable, Callable

from sqlalchemy import text

from app.core.logging import configure_logging
from app.db.session import ROLE_WORKER, get_engine, session_scope, verify_runtime_role
from app.models.ops import BackgroundJob
from app.services import jobs as jobs_service

logger = logging.getLogger("app.worker")
Handler = Callable[[object, BackgroundJob], Awaitable[None]]
HANDLERS: dict[str, Handler] = {}


def register_handler(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


async def tenants_with_due_jobs() -> list:
    """Chỉ tenant_id của job đến hạn — worker không đọc được dữ liệu tenant nào."""
    async with session_scope(role=ROLE_WORKER) as db:
        rows = await db.execute(text("SELECT tenant_id FROM worker_tenant_ids_with_jobs()"))
        return list(rows.scalars().all())


async def process_tenant(tenant_id: uuid.UUID, worker_id: str, max_jobs: int = 100) -> int:
    processed = 0
    while processed < max_jobs:
        async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
            job = await jobs_service.claim_next_for_tenant(db, tenant_id=tenant_id, worker_id=worker_id)
            if job is None:
                return processed
            handler = HANDLERS.get(job.kind)
            try:
                if handler is None:
                    raise RuntimeError(f"no_handler:{job.kind}")
                await handler(db, job)
                await jobs_service.mark_succeeded(db, job)
            except Exception as exc:  # noqa: BLE001 - job lỗi không được làm chết worker
                await jobs_service.mark_failed(db, job, f"{type(exc).__name__}: {exc}")
                logger.warning("job.failed", extra={"tenant_id": str(tenant_id)})
            processed += 1
    return processed


async def run_once(worker_id: str | None = None) -> int:
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
    total = 0
    for tenant_id in await tenants_with_due_jobs():
        total += await process_tenant(tenant_id, worker_id)
    return total


async def main_loop(interval_seconds: int = 5) -> None:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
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
