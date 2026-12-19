"""Migration: chạy được, đảo ngược được, và không lệch với ORM."""

from __future__ import annotations

import asyncio
import os
from collections import defaultdict

import pytest
from app.core.config import get_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

SCRATCH_DB = "byvia_migration_roundtrip"
TENANT_TABLES = (
    "memberships",
    "invitations",
    "refresh_tokens",
    "oauth_connections",
    "audit_logs",
    "channels",
    "videos",
    "video_metrics_snapshots",
    "transcripts",
    "analyses",
    "agent_runs",
    "agent_artifacts",
    "evidence_items",
    "reports",
    "usage_ledger",
    "background_jobs",
)
ALL_TABLES = TENANT_TABLES + (
    "tenants",
    "users",
)


def _admin_dsn(db: str = "postgres") -> str:
    host = os.environ.get("TEST_DB_HOST", "127.0.0.1")
    port = os.environ.get("TEST_DB_PORT", "5432")
    user = os.environ.get("TEST_DB_ADMIN_USER", "postgres")
    password = os.environ.get("TEST_DB_ADMIN_PASSWORD", "byvia")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def _alembic():
    from alembic.config import Config

    backend = os.path.join(os.path.dirname(__file__), "..", "..", "backend")
    backend = os.path.abspath(backend)
    config = Config(os.path.join(backend, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(backend, "migrations"))
    config.set_main_option("prepend_sys_path", backend)
    return config


async def _recreate_scratch() -> None:
    import asyncpg

    conn = await asyncpg.connect(_admin_dsn())
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            SCRATCH_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{SCRATCH_DB}"')
        await conn.execute(f'CREATE DATABASE "{SCRATCH_DB}"')
    finally:
        await conn.close()


async def _drop_scratch() -> None:
    import asyncpg

    conn = await asyncpg.connect(_admin_dsn())
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            SCRATCH_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{SCRATCH_DB}"')
    finally:
        await conn.close()


async def _scratch_stats() -> tuple[set[str], int, set[str]]:
    import asyncpg

    conn = await asyncpg.connect(_admin_dsn(SCRATCH_DB))
    try:
        tables = {
            row["relname"]
            for row in await conn.fetch(
                "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
            )
        }
        policies = await conn.fetchval(
            "SELECT count(*) FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid "
            "WHERE c.relnamespace = 'public'::regnamespace"
        )
        roles = {
            row["rolname"]
            for row in await conn.fetch("SELECT rolname FROM pg_roles WHERE rolname LIKE 'app_%'")
        }
        return tables, int(policies), roles
    finally:
        await conn.close()


async def test_migrations_are_reversible():
    """upgrade head -> downgrade base -> upgrade head trên database riêng."""
    from alembic import command

    await _recreate_scratch()
    original_url = os.environ["MIGRATION_DATABASE_URL"]
    host = os.environ.get("TEST_DB_HOST", "127.0.0.1")
    port = os.environ.get("TEST_DB_PORT", "5432")
    user = os.environ.get("TEST_DB_ADMIN_USER", "postgres")
    password = os.environ.get("TEST_DB_ADMIN_PASSWORD", "byvia")
    os.environ["MIGRATION_DATABASE_URL"] = (
        f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{SCRATCH_DB}"
    )
    get_settings.cache_clear()
    try:
        config = _alembic()
        # Alembic env.py gọi asyncio.run(); chạy trong thread để không đụng event loop của test
        await asyncio.to_thread(command.upgrade, config, "head")
        tables, policies, roles = await _scratch_stats()
        assert set(ALL_TABLES) <= tables
        # 16 bảng tenant (memberships tách 4 policy riêng nên +3) + users (3) + tenants (3)
        assert policies == len(TENANT_TABLES) + 3 + 6
        assert {"app_rw", "app_auth", "app_worker", "app_migrator", "app_definer"} <= roles

        await asyncio.to_thread(command.downgrade, config, "base")
        tables, policies, roles = await _scratch_stats()
        assert not (set(ALL_TABLES) & tables)
        assert policies == 0
        # Role là đối tượng cấp cluster: downgrade cố ý KHÔNG drop
        assert {"app_rw", "app_auditor"} <= roles

        await asyncio.to_thread(command.upgrade, config, "head")
        tables, policies, _ = await _scratch_stats()
        assert set(ALL_TABLES) <= tables
        assert policies == len(TENANT_TABLES) + 3 + 6
    finally:
        os.environ["MIGRATION_DATABASE_URL"] = original_url
        get_settings.cache_clear()
        await _drop_scratch()


async def test_orm_metadata_matches_database():
    """Không có model nào lệch migration (drift)."""
    import app.models  # noqa: F401
    from app.db.base import Base

    # Đọc schema bằng connection quản trị: app_rw chỉ thấy cột nó có quyền (đúng thiết kế)
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
                ),
                {"tables": list(Base.metadata.tables)},
            )
        ).all()
        extra = (
            (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                    )
                )
            )
            .scalars()
            .all()
        )
    await engine.dispose()

    db_columns: dict[str, set[str]] = defaultdict(set)
    for table_name, column_name in rows:
        db_columns[table_name].add(column_name)

    for name, table in Base.metadata.tables.items():
        assert set(table.columns.keys()) == db_columns[name], f"bảng {name} lệch cột"

    # `app_rls_secret` là bảng hạ tầng RLS (không có ORM model, không role ứng dụng nào đọc được).
    assert set(extra) - set(Base.metadata.tables) == {"alembic_version", "app_rls_secret"}


