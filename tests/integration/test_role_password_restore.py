"""R-7: chạy pytest không được để lại mật khẩu role cluster đã bị đổi.

Migration 0002/0004 chạy `ALTER ROLE ... PASSWORD` nên `alembic upgrade head` trên DB test sẽ
đổi mật khẩu role dùng chung của cluster. Test này chứng minh cơ chế snapshot/restore trả lại
đúng verifier, dùng role tạm để không đụng role thật.
"""

from __future__ import annotations

import os
import uuid

import asyncpg
import pytest
from role_password_guard import restore_role_passwords, snapshot_role_passwords

ADMIN_DSN = (
    f"postgresql://{os.environ.get('TEST_DB_ADMIN_USER', 'postgres')}:"
    f"{os.environ.get('TEST_DB_ADMIN_PASSWORD', 'byvia')}@"
    f"{os.environ.get('TEST_DB_HOST', '127.0.0.1')}:{os.environ.get('TEST_DB_PORT', '5432')}/postgres"
)


@pytest.mark.asyncio
async def test_restore_role_passwords_puts_back_exact_verifier() -> None:
    role = f"byvia_restore_probe_{uuid.uuid4().hex[:8]}"
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute(f"CREATE ROLE \"{role}\" LOGIN PASSWORD 'probe-mot'")
        before = await snapshot_role_passwords(ADMIN_DSN, (role,))
        assert role in before and before[role], "role probe phải có verifier"

        await admin.execute(f"ALTER ROLE \"{role}\" PASSWORD 'probe-hai'")
        changed = await snapshot_role_passwords(ADMIN_DSN, (role,))
        assert changed[role] != before[role], "đổi mật khẩu phải đổi verifier"

        await restore_role_passwords(ADMIN_DSN, before)

        after = await snapshot_role_passwords(ADMIN_DSN, (role,))
        assert after[role] == before[role], "restore phải trả lại đúng verifier ban đầu"
    finally:
        await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
        await admin.close()
