"""Xoay khoá ký identity context RLS (`RLS_SIGNING_KEY`).

Khoá nằm ở hai nơi và **phải** khớp nhau: env runtime của api/worker và bảng `app_rls_secret`
(đọc bởi hàm xác minh `SECURITY DEFINER`). Script này cập nhật phía database; sau đó deploy env
mới cho api/worker.

Quy trình (không downtime nếu làm đúng thứ tự):

1. Sinh khoá mới: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. Chạy script này với `MIGRATION_DATABASE_URL` (credential của service `migrate`).
3. Cập nhật `RLS_SIGNING_KEY` cho api/worker và rolling restart.

Trong khoảng giữa (2) và (3), chữ ký cũ **không** còn hợp lệ → policy trả 0 dòng (fail-closed,
request lỗi 403/500 chứ không rò dữ liệu). Vì vậy hãy làm (2) và (3) trong cùng một cửa sổ deploy,
hoặc chấp nhận gián đoạn ngắn. Chạy lại (3) trước (2) cũng fail-closed theo cùng cơ chế.

Chỉ superuser hoặc `app_definer` được ghi vào `app_rls_secret` (bảng FORCE RLS, không policy).
"""

from __future__ import annotations

import asyncio
import os
import sys

import asyncpg

MIN_KEY_LENGTH = 32


def _dsn() -> str:
    dsn = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("Thiếu MIGRATION_DATABASE_URL (credential của service migrate)")
    return dsn.replace("postgresql+asyncpg://", "postgresql://")


async def _rotate() -> None:
    key = os.environ.get("RLS_SIGNING_KEY", "")
    if len(key) < MIN_KEY_LENGTH:
        raise SystemExit(f"RLS_SIGNING_KEY phải dài ít nhất {MIN_KEY_LENGTH} ký tự")

    conn = await asyncpg.connect(_dsn())
    try:
        role, is_super, can_definer = await conn.fetchrow(
            "SELECT current_user, "
            "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
            "pg_has_role(current_user, 'app_definer', 'USAGE')"
        )
        if not (is_super or can_definer):
            raise SystemExit(
                f"Role '{role}' không được ghi app_rls_secret: cần superuser hoặc thành viên app_definer"
            )
        async with conn.transaction():
            updated = await conn.fetchval(
                "UPDATE app_rls_secret SET secret = convert_to($1, 'UTF8'), updated_at = now() "
                "WHERE id = 1 RETURNING id",
                key,
            )
            if updated is None:
                raise SystemExit("Không tìm thấy hàng app_rls_secret id = 1 (đã chạy migration 0006?)")
        print("Đã cập nhật khoá ký trong app_rls_secret.")
        print("Bước tiếp theo: đặt RLS_SIGNING_KEY mới cho api/worker rồi rolling restart.")
        print("Kiểm tra: curl -s localhost:8000/api/v1/health/ready")
    finally:
        await conn.close()


if __name__ == "__main__":
    try:
        asyncio.run(_rotate())
    except asyncpg.PostgresError as exc:  # pragma: no cover - lỗi vận hành
        sys.exit(f"Lỗi database: {exc}")
