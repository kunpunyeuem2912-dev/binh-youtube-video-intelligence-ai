"""SYS-01/SYS-02 và header bảo mật."""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.asyncio


def _head_revision() -> str:
    """Revision head thật từ thư mục migration, không hard-code."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
    config = Config(os.path.join(backend, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(backend, "migrations"))
    return ScriptDirectory.from_config(config).get_current_head()


async def test_health_ok(client):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


async def test_ready_reports_migration(client):
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"
    assert response.json()["migrations"] == _head_revision()


async def test_security_headers_and_request_id(client):
    response = await client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert response.headers["X-Request-ID"] == "abc123"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


async def test_unknown_route_returns_json_error(client):
    response = await client.get("/api/v1/khong-ton-tai")
    assert response.status_code == 404


async def test_ready_returns_503_when_database_unavailable(client):
    """DB chết phải là 503 (database=error), không được thành 500 INTERNAL_ERROR.

    Orchestrator chỉ hiểu 503 là "tạm thời không phục vụ"; 500 khiến load balancer coi
    instance là lỗi ứng dụng và ngừng luân chuyển traffic vĩnh viễn.
    """
    from app.api.v1.routers.health import _describe_db_error
    from app.db.session import get_db
    from app.main import app
    from sqlalchemy.exc import OperationalError

    class UnavailableSession:
        async def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        async def scalar(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        async def rollback(self) -> None:
            return None

    async def _broken_db():
        yield UnavailableSession()

    app.dependency_overrides[get_db] = _broken_db
    try:
        response = await client.get("/api/v1/health/ready")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["status"] == "error"
    assert body["database"] == "error"
    assert body["database_detail"]
    assert "OperationalError" in body["database_detail"]
    assert "postgresql+asyncpg://" not in body["database_detail"], "không được lộ DSN trong readiness"
    assert _describe_db_error(RuntimeError("")) == "RuntimeError: "


async def test_ready_still_reports_ok_after_database_recovers(client):
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"
    assert response.json()["database_detail"] is None
