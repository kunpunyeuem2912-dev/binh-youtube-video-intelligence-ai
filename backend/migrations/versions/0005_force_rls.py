"""FORCE RLS cho mọi bảng tenant + thu hồi quyền tạo object ngoài schema.

Hai lỗ hổng được đóng ở đây:

1. **Chủ bảng bỏ qua RLS**: `users`/`tenants` đã `FORCE ROW LEVEL SECURITY` từ `0003`, nhưng
   16 bảng tenant còn lại thì chưa. Vì `app_migrator` là chủ các bảng đó, role này đọc được
   dữ liệu của **mọi** tenant. Bật `FORCE` cho tất cả → credential migration không còn là
   đường đọc dữ liệu người dùng.
2. **Tạo object để che (shadow) hàm policy**: role ứng dụng không được `CREATE` trên schema
   `public` hay trên database, nên không thể tạo hàm/bảng trùng tên để đánh lừa policy.

Lưu ý cho migration tương lai: vì bảng đã `FORCE RLS`, câu lệnh backfill chạy bằng
`app_migrator` sẽ bị policy lọc. Migration cần đọc/ghi toàn bộ dữ liệu phải
`ALTER TABLE ... NO FORCE ROW LEVEL SECURITY` trước và bật lại sau (role chủ bảng được phép).
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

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

FORCED_ALREADY = ("users", "tenants")
APP_ROLES = ("app_rw", "app_auth", "app_worker")


def _table_exists(conn, name: str) -> bool:
    return bool(
        conn.execute(
            text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"}
        ).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    for table in TENANT_TABLES + FORCED_ALREADY:
        if _table_exists(conn, table):
            conn.execute(text(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY'))

    # Role ứng dụng chỉ đọc/ghi dữ liệu, không tạo object trong schema public.
    conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
    for role in APP_ROLES:
        conn.execute(text(f'REVOKE CREATE ON SCHEMA public FROM "{role}"'))
    conn.execute(
        text(
            "DO $$ BEGIN "
            "EXECUTE format('REVOKE CREATE ON DATABASE %I FROM PUBLIC', current_database()); "
            "END $$"
        )
    )
    for role in APP_ROLES:
        conn.execute(
            text(
                "DO $$ BEGIN "
                f"EXECUTE format('REVOKE CREATE ON DATABASE %I FROM {{role}}', current_database()); "
                "END $$".format(role=role)
            )
        )


def downgrade() -> None:
    conn = op.get_bind()
    for table in TENANT_TABLES:
        if _table_exists(conn, table):
            conn.execute(text(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY'))
    for role in APP_ROLES:
        conn.execute(text(f'GRANT CREATE ON SCHEMA public TO "{role}"'))