async def test_enum_values_match_database():
    """Giá trị enum trong DB khớp với StrEnum của ORM."""
    from app.db.base import (
        AgentKey,
        AgentRunStatus,
        AnalysisMode,
        AnalysisStatus,
        ChannelSource,
        DataMode,
        EvidenceSource,
        JobStatus,
        MembershipRole,
        ReportFormat,
        TenantPlan,
        UsageKind,
    )

    expected = {
        "tenant_plan": TenantPlan,
        "membership_role": MembershipRole,
        "analysis_mode": AnalysisMode,
        "data_mode": DataMode,
        "analysis_status": AnalysisStatus,
        "agent_key": AgentKey,
        "agent_run_status": AgentRunStatus,
        "evidence_source": EvidenceSource,
        "channel_source": ChannelSource,
        "report_format": ReportFormat,
        "usage_kind": UsageKind,
        "job_status": JobStatus,
    }

    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT t.typname, e.enumlabel FROM pg_type t "
                    "JOIN pg_enum e ON e.enumtypid = t.oid WHERE t.typname = ANY(:names)"
                ),
                {"names": list(expected)},
            )
        ).all()
    await engine.dispose()

    db_values: dict[str, set[str]] = defaultdict(set)
    for type_name, label in rows:
        db_values[type_name].add(label)

    assert set(db_values) == set(expected)
    for type_name, enum_cls in expected.items():
        assert db_values[type_name] == {member.value for member in enum_cls}, f"enum {type_name} lệch"


async def test_role_password_requires_explicit_env_in_production(monkeypatch):
    """Production không được dùng chung một mật khẩu cho nhiều role."""
    import importlib

    module = importlib.import_module("migrations.versions.0004_security_roles")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("APP_AUTH_DB_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        module._role_password("APP_AUTH_DB_PASSWORD")

    monkeypatch.setenv("APP_AUTH_DB_PASSWORD", "mat-khau-rieng")
    assert module._role_password("APP_AUTH_DB_PASSWORD") == "mat-khau-rieng"


async def test_ops_tables_owned_by_migrator_and_not_readable_by_auth():
    """Bảng vận hành phải thuộc `app_migrator` và không mở cho `app_auth`.

    Migration chạy bằng superuser (dev/CI) từng để bảng thuộc `postgres`; migration 0012 sửa lại.
    """
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    ops_tables = ("backup_runs", "restore_drills", "alert_deliveries", "ops_flags")
    async with engine.connect() as conn:
        owners = dict(
            (
                await conn.execute(
                    text(
                        "SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND c.relname = ANY(:tables)"
                    ),
                    {"tables": list(ops_tables)},
                )
            ).all()
        )
        auth_grants = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.role_table_grants "
                    "WHERE grantee = 'app_auth' AND table_name = ANY(:tables)"
                ),
                {"tables": list(ops_tables)},
            )
        ).scalar_one()
    await engine.dispose()

    assert set(owners) == set(ops_tables), owners
    assert set(owners.values()) == {"app_migrator"}, owners
    assert int(auth_grants) == 0
