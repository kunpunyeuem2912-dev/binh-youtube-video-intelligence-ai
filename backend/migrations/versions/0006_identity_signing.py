"""Identity context có chữ ký HMAC + worker chỉ trong tenant của job.

Ba lỗ hổng được đóng:

1. **Tin `app.user_id`**: trước đây policy đọc thẳng GUC do ứng dụng đặt, nên SQL injection
   đủ mạnh có thể `SET app.user_id = <nạn nhân>` rồi đọc dữ liệu người đó trong cùng tenant.
   Nay mỗi context phải kèm `app.identity_sig` = HMAC-SHA256(khoá, `user:<user>:<tenant>:<exp>`).
   Khoá nằm trong bảng `app_rls_secret` (FORCE RLS, **không** policy → chính chủ bảng cũng
   không đọc được) và chỉ đi ra qua hàm `SECURITY DEFINER` của `app_definer`. Tiến trình
   ứng dụng giữ khoá trong bộ nhớ, không gửi xuống database session → kẻ chèn SQL không
   ký được danh tính khác. Thiếu/sai/hết hạn chữ ký → `app_identity_verified_user()` = NULL
   → policy trả 0 dòng.
2. **Worker đọc mọi tenant**: policy cũ có nhánh `current_user = 'app_worker'` cho phép role
   này đọc/ghi toàn bộ dữ liệu tenant. Nhánh đó bị **xoá**. Worker phải ký context riêng
   (`worker:<tenant>:<exp>` trong `app.worker_sig`) và chỉ thấy đúng tenant đang xử lý;
   chữ ký worker chỉ có hiệu lực khi `session_user = 'app_worker'`.
3. **Hàm definer dùng danh tính chưa xác minh**: `tenant_member_directory()`/`my_workspaces()`
   đọc `app.user_id` trực tiếp; nay chúng dùng danh tính đã ký. Nhánh `current_user = 'app_worker'`
   trong `tenant_member_directory()` là code chết (trong hàm definer, `current_user` là chủ hàm),
   được thay bằng kiểm tra tenant worker đã ký.

Migration cần role có quyền thay đổi object của `app_definer` (superuser hoặc thành viên
`app_definer`) vì phải `CREATE OR REPLACE` các hàm definer. Đây là credential **chỉ** dùng cho
service `migrate`, không xuất hiện ở API/worker (xem `SECURITY_PLAN.md` §6).

Downgrade: khôi phục policy của `0004`, xoá hàm/bảng mới. Không drop role, không xoá dữ liệu.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

revision = "0006"
down_revision = "0005"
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

APP_ROLES = ("app_rw", "app_auth", "app_worker", "app_migrator")
POLICY_NAMES = (
    "tenant_isolation",
    "memberships_select",
    "memberships_insert",
    "memberships_update",
    "memberships_delete",
)

NEW_FUNCTIONS = (
    "app_identity_verified_user()",
    "app_identity_verified_user_tenant()",
    "app_identity_verified_context()",
    "app_identity_verified_worker_tenant()",
)

UUID_RE = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

# Xác minh một lần cho cả user_id và tenant_id (mỗi policy chỉ cần một trong hai).
VERIFY_CONTEXT_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_context()
RETURNS TABLE (user_id uuid, tenant_id uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_user text := nullif(current_setting('app.user_id', true), '');
    v_tenant text := coalesce(nullif(current_setting('app.tenant_id', true), ''), '');
    v_exp text := nullif(current_setting('app.identity_exp', true), '');
    v_sig text := nullif(current_setting('app.identity_sig', true), '');
    v_key bytea;
    v_message bytea;
BEGIN
    -- Worker có context riêng; không dùng được context người dùng.
    IF session_user = 'app_worker' THEN
        RETURN;
    END IF;
    IF v_user IS NULL OR v_exp IS NULL OR v_sig IS NULL THEN
        RETURN;
    END IF;
    v_user := lower(v_user);
    v_tenant := lower(v_tenant);
    IF v_user !~ '{UUID_RE}' THEN
        RETURN;
    END IF;
    IF v_tenant <> '' AND v_tenant !~ '{UUID_RE}' THEN
        RETURN;
    END IF;
    IF v_exp !~ '^[0-9]{{1,12}}$' THEN
        RETURN;
    END IF;
    IF v_exp::bigint <= floor(extract(epoch FROM now()))::bigint THEN
        RETURN;
    END IF;
    SELECT s.secret INTO v_key FROM app_rls_secret s WHERE s.id = 1;
    IF v_key IS NULL THEN
        RETURN;
    END IF;
    v_message := convert_to('user:' || v_user || ':' || v_tenant || ':' || v_exp, 'UTF8');
    IF encode(public.hmac(v_message, v_key, 'sha256'), 'hex')
       <> lower(v_sig) THEN
        RETURN;
    END IF;
    RETURN QUERY SELECT v_user::uuid, nullif(v_tenant, '')::uuid;
END
$$
"""

