"""Fixture dùng chung: DB test thật (PostgreSQL), migration và client HTTP."""

from __future__ import annotations

import asyncio
import base64
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from role_password_guard import restore_role_passwords, snapshot_role_passwords  # noqa: E402

TEST_DB = os.environ.get("TEST_DB_NAME", "byvia_test")
DB_HOST = os.environ.get("TEST_DB_HOST", "127.0.0.1")
DB_PORT = os.environ.get("TEST_DB_PORT", "5432")
ADMIN_USER = os.environ.get("TEST_DB_ADMIN_USER", "postgres")
ADMIN_PASSWORD = os.environ.get("TEST_DB_ADMIN_PASSWORD", "byvia")
APP_DB_PASSWORD = os.environ.get("TEST_APP_DB_PASSWORD", "app_rw_dev_password")
AUTH_DB_PASSWORD = os.environ.get("TEST_AUTH_DB_PASSWORD", "app_auth_dev_password")
WORKER_DB_PASSWORD = os.environ.get("TEST_WORKER_DB_PASSWORD", "app_worker_dev_password")
MIGRATOR_DB_PASSWORD = os.environ.get("TEST_MIGRATOR_DB_PASSWORD", "app_migrator_dev_password")
ADMIN_DSN = f"postgresql://{ADMIN_USER}:{ADMIN_PASSWORD}@{DB_HOST}:{DB_PORT}/postgres"

os.environ.setdefault("APP_ENV", "test")
os.environ["DATABASE_URL"] = f"postgresql+asyncpg://app_rw:{APP_DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}"
os.environ["AUTH_DATABASE_URL"] = (
    f"postgresql+asyncpg://app_auth:{AUTH_DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}"
)
os.environ["WORKER_DATABASE_URL"] = (
    f"postgresql+asyncpg://app_worker:{WORKER_DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}"
)
os.environ["MIGRATOR_DATABASE_URL"] = (
    f"postgresql+asyncpg://app_migrator:{MIGRATOR_DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}"
)
os.environ["MIGRATION_DATABASE_URL"] = (
    f"postgresql+asyncpg://{ADMIN_USER}:{ADMIN_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}"
)
os.environ["APP_DB_PASSWORD"] = APP_DB_PASSWORD
os.environ["APP_AUTH_DB_PASSWORD"] = AUTH_DB_PASSWORD
os.environ["APP_WORKER_DB_PASSWORD"] = WORKER_DB_PASSWORD
os.environ["APP_MIGRATOR_DB_PASSWORD"] = MIGRATOR_DB_PASSWORD
os.environ["SECRET_KEY"] = "test-secret-key-" + "a" * 48
# Khoá ký identity context RLS: migration 0006 đọc biến này để seed `app_rls_secret`.
os.environ["RLS_SIGNING_KEY"] = "test-rls-signing-key-" + "b" * 32
os.environ["OAUTH_TOKEN_ENC_KEY"] = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
os.environ["STORAGE_LOCAL_DIR"] = "/tmp/byvia-test-storage"
os.environ["STORAGE_BACKEND"] = "local"
os.environ["EMAIL_BACKEND"] = "console"
os.environ["LOG_LEVEL"] = "WARNING"
# Test chạy provider mock tất định (không gọi mạng, không cần GEMINI_API_KEY).
os.environ["AI_PROVIDER"] = "mock"
os.environ["YOUTUBE_API_KEY"] = ""
# Ứng dụng dùng limiter in-process khi test (state Redis dùng chung sẽ gây 429 chéo giữa test);
# test Redis riêng đọc TEST_REDIS_URL.
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
os.environ["REDIS_URL"] = ""

TABLES = (
    "agent_artifacts",
    "alert_deliveries",
    "backup_runs",
    "ops_flags",
    "restore_drills",
    "agent_runs",
    "analyses",
    "audit_logs",
    "background_jobs",
    "channels",
    "evidence_items",
    "invitations",
    "memberships",
    "oauth_connections",
    "refresh_tokens",
    "reports",
    "tenants",
    "transcripts",
    "usage_ledger",
    "users",
    "video_metrics_snapshots",
    "videos",
)


async def _recreate_database() -> None:
    import asyncpg

    conn = await asyncpg.connect(ADMIN_DSN)
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}"')
        await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


async def _truncate_all() -> None:
    import asyncpg

    conn = await asyncpg.connect(f"postgresql://{ADMIN_USER}:{ADMIN_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}")
    try:
        await conn.execute(f"TRUNCATE TABLE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def prepare_database():
    asyncio.run(_recreate_database())
    passwords_before = asyncio.run(snapshot_role_passwords(ADMIN_DSN))
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.set_main_option("prepend_sys_path", str(BACKEND))
    try:
        command.upgrade(config, "head")
        yield
    finally:
        asyncio.run(restore_role_passwords(ADMIN_DSN, passwords_before))


@pytest.fixture(autouse=True)
def clean_state():
    from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter

    asyncio.run(_truncate_all())
    limiter = get_rate_limiter()
    if isinstance(limiter, InMemoryRateLimiter):
        limiter.reset()
    yield


@pytest.fixture(autouse=True)
async def fresh_engine():
    from app.db.session import dispose_engine

    await dispose_engine()
    yield
    await dispose_engine()


@pytest.fixture
async def client():
    from app.main import app
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


async def _register(client, email: str, password: str = "MatKhauRatManh123", workspace: str | None = None):
    payload = {"email": email, "password": password}
    if workspace:
        payload["workspace_name"] = workspace
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def register_user(client):
    async def _inner(email: str, password: str = "MatKhauRatManh123", workspace: str | None = None):
        return await _register(client, email, password, workspace)

    return _inner


async def admin_connection():
    """Kết nối superuser tới DB test, dùng cho các kiểm tra ở tầng database."""
    import asyncpg

    return await asyncpg.connect(f"postgresql://{ADMIN_USER}:{ADMIN_PASSWORD}@{DB_HOST}:{DB_PORT}/{TEST_DB}")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
