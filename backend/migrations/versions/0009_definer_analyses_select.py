"""Cho `app_definer` đọc `analyses` để hàm phát hiện việc kẹt chạy được.

`worker_tenant_ids_with_stale_work()` là `SECURITY DEFINER` thuộc `app_definer` (role
`NOLOGIN BYPASSRLS`). `app_definer` chỉ có `SELECT` trên vài bảng phục vụ hàm hẹp; thiếu
`analyses` nên hàm lỗi `permission denied` dù đã grant `EXECUTE` cho `app_worker`.

Hàm chỉ trả `tenant_id` (distinct), không trả nội dung phân tích. Giữ nguyên mô hình
least privilege: `app_definer` không đăng nhập được, quyền chỉ dùng qua đúng hàm đã liệt kê.
"""

from __future__ import annotations

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON analyses TO app_definer")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON analyses FROM app_definer")