# Context worker: chỉ tenant của job, chỉ có hiệu lực với session đăng nhập bằng app_worker.
VERIFY_WORKER_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_worker_tenant() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_tenant text := nullif(current_setting('app.worker_tenant', true), '');
    v_exp text := nullif(current_setting('app.worker_exp', true), '');
    v_sig text := nullif(current_setting('app.worker_sig', true), '');
    v_key bytea;
    v_message bytea;
BEGIN
    IF session_user <> 'app_worker' THEN
        RETURN NULL;
    END IF;
    IF v_tenant IS NULL OR v_exp IS NULL OR v_sig IS NULL THEN
        RETURN NULL;
    END IF;
    v_tenant := lower(v_tenant);
    IF v_tenant !~ '{UUID_RE}' THEN
        RETURN NULL;
    END IF;
    IF v_exp !~ '^[0-9]{{1,12}}$' THEN
        RETURN NULL;
    END IF;
    IF v_exp::bigint <= floor(extract(epoch FROM now()))::bigint THEN
        RETURN NULL;
    END IF;
    SELECT s.secret INTO v_key FROM app_rls_secret s WHERE s.id = 1;
    IF v_key IS NULL THEN
        RETURN NULL;
    END IF;
    v_message := convert_to('worker:' || v_tenant || ':' || v_exp, 'UTF8');
    IF encode(public.hmac(v_message, v_key, 'sha256'), 'hex')
       <> lower(v_sig) THEN
        RETURN NULL;
    END IF;
    RETURN v_tenant::uuid;
