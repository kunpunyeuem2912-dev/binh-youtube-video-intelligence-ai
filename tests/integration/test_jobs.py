"""T-08: worker claim job với FOR UPDATE SKIP LOCKED."""

from __future__ import annotations

import uuid

import pytest
from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.session import session_scope
from app.models.ops import BackgroundJob
from app.services import jobs as jobs_service

pytestmark = pytest.mark.asyncio


async def _tenant_of(client, email: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Đăng ký và trả về (tenant_id, user_id) — enqueue job nhân danh chủ workspace."""
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": "WS Job"},
    )
    assert response.status_code == 201, response.text
    claims = decode_access_token(response.json()["access_token"], get_settings())
    return uuid.UUID(response.json()["tenant_id"]), uuid.UUID(str(claims["sub"]))


async def test_worker_processes_job_and_marks_succeeded(client):
    from app.jobs.registry import register_handler
    from app.worker import run_once

    tenant_id, user_id = await _tenant_of(client, "job@example.com")

    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        job = await jobs_service.enqueue(
            db, tenant_id=tenant_id, kind="test.echo", payload={"hello": "world"}
        )
        job_id = job.id

    seen: list[dict] = []

    async def handler(db, job: BackgroundJob) -> None:
        seen.append(job.payload)

    register_handler("test.echo", handler)
    processed = await run_once("test-worker")
    assert processed >= 1
    assert seen == [{"hello": "world"}]

    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        stored = await db.get(BackgroundJob, job_id)
        assert stored.status == "succeeded"
        assert stored.attempts == 1


async def test_worker_marks_unknown_kind_failed(client):

    from app.worker import run_once

    tenant_id, user_id = await _tenant_of(client, "job2@example.com")
    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        job = await jobs_service.enqueue(db, tenant_id=tenant_id, kind="khong.ton.tai", max_attempts=1)
        job_id = job.id

    await run_once("test-worker")
    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        stored = await db.get(BackgroundJob, job_id)
        assert stored.status == "failed"
        assert "no_handler" in (stored.last_error or "")


async def test_job_not_claimed_before_run_after(client):
    from datetime import UTC, datetime, timedelta

    tenant_id, user_id = await _tenant_of(client, "job3@example.com")
    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        job = await jobs_service.enqueue(
            db,
            tenant_id=tenant_id,
            kind="test.echo",
            run_after=datetime.now(UTC) + timedelta(hours=1),
        )
        job_id = job.id

    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        claimed = await jobs_service.claim_next_for_tenant(db, tenant_id=tenant_id, worker_id="w1")
        assert claimed is None
        stored = await db.get(BackgroundJob, job_id)
        assert stored.status == "queued"


async def test_handler_exception_keeps_worker_alive_and_job_retryable(client) -> None:
    """Handler lỗi: job ghi lỗi và chờ thử lại, worker không ném lỗi ra ngoài."""
    from app.jobs.registry import register_handler
    from app.worker import run_once

    tenant_id, user_id = await _tenant_of(client, "boom@example.com")

    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        job = await jobs_service.enqueue(db, tenant_id=tenant_id, kind="test.boom", payload={})
        job_id = job.id

    async def boom(db, job: BackgroundJob) -> None:
        raise RuntimeError("handler hỏng")

    register_handler("test.boom", boom)
    processed = await run_once("test-worker")
    assert processed >= 1

    async with session_scope(tenant_id=tenant_id, user_id=user_id) as db:
        stored = await db.get(BackgroundJob, job_id)
        assert stored is not None
        assert stored.status == "queued"
        assert stored.attempts == 1
        assert stored.last_error is not None
        assert "handler hỏng" in stored.last_error
