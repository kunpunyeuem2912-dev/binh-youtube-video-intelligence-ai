"""Chụp và trả lại verifier mật khẩu role cấp cluster quanh lúc chạy migration (R-7).

Migration 0002/0004 ghi `ALTER ROLE ... PASSWORD`, mà role là cấp cluster: chạy test trên
`byvia_test` vẫn đổi mật khẩu role mà stack dev đang dùng. Module này giữ nguyên verifier
(`pg_authid.rolpassword`) trước khi migrate và trả lại sau khi xong.
"""

from __future__ import annotations

import asyncpg

APP_ROLES = (
    "app_rw",
    "app_auth",
    "app_worker",
    "app_migrator",
    "app_definer",
    "app_auditor",
)


async def snapshot_role_passwords(
    admin_dsn: str, roles: tuple[str, ...] = APP_ROLES
) -> dict[str, str | None]:
    conn = await asyncpg.connect(admin_dsn)
    try:
        rows = await conn.fetch(
            "SELECT rolname, rolpassword FROM pg_authid WHERE rolname = ANY($1::text[])",
            list(roles),
        )
    finally:
        await conn.close()
    return {row["rolname"]: row["rolpassword"] for row in rows}


async def restore_role_passwords(admin_dsn: str, snapshot: dict[str, str | None]) -> None:
    """Trả lại đúng verifier cũ; role không có mật khẩu được đặt lại `PASSWORD NULL`."""

    if not snapshot:
        return
    conn = await asyncpg.connect(admin_dsn)
    try:
        for role, verifier in snapshot.items():
            if verifier is None:
                stmt = await conn.fetchval("SELECT format('ALTER ROLE %I PASSWORD NULL', $1::text)", role)
            else:
                stmt = await conn.fetchval(
                    "SELECT format('ALTER ROLE %I PASSWORD %L', $1::text, $2::text)",
                    role,
                    verifier,
                )
            await conn.execute(stmt)
    finally:
        await conn.close()