END
$$
"""

HELPER_SQL = (
    """
    CREATE OR REPLACE FUNCTION app_identity_verified_user() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT c.user_id FROM app_identity_verified_context() c
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_identity_verified_user_tenant() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT c.tenant_id FROM app_identity_verified_context() c
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_current_user_id() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT app_identity_verified_user()
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_current_tenant_id() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT app_identity_verified_user_tenant()
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_authorized_tenant_ids() RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT m.tenant_id FROM memberships m
        WHERE m.user_id = app_identity_verified_user() AND m.status = 'active'
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_tenant_admin(p_tenant uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM memberships m
            WHERE m.tenant_id = p_tenant
              AND m.user_id = app_identity_verified_user()
              AND m.status = 'active'
              AND m.role IN ('owner', 'admin')
        )
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_tenant_has_no_members(p_tenant uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT NOT EXISTS (SELECT 1 FROM memberships m WHERE m.tenant_id = p_tenant)
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_invitation_allows_membership(p_tenant uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM invitations i
            JOIN users u ON u.id = app_identity_verified_user()
            WHERE i.tenant_id = p_tenant
              AND i.status = 'pending'
              AND i.expires_at > now()
              AND lower(i.email::text) = lower(u.email::text)
              AND i.token_hash = nullif(current_setting('app.invitation_token', true), '')
        )
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION tenant_member_directory()
    RETURNS TABLE (id uuid, email citext, full_name text, status text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT u.id, u.email, u.full_name::text, u.status::text
        FROM users u
        WHERE u.id IN (SELECT m.user_id FROM memberships m WHERE m.tenant_id = app_current_tenant_id())
          AND app_current_tenant_id() IN (SELECT app_authorized_tenant_ids())
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION my_workspaces()
    RETURNS TABLE (tenant_id uuid, name text, slug text, role text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT t.id, t.name::text, t.slug::text, m.role::text
        FROM memberships m
        JOIN tenants t ON t.id = m.tenant_id
        WHERE m.user_id = app_identity_verified_user() AND m.status = 'active'
        ORDER BY t.name
    $$
    """,
)

TENANT_MATCH = "(tenant_id = app_current_tenant_id() AND tenant_id IN (SELECT app_authorized_tenant_ids()))"
WORKER_MATCH = "(tenant_id = app_identity_verified_worker_tenant())"


def _require_privilege() -> None:
    conn = op.get_bind()
    allowed = conn.execute(
        text(
            "SELECT rolsuper OR pg_has_role(current_user, 'app_definer', 'MEMBER') "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).scalar()
    if not allowed:
        raise RuntimeError(
            "Migration 0006 cần role có quyền thay đổi object của app_definer "
            "(superuser hoặc thành viên app_definer). Dùng MIGRATION_DATABASE_URL của service migrate."
        )


def _signing_key() -> str:
    value = os.environ.get("RLS_SIGNING_KEY", "").strip()
    if len(value) >= 32:
        return value
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise RuntimeError("Thiếu RLS_SIGNING_KEY (>= 32 ký tự): production không dùng khoá mặc định")
    return "dev-rls-signing-key-change-me-32-bytes"


def _create_secret_table() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app_rls_secret (
            id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            secret bytea NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        text(
            "INSERT INTO app_rls_secret (id, secret) VALUES (1, convert_to(:key, 'UTF8')) "
            "ON CONFLICT (id) DO UPDATE SET secret = EXCLUDED.secret, updated_at = now()"
        ).bindparams(key=_signing_key())
    )
    # FORCE + không policy: ngay cả chủ bảng (app_migrator) cũng không đọc được.
    op.execute("ALTER TABLE app_rls_secret ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE app_rls_secret FORCE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON app_rls_secret FROM PUBLIC")
    for role in APP_ROLES:
        op.execute(f"REVOKE ALL ON app_rls_secret FROM {role}")
    # Chủ bảng là app_definer (NOLOGIN, BYPASSRLS) → role DDL `app_migrator` không đọc được.
    op.execute("ALTER TABLE app_rls_secret OWNER TO app_definer")
    op.execute("GRANT SELECT ON app_rls_secret TO app_definer")


def _create_functions() -> None:
    for statement in (VERIFY_CONTEXT_SQL, VERIFY_WORKER_SQL):
        op.execute(statement)
    for statement in HELPER_SQL:
        op.execute(statement)

    definer_functions = (
        "app_identity_verified_context()",
        "app_identity_verified_worker_tenant()",
        "app_authorized_tenant_ids()",
        "app_is_tenant_admin(uuid)",
        "app_tenant_has_no_members(uuid)",
        "app_invitation_allows_membership(uuid)",
        "tenant_member_directory()",
        "my_workspaces()",
    )
    for signature in definer_functions:
        op.execute(f"ALTER FUNCTION {signature} OWNER TO app_definer")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")

    # Hàm xác minh chỉ cần cho role nào thực thi policy; app_definer là chủ nên không cần grant.
    for signature in ("app_identity_verified_context()", "app_identity_verified_worker_tenant()"):
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_rw, app_auth, app_worker, app_migrator")
    for signature in (
        "app_current_user_id()",
        "app_current_tenant_id()",
        "app_identity_verified_user()",
        "app_identity_verified_user_tenant()",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_rw, app_auth, app_worker, app_migrator")
    for signature in (
        "app_authorized_tenant_ids()",
        "app_is_tenant_admin(uuid)",
        "app_tenant_has_no_members(uuid)",
        "app_invitation_allows_membership(uuid)",
        "tenant_member_directory()",
        "my_workspaces()",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_rw, app_auth")
    for signature in (
        "app_authorized_tenant_ids()",
        "app_is_tenant_admin(uuid)",
        "app_tenant_has_no_members(uuid)",
        "app_invitation_allows_membership(uuid)",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_worker, app_migrator")

    # Worker không được đọc danh bạ thành viên hay danh sách workspace (dữ liệu cá nhân).
    for signature in ("tenant_member_directory()", "my_workspaces()"):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM app_worker, app_migrator")


def _recreate_policies() -> None:
    for table in TENANT_TABLES:
        for policy in POLICY_NAMES:
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")

    for table in TENANT_TABLES:
        if table == "memberships":
            continue
        if table == "audit_logs":
            using = f"({TENANT_MATCH} OR {WORKER_MATCH})"
            with_check = f"({TENANT_MATCH} OR {WORKER_MATCH} OR tenant_id IS NULL)"
        elif table == "invitations":
            token_match = "token_hash = nullif(current_setting('app.invitation_token', true), '')"
            using = f"({TENANT_MATCH} OR {WORKER_MATCH} OR {token_match})"
            with_check = f"({TENANT_MATCH} OR {WORKER_MATCH} OR {token_match})"
        elif table == "refresh_tokens":
            using = (
                f"({TENANT_MATCH} OR {WORKER_MATCH} OR user_id = app_current_user_id() "
                "OR token_hash = nullif(current_setting('app.refresh_token', true), ''))"
            )
            with_check = f"({TENANT_MATCH} OR {WORKER_MATCH} OR user_id = app_current_user_id())"
        else:
            using = f"({TENANT_MATCH} OR {WORKER_MATCH})"
            with_check = using
        op.execute(f"CREATE POLICY tenant_isolation ON {table} FOR ALL USING {using} WITH CHECK {with_check}")

    op.execute(
        f"""
        CREATE POLICY memberships_select ON memberships FOR SELECT
        USING ({TENANT_MATCH} OR {WORKER_MATCH} OR user_id = app_current_user_id())
        """
    )
    op.execute(
        f"""
        CREATE POLICY memberships_insert ON memberships FOR INSERT
        WITH CHECK (
            tenant_id = app_current_tenant_id()
            AND (
                ({TENANT_MATCH} AND app_is_tenant_admin(tenant_id))
                OR app_tenant_has_no_members(tenant_id)
                OR app_invitation_allows_membership(tenant_id)
            )
        )
        """
    )
    admin_match = f"({TENANT_MATCH} AND app_is_tenant_admin(tenant_id))"
    invite_match = "app_invitation_allows_membership(tenant_id)"
    admin_or_invite = f"({admin_match} OR {invite_match})"
    op.execute(
        f"""
        CREATE POLICY memberships_update ON memberships FOR UPDATE
        USING (tenant_id = app_current_tenant_id() AND {admin_or_invite})
        WITH CHECK (tenant_id = app_current_tenant_id() AND {admin_or_invite})
        """
    )
    op.execute(
        f"""
        CREATE POLICY memberships_delete ON memberships FOR DELETE
        USING (tenant_id = app_current_tenant_id() AND {TENANT_MATCH} AND app_is_tenant_admin(tenant_id))
        """
    )


def _harden_roles() -> None:
    """Siết thuộc tính role và cắt membership chéo (phòng cấu hình sai từ trước)."""
    for role in ("app_rw", "app_auth", "app_worker", "app_migrator"):
        op.execute(f"ALTER ROLE {role} NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION")
    for role in ("app_rw", "app_auth", "app_worker", "app_migrator"):
        op.execute(f"REVOKE app_definer FROM {role}")
        op.execute(f"REVOKE {role} FROM app_definer")
    for table in ("users", "tenants"):
        op.execute(f"REVOKE ALL ON {table} FROM app_worker")


def upgrade() -> None:
    _require_privilege()
    _create_secret_table()
    _create_functions()
    _recreate_policies()
    _harden_roles()


def downgrade() -> None:
    # Trả policy của 0004 (danh tính chưa ký, có nhánh worker đọc mọi tenant).
    for table in TENANT_TABLES:
        for policy in POLICY_NAMES:
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")

    tenant_match = (
        "(tenant_id = app_current_tenant_id() AND tenant_id IN (SELECT app_authorized_tenant_ids()))"
    )
    worker_bypass = "current_user = 'app_worker'"
    match = f"({tenant_match} OR {worker_bypass})"

    for table in TENANT_TABLES:
        if table == "memberships":
            continue
        if table == "audit_logs":
            using, with_check = match, f"({match} OR tenant_id IS NULL)"
        elif table == "invitations":
            token_match = "token_hash = nullif(current_setting('app.invitation_token', true), '')"
            using, with_check = f"({match} OR {token_match})", f"({match} OR {token_match})"
        elif table == "refresh_tokens":
            using = (
                f"({match} OR user_id = app_current_user_id() "
                "OR token_hash = nullif(current_setting('app.refresh_token', true), ''))"
            )
            with_check = f"({match} OR user_id = app_current_user_id())"
        else:
            using = with_check = match
        op.execute(f"CREATE POLICY tenant_isolation ON {table} FOR ALL USING {using} WITH CHECK {with_check}")

    op.execute(
        f"""
        CREATE POLICY memberships_select ON memberships FOR SELECT
        USING ({match} OR user_id = app_current_user_id())
        """
    )
    op.execute(
        f"""
        CREATE POLICY memberships_insert ON memberships FOR INSERT
        WITH CHECK (
            tenant_id = app_current_tenant_id()
            AND (
                ({tenant_match} AND app_is_tenant_admin(tenant_id))
                OR app_tenant_has_no_members(tenant_id)
                OR app_invitation_allows_membership(tenant_id)
            )
        )
        """
    )
    admin_match = f"({tenant_match} AND app_is_tenant_admin(tenant_id))"
    invite_match = "app_invitation_allows_membership(tenant_id)"
    admin_or_invite = f"({admin_match} OR {invite_match})"
    op.execute(
        f"""
        CREATE POLICY memberships_update ON memberships FOR UPDATE
        USING (tenant_id = app_current_tenant_id() AND {admin_or_invite})
        WITH CHECK (tenant_id = app_current_tenant_id() AND {admin_or_invite})
        """
    )
    op.execute(
        f"""
        CREATE POLICY memberships_delete ON memberships FOR DELETE
        USING (tenant_id = app_current_tenant_id() AND {tenant_match} AND app_is_tenant_admin(tenant_id))
        """
    )

    # Khôi phục hàm của 0004 (dùng GUC trực tiếp) và bỏ hàm/bảng mới.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.user_id', true), '')::uuid
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_tenant_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.tenant_id', true), '')::uuid
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_authorized_tenant_ids() RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT m.tenant_id FROM memberships m
            WHERE m.user_id = app_current_user_id() AND m.status = 'active'
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_is_tenant_admin(p_tenant uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.tenant_id = p_tenant
                  AND m.user_id = app_current_user_id()
                  AND m.status = 'active'
                  AND m.role IN ('owner', 'admin')
            )
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION tenant_member_directory()
        RETURNS TABLE (id uuid, email citext, full_name text, status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.email, u.full_name::text, u.status::text
            FROM users u
            WHERE u.id IN (SELECT m.user_id FROM memberships m WHERE m.tenant_id = app_current_tenant_id())
              AND (
                  current_user = 'app_worker'
                  OR app_current_tenant_id() IN (SELECT app_authorized_tenant_ids())
              )
        $$
        """
    )
    op.execute(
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
        """
    )
    for signature in NEW_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute("DROP TABLE IF EXISTS app_rls_secret")
