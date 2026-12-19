"""Xoay `RLS_SIGNING_KEY` không downtime: hai khoá cùng hợp lệ, rollback, finalize.

Kiểm bằng chính hàm xác minh trong PostgreSQL (`app_identity_signature_matches`), không mock:
- sau `prepare`, chữ ký bằng khoá cũ **và** khoá mới đều được chấp nhận;
- `rollback` đưa khoá cũ về hiện tại và khoá mới bị từ chối;
- `finalize` xoá khoá cũ, khoá cũ bị từ chối (fail closed).
"""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

TOOL = Path(__file__).resolve().parents[2] / "tools" / "rls_rotate.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("rls_rotate_cycle", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["rls_rotate_cycle"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


@pytest.fixture
async def conn():
    import asyncpg

    dsn = os.environ["MIGRATION_DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    connection = await asyncpg.connect(dsn)
    try:
        yield connection
    finally:
        await connection.close()


@pytest.fixture
async def original_key(conn):
    row = await conn.fetchrow("SELECT secret FROM app_rls_secret WHERE id = 1")
    return row["secret"].decode()


@pytest.fixture(autouse=True)
async def restore_key_after_test(conn, original_key):
    """Xoay khoá là thao tác toàn cụm: trả DB + env về nguyên trạng để test khác không bị lệch."""
    saved_env = os.environ.get("RLS_SIGNING_KEY")
    yield
    os.environ["RLS_SIGNING_KEY"] = original_key
    await tool._cmd_prepare(conn, force=True)
    await tool._cmd_finalize(conn, yes=True)
    if saved_env is None:
        os.environ.pop("RLS_SIGNING_KEY", None)
    else:
        os.environ["RLS_SIGNING_KEY"] = saved_env


async def _accepted(conn, key: str) -> bool:
    return await tool._signature_accepted(conn, key, "user:1:2:3")


async def test_rotation_cycle_keeps_old_key_valid_until_finalize(conn, original_key):
    new_key = "rotation-" + secrets.token_urlsafe(32)

    assert await _accepted(conn, original_key) is True
    assert await _accepted(conn, new_key) is False

    os.environ["RLS_SIGNING_KEY"] = new_key
    assert await tool._cmd_prepare(conn, force=True) == 0

    assert await _accepted(conn, new_key) is True, "khoá mới phải dùng được ngay"
    assert await _accepted(conn, original_key) is True, "khoá cũ vẫn phải dùng được (rolling)"

    assert await tool._cmd_finalize(conn, yes=True) == 0
    assert await _accepted(conn, new_key) is True
    assert await _accepted(conn, original_key) is False, "sau finalize khoá cũ phải bị từ chối"


async def test_rollback_restores_previous_key(conn, original_key):
    new_key = "rotation-" + secrets.token_urlsafe(32)
    os.environ["RLS_SIGNING_KEY"] = new_key
    assert await tool._cmd_prepare(conn, force=True) == 0

    assert await tool._cmd_rollback(conn, yes=True) == 0

    assert await _accepted(conn, original_key) is True
    assert await _accepted(conn, new_key) is False
    row = await conn.fetchrow("SELECT secret, previous_secret FROM app_rls_secret WHERE id = 1")
    assert row["secret"].decode() == original_key
    assert row["previous_secret"] is None


async def test_prepare_is_idempotent_when_key_unchanged(conn, original_key):
    os.environ["RLS_SIGNING_KEY"] = original_key
    assert await tool._cmd_prepare(conn, force=True) == 0
    row = await conn.fetchrow("SELECT previous_secret FROM app_rls_secret WHERE id = 1")
    assert row["previous_secret"] is None, "không được dồn khoá khi env đã trùng DB"


async def test_prepare_rejects_short_key(conn):
    os.environ["RLS_SIGNING_KEY"] = "ngan"
    assert await tool._cmd_prepare(conn, force=True) == 2


async def test_finalize_without_previous_key_is_noop(conn, original_key):
    os.environ["RLS_SIGNING_KEY"] = original_key
    assert await tool._cmd_finalize(conn, yes=True) == 0


async def test_finalize_requires_confirmation(conn, original_key):
    new_key = "rotation-" + secrets.token_urlsafe(32)
    os.environ["RLS_SIGNING_KEY"] = new_key
    assert await tool._cmd_prepare(conn, force=True) == 0
    try:
        assert await tool._cmd_finalize(conn, yes=False) == 2
        row = await conn.fetchrow("SELECT previous_secret FROM app_rls_secret WHERE id = 1")
        assert row["previous_secret"] is not None
    finally:
        os.environ["RLS_SIGNING_KEY"] = original_key
        await tool._cmd_prepare(conn, force=True)
        await tool._cmd_finalize(conn, yes=True)


async def test_verify_reports_fail_closed_for_unknown_key(conn, original_key, capsys):
    os.environ["RLS_SIGNING_KEY"] = "khoa-la-hoan-toan-" + secrets.token_urlsafe(24)
    assert await tool._cmd_verify(conn) == 0
    output = capsys.readouterr().out
    assert "fail-closed" in output


async def test_verify_detects_key_present_in_database(conn, original_key, capsys):
    os.environ["RLS_SIGNING_KEY"] = original_key
    assert await tool._cmd_verify(conn) == 0
    assert "khoá env được chấp nhận" in capsys.readouterr().out


async def test_maintenance_window_flag_written_to_database(conn):
    await tool._cmd_window(conn, True, 5, "test window")
    row = await conn.fetchrow(
        "SELECT value::text AS value, expires_at FROM ops_flags WHERE name = $1", tool.FLAG_NAME
    )
    value = json.loads(row["value"])
    assert value["enabled"] is True
    assert value["reason"] == "test window"
    assert row["expires_at"] is not None

    await tool._cmd_window(conn, False, 5, "dong cua so")
    row = await conn.fetchrow(
        "SELECT value::text AS value, expires_at FROM ops_flags WHERE name = $1", tool.FLAG_NAME
    )
    assert json.loads(row["value"])["enabled"] is False
    assert row["expires_at"] is None
