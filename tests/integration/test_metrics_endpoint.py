"""`/metrics` Prometheus: giá trị lấy từ PostgreSQL thật, bảo vệ bằng token.

Không mock: hàng `backup_runs`/`restore_drills` được ghi thật, endpoint đọc lại từ DB thật.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.asyncio

REQUIRED_METRICS = (
    "byvia_backup_age_seconds",
    "byvia_backup_stale",
    "byvia_backup_failures_total",
    "byvia_backup_runs_total",
    "byvia_restore_drill_last_duration_seconds",
    "byvia_restore_drill_last_objects_verified",
    "byvia_restore_drills_total",
    "byvia_restore_drill_age_seconds",
)


async def _insert_backup_run(status: str, started_at: datetime, duration: float = 1.5) -> str:
    from tests.conftest import admin_connection

    run_id = f"byvia-{uuid.uuid4().hex[:12]}"
    conn = await admin_connection()
    try:
        await conn.execute(
            "INSERT INTO backup_runs (run_id, status, started_at, finished_at, duration_seconds, "
            "object_count, total_bytes) VALUES ($1, $2, $3, $4, $5, 3, 1024)",
            run_id,
            status,
            started_at,
            started_at + timedelta(seconds=duration),
            duration,
        )
    finally:
        await conn.close()
    return run_id


def _sample(body: str, name: str) -> float | None:
    for line in body.splitlines():
        if line.startswith(f"{name} "):
            return float(line.split(" ", 1)[1])
    return None


async def test_metrics_endpoint_exposes_required_series(client):
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    for name in REQUIRED_METRICS:
        assert name in body, f"thiếu metric {name}"


async def test_metrics_reflects_backup_age_from_database(client):
    started = datetime.now(UTC) - timedelta(hours=2)
    await _insert_backup_run("ok", started)

    body = (await client.get("/metrics")).text
    age = _sample(body, "byvia_backup_age_seconds")
    assert age is not None
    assert 7100 < age < 7400, age  # ~2 giờ, sai số rộng
    assert _sample(body, "byvia_backup_stale") == 0.0


async def test_metrics_marks_stale_when_backup_older_than_threshold(client):
    await _insert_backup_run("ok", datetime.now(UTC) - timedelta(hours=48))

    body = (await client.get("/metrics")).text
    assert _sample(body, "byvia_backup_stale") == 1.0
    assert _sample(body, 'byvia_backup_runs_total{status="ok"}') == 1.0


async def test_metrics_stale_when_no_backup_ever(client):
    body = (await client.get("/metrics")).text
    age = _sample(body, "byvia_backup_age_seconds")
    assert age != age  # NaN
    assert _sample(body, "byvia_backup_stale") == 1.0


async def test_metrics_counts_failed_runs(client):
    await _insert_backup_run("failed", datetime.now(UTC) - timedelta(minutes=5))

    body = (await client.get("/metrics")).text
    assert _sample(body, 'byvia_backup_runs_total{status="failed"}') == 1.0
    assert _sample(body, "byvia_backup_failures_total") == 1.0


async def test_metrics_reports_restore_drill_duration_and_verified_objects(client):
    from tests.conftest import admin_connection

    conn = await admin_connection()
    try:
        await conn.execute(
            "INSERT INTO restore_drills (run_id, source, status, started_at, finished_at, "
            "duration_seconds, objects_restored, bytes_restored, objects_verified, verified) "
            "VALUES ('drill-test-1', 'file:///tmp/x', 'ok', now(), now(), 2.5, 4, 2048, 3, true)"
        )
    finally:
        await conn.close()

    body = (await client.get("/metrics")).text
    assert _sample(body, 'byvia_restore_drill_last_duration_seconds{result="ok"}') == 2.5
    assert _sample(body, "byvia_restore_drill_last_objects_verified") == 3.0
    assert _sample(body, 'byvia_restore_drills_total{status="ok"}') == 1.0


async def test_metrics_disabled_returns_404(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "METRICS_ENABLED", False)
    response = await client.get("/metrics")
    assert response.status_code == 404


async def test_metrics_token_required_when_configured(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "METRICS_TOKEN", "token-that-is-long-enough-1234")

    assert (await client.get("/metrics")).status_code == 401
    assert (await client.get("/metrics", headers={"Authorization": "Bearer sai-token"})).status_code == 401
    ok = await client.get("/metrics", headers={"Authorization": "Bearer token-that-is-long-enough-1234"})
    assert ok.status_code == 200


async def test_metrics_also_available_under_api_prefix(client):
    response = await client.get("/api/v1/metrics")
    assert response.status_code == 200
    assert "byvia_backup_age_seconds" in response.text
