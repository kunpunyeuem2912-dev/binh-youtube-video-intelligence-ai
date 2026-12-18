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
