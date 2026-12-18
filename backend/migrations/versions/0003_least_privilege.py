"""Least privilege cho `users` và `tenants`.

Trước migration này `app_rw` đọc được toàn bộ `users` (kể cả `password_hash`) và `tenants`.
Sau migration:

- RLS theo hàng: mỗi phiên chỉ thấy chính user của mình (`app.user_id`) và tenant hiện tại
  (`app.tenant_id`). Không context → 0 dòng.
- Các luồng buộc phải tra cứu toàn cục (đăng nhập theo email, kiểm tra slug, danh bạ thành viên,
  danh sách workspace của tôi) đi qua hàm `SECURITY DEFINER` chỉ trả về đúng cột cần dùng.
- `app_rw` không còn quyền `DELETE` trên hai bảng này (xoá mềm bằng `status`).

Role là đối tượng cấp cluster nên downgrade chỉ thu hồi policy/quyền của database hiện tại,
không DROP ROLE, không xoá dữ liệu.
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

HELPER_FUNCTIONS = (
    """
    CREATE OR REPLACE FUNCTION app_current_user_id() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT nullif(current_setting('app.user_id', true), '')::uuid
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_current_tenant_id() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT nullif(current_setting('app.tenant_id', true), '')::uuid
    $$
    """,
)

# (tên hàm, chữ ký tham số cho GRANT/REVOKE)
SECURITY_DEFINER_FUNCTIONS = (
    (
        """
        CREATE OR REPLACE FUNCTION auth_user_by_email(p_email citext)
        RETURNS TABLE (
            id uuid,
            email citext,
            full_name text,
            status text,
            is_email_verified boolean,
            password_hash text,
            failed_login_count smallint,
            locked_until timestamptz,
            last_login_at timestamptz
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.email, u.full_name::text, u.status::text, u.is_email_verified,
                   u.password_hash, u.failed_login_count, u.locked_until, u.last_login_at
            FROM users u
            WHERE u.email = p_email
        $$
        """,
        "auth_user_by_email(citext)",
    ),
    (
        """
        CREATE OR REPLACE FUNCTION auth_tenant_slug_exists(p_slug text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (SELECT 1 FROM tenants t WHERE t.slug = p_slug)
        $$
        """,
        "auth_tenant_slug_exists(text)",
    ),
    (
        """
        CREATE OR REPLACE FUNCTION tenant_member_directory()
        RETURNS TABLE (id uuid, email citext, full_name text, status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.email, u.full_name::text, u.status::text
            FROM users u
            WHERE u.id IN (
                SELECT m.user_id FROM memberships m WHERE m.tenant_id = app_current_tenant_id()
            )
        $$
        """,
        "tenant_member_directory()",
    ),
    (
        """
        CREATE OR REPLACE FUNCTION worker_tenant_ids_with_jobs()
        RETURNS TABLE (tenant_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT DISTINCT j.tenant_id
            FROM background_jobs j
            WHERE j.status = 'queued' AND j.run_after <= now()
        $$
        """,
        "worker_tenant_ids_with_jobs()",
    ),
    (
        """
        CREATE OR REPLACE FUNCTION my_workspaces()
        RETURNS TABLE (tenant_id uuid, name text, slug text, role text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT t.id, t.name::text, t.slug::text, m.role::text
            FROM memberships m
            JOIN tenants t ON t.id = m.tenant_id
            WHERE m.user_id = app_current_user_id() AND m.status = 'active'
            ORDER BY t.name
        $$
        """,
        "my_workspaces()",
    ),
)

ROW_POLICIES = {
    "users": (
        ("users_self_select", "FOR SELECT", "USING (id = app_current_user_id())"),
        (
            "users_self_insert",
            "FOR INSERT",
            "WITH CHECK (id = app_current_user_id())",
        ),
        (
            "users_self_update",
            "FOR UPDATE",
            "USING (id = app_current_user_id()) WITH CHECK (id = app_current_user_id())",
        ),
    ),
    "tenants": (
        ("tenants_self_select", "FOR SELECT", "USING (id = app_current_tenant_id())"),
        (
            "tenants_self_insert",
            "FOR INSERT",
            "WITH CHECK (id = app_current_tenant_id())",
        ),
        (
            "tenants_self_update",
            "FOR UPDATE",
            "USING (id = app_current_tenant_id()) WITH CHECK (id = app_current_tenant_id())",
        ),
    ),
}


def upgrade() -> None:
    for statement in HELPER_FUNCTIONS:
        op.execute(statement)
    op.execute("GRANT EXECUTE ON FUNCTION app_current_user_id() TO app_rw")
    op.execute("GRANT EXECUTE ON FUNCTION app_current_tenant_id() TO app_rw")

    for table, policies in ROW_POLICIES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for name, command, clause in policies:
            op.execute(f"CREATE POLICY {name} ON {table} {command} {clause}")
        op.execute(f"REVOKE DELETE, TRUNCATE ON {table} FROM app_rw")

    for statement, signature in SECURITY_DEFINER_FUNCTIONS:
        op.execute(statement)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_rw")


def downgrade() -> None:
    for _, signature in SECURITY_DEFINER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM app_rw")
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")

    for table, policies in ROW_POLICIES.items():
        for name, _command, _clause in policies:
            op.execute(f"DROP POLICY IF EXISTS {name} ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        # Khôi phục đúng quyền mà 0002 đã cấp (downgrade phải trả lại trạng thái cũ)
        op.execute(f"GRANT DELETE ON {table} TO app_rw")

    op.execute("REVOKE ALL ON FUNCTION app_current_user_id() FROM app_rw")
    op.execute("REVOKE ALL ON FUNCTION app_current_tenant_id() FROM app_rw")
    op.execute("DROP FUNCTION IF EXISTS app_current_user_id()")
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant_id()")
