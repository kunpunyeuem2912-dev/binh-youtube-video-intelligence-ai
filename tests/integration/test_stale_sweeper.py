"""T4-R4: worker dọn analysis/job kẹt mà không cần đọc trực tiếp dữ liệu tenant."""

from __future__ import annotations

import uuid

from app.db.session import ROLE_WORKER, session_scope
from app.worker import run_once
from sqlalchemy import text

from tests.conftest import admin_connection, auth_header


async def _create_analysis(client, email: str) -> tuple[str, uuid.UUID]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": "Workspace Sweeper"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created = await client.post(
        "/api/v1/analyses",
        json={
            "mode": "video_public",
            "video_url": "https://youtu.be/dQw4w9WgXcQ",
            "data_mode": "mock",
        },
        headers=auth_header(body["access_token"]),
    )
    assert created.status_code == 202, created.text
    return body["access_token"], uuid.UUID(created.json()["id"])


async def _make_stuck(analysis_id: uuid.UUID, *, hours: int) -> uuid.UUID:
    """Đẩy analysis + job về quá khứ như một lần chạy bị OOM/kill giữa đường."""
    conn = await admin_connection()
    try:
        await conn.execute("ALTER TABLE analyses DISABLE TRIGGER trg_analyses_updated_at")
        await conn.execute(
            "UPDATE analyses SET status = 'running', updated_at = now() - ($2 || ' hours')::interval "
            "WHERE id = $1",
            analysis_id,
            str(hours),
        )
        await conn.execute("ALTER TABLE analyses ENABLE TRIGGER trg_analyses_updated_at")
        job_id = await conn.fetchval(
            "UPDATE background_jobs SET status = 'running', attempts = 1, "
            "locked_at = now() - ($2 || ' hours')::interval, locked_by = 'dead-worker' "
            "WHERE payload->>'analysis_id' = $1::text RETURNING id",
            str(analysis_id),
            str(hours),
        )
    finally:
        await conn.close()
    assert job_id is not None
    return job_id


async def test_sweeper_fails_stale_analysis_and_orphan_job(client) -> None:
    token, analysis_id = await _create_analysis(client, "stale@example.com")
    job_id = await _make_stuck(analysis_id, hours=3)

    processed = await run_once("sweeper-test")
    assert processed == 0, "job đang running không được coi là job đến hạn"

    conn = await admin_connection()
    try:
        analysis_row = await conn.fetchrow(
            "SELECT status, error_code, error_message, finished_at FROM analyses WHERE id = $1",
            analysis_id,
        )
        job_row = await conn.fetchrow(
            "SELECT status, last_error, locked_at FROM background_jobs WHERE id = $1", job_id
        )
    finally:
        await conn.close()

    assert analysis_row["status"] == "failed"
    assert analysis_row["error_code"] == "ANALYSIS_STALE"
    assert "30 phút" in analysis_row["error_message"]
    assert analysis_row["finished_at"] is not None
    assert job_row["status"] == "failed"
    assert job_row["last_error"].startswith("ANALYSIS_STALE")
    assert job_row["locked_at"] is None, "job bị bỏ quên phải được nhả khoá"

    detail = await client.get(f"/api/v1/analyses/{analysis_id}", headers=auth_header(token))
    assert detail.status_code == 200
    assert detail.json()["analysis"]["status"] == "failed"


async def test_sweeper_leaves_fresh_running_analysis_alone(client) -> None:
    _token, analysis_id = await _create_analysis(client, "fresh@example.com")
    job_id = await _make_stuck(analysis_id, hours=0)

    await run_once("sweeper-test")

    conn = await admin_connection()
    try:
        analysis_status = await conn.fetchval("SELECT status FROM analyses WHERE id = $1", analysis_id)
        job_status = await conn.fetchval("SELECT status FROM background_jobs WHERE id = $1", job_id)
    finally:
        await conn.close()

    assert analysis_status == "running"
    assert job_status == "running"


async def test_worker_sees_only_tenant_ids_from_definer_function(client) -> None:
    """Worker không đọc được bảng tenant trực tiếp, chỉ nhận tenant_id từ hàm SECURITY DEFINER."""
    _token, analysis_id = await _create_analysis(client, "isolation@example.com")
    await _make_stuck(analysis_id, hours=3)

    async with session_scope(role=ROLE_WORKER) as db:
        rows = await db.execute(text("SELECT count(*) FROM analyses"))
        visible = int(rows.scalar_one())
        tenants = (
            (
                await db.execute(
                    text(
                        "SELECT tenant_id FROM worker_tenant_ids_with_stale_work("
                        "now() - interval '30 minutes')"
                    )
                )
            )
            .scalars()
            .all()
        )

    assert visible == 0, "RLS phải chặn worker đọc bảng analyses khi không có tenant context"
    assert len(tenants) >= 1
