"""Tách role theo least privilege + RLS không tin GUC + cô lập password hash.

Ba thay đổi lớn:

1. **Role tách biệt**: `app_rw` (API), `app_auth` (chỉ endpoint xác thực), `app_worker`
   (worker job), `app_migrator` (sở hữu schema, chạy migration), `app_definer`
   (NOLOGIN BYPASSRLS — chỉ sở hữu các hàm SECURITY DEFINER hẹp).
2. **RLS kiểm tra membership thật**: policy không chỉ so `app.tenant_id` (GUC có thể bị
   đổi bởi SQL injection) mà còn đòi tenant đó nằm trong tập tenant mà `app.user_id`
   thực sự là thành viên (`app_authorized_tenant_ids()`). Đổi GUC sang tenant khác
   → 0 dòng. Ghi vào tenant khác → vi phạm `WITH CHECK`.
3. **Password hash không đọc được bằng SELECT thường**: `app_rw`/`app_auth` không có
   quyền cột `users.password_hash`; hash chỉ lấy được qua hàm `SECURITY DEFINER`
   `auth_credentials_by_email` / `auth_password_hash_by_id` (chỉ `app_auth` được EXECUTE).

Downgrade trả ownership về `current_user` và khôi phục policy/quyền của 0003;
KHÔNG drop role (role là đối tượng cấp cluster) và không xoá dữ liệu.
"""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

revision = "0004"
down_revision = "0003"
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

LOGIN_ROLES = (
    ("app_auth", "APP_AUTH_DB_PASSWORD"),
    ("app_worker", "APP_WORKER_DB_PASSWORD"),
    ("app_migrator", "APP_MIGRATOR_DB_PASSWORD"),
)

USER_SAFE_COLUMNS = (
    "id",
    "email",
    "full_name",
    "locale",
    "is_email_verified",
    "is_platform_admin",
    "status",
    "failed_login_count",
    "locked_until",
    "last_login_at",
    "created_at",
    "updated_at",
)

USER_INSERT_COLUMNS = USER_SAFE_COLUMNS + ("password_hash",)
USER_UPDATE_COLUMNS = (
    "password_hash",
    "failed_login_count",
    "locked_until",
    "last_login_at",
    "status",
    "updated_at",
)

TENANT_READ_COLUMNS = ("id", "name", "slug", "plan", "status", "settings", "created_at", "updated_at")

DEFINER_FUNCTIONS = (
    "app_current_user_id()",
    "app_current_tenant_id()",
    "app_authorized_tenant_ids()",
    "app_is_tenant_admin(uuid)",
    "app_tenant_has_no_members(uuid)",
    "app_invitation_allows_membership(uuid)",
    "auth_user_by_email(citext)",
    "auth_credentials_by_email(citext)",
    "auth_password_hash_by_id(uuid)",
    "auth_tenant_slug_exists(text)",
    "tenant_member_directory()",
    "my_workspaces()",
    "worker_tenant_ids_with_jobs()",
)

HELPER_SQL = (
    """
    CREATE OR REPLACE FUNCTION app_authorized_tenant_ids() RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT m.tenant_id FROM memberships m
        WHERE m.user_id = app_current_user_id() AND m.status = 'active'
    $$
    """,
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
            JOIN users u ON u.id = app_current_user_id()
            WHERE i.tenant_id = p_tenant
              AND i.status = 'pending'
              AND i.expires_at > now()
              AND lower(i.email::text) = lower(u.email::text)
              AND i.token_hash = nullif(current_setting('app.invitation_token', true), '')
        )
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION auth_credentials_by_email(p_email citext)
    RETURNS TABLE (id uuid, password_hash text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT u.id, u.password_hash FROM users u WHERE u.email = p_email
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION auth_password_hash_by_id(p_user_id uuid)
    RETURNS text
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
        SELECT u.password_hash FROM users u WHERE u.id = p_user_id
    $$
    """,
)

TENANT_MATCH = "(tenant_id = app_current_tenant_id() AND tenant_id IN (SELECT app_authorized_tenant_ids()))"
WORKER_BYPASS = "current_user = 'app_worker'"


def _policy_match() -> str:
    return f"({TENANT_MATCH} OR {WORKER_BYPASS})"


def _role_password(env_key: str) -> str:
    value = os.environ.get(env_key)
    if value:
        return value
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise RuntimeError(
            f"Thiếu {env_key}: production bắt buộc mật khẩu riêng cho từng role, không dùng chung"
        )
    return "app_rw_dev_password"


def _create_roles() -> None:
    conn = op.get_bind()
    for role, env_key in LOGIN_ROLES:
        password = _role_password(env_key)
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar()
        if not exists:
            conn.execute(text(f"CREATE ROLE {role} LOGIN"))
        # Đặt mật khẩu qua format() để không nối chuỗi SQL bằng tay
        statement = conn.execute(
            text("SELECT format('ALTER ROLE %I PASSWORD %L', cast(:r as text), cast(:p as text))"),
            {"r": role, "p": password},
        ).scalar()
        conn.execute(text(statement))
    exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'app_definer'")).scalar()
    if not exists:
        conn.execute(text("CREATE ROLE app_definer NOLOGIN BYPASSRLS"))
    else:
        conn.execute(text("ALTER ROLE app_definer NOLOGIN BYPASSRLS"))


def _transfer_ownership() -> None:
    op.execute("GRANT CREATE ON SCHEMA public TO app_migrator")
    op.execute(
        """
        DO $$
        DECLARE r record;
        BEGIN
            FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
                EXECUTE format('ALTER TABLE public.%I OWNER TO app_migrator', r.tablename);
            END LOOP;
            FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
                EXECUTE format('ALTER SEQUENCE public.%I OWNER TO app_migrator', r.sequencename);
            END LOOP;
            FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                     WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP
                EXECUTE format('ALTER TYPE public.%I OWNER TO app_migrator', r.typname);
            END LOOP;
        END
        $$;
        """
    )
    op.execute(
        "GRANT SELECT ON users, tenants, memberships, invitations, background_jobs TO app_definer"
    )


def _recreate_policies() -> None:
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")

    for table in TENANT_TABLES:
        if table == "memberships":
            continue
        if table == "audit_logs":
            using = _policy_match()
            with_check = f"({_policy_match()} OR tenant_id IS NULL)"
        elif table == "invitations":
            token_match = "token_hash = nullif(current_setting('app.invitation_token', true), '')"
            using = f"({_policy_match()} OR {token_match})"
            # người được mời cập nhật lời mời của chính mình (status='accepted') bằng token
            with_check = f"({_policy_match()} OR {token_match})"
        elif table == "refresh_tokens":
            using = (
                f"({_policy_match()} OR user_id = app_current_user_id() "
                "OR token_hash = nullif(current_setting('app.refresh_token', true), ''))"
            )
            with_check = f"({_policy_match()} OR user_id = app_current_user_id())"
        else:
            using = _policy_match()
            with_check = _policy_match()
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} FOR ALL USING {using} WITH CHECK {with_check}"
        )

    # memberships: tách theo lệnh để không ai tự thêm mình vào tenant người khác
    op.execute(
        f"""
        CREATE POLICY memberships_select ON memberships FOR SELECT
        USING ({_policy_match()} OR user_id = app_current_user_id())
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
    admin_or_invite = (
        f"(({TENANT_MATCH} AND app_is_tenant_admin(tenant_id)) OR app_invitation_allows_membership(tenant_id))"
    )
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


def _create_definer_functions() -> None:
    # auth_user_by_email đổi kiểu trả về (bỏ password_hash) nên phải drop trước
    op.execute("DROP FUNCTION IF EXISTS auth_user_by_email(citext)")
    op.execute(
        """
        CREATE FUNCTION auth_user_by_email(p_email citext)
        RETURNS TABLE (
            id uuid,
            email citext,
            full_name text,
            status text,
            is_email_verified boolean,
            failed_login_count smallint,
            locked_until timestamptz,
            last_login_at timestamptz
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.email, u.full_name::text, u.status::text, u.is_email_verified,
                   u.failed_login_count, u.locked_until, u.last_login_at
            FROM users u
            WHERE u.email = p_email
        $$
        """
    )
    for statement in HELPER_SQL:
        op.execute(statement)
    # tenant_member_directory phải tự kiểm tra quyền vì definer bỏ qua RLS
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
    for signature in DEFINER_FUNCTIONS:
        op.execute(f"ALTER FUNCTION {signature} OWNER TO app_definer")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def _grant_privileges() -> None:
    op.execute("GRANT USAGE ON SCHEMA public TO app_auth, app_worker")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_auth, app_worker")

    for role in ("app_rw", "app_auth", "app_worker"):
        op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}")
    op.execute("REVOKE ALL ON users, tenants FROM app_rw, app_auth, app_worker")

    tenant_tables = [t for t in TENANT_TABLES if t != "audit_logs"]
    for role in ("app_rw", "app_auth", "app_worker"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(tenant_tables)} TO {role}")
        op.execute(f"GRANT SELECT, INSERT ON audit_logs TO {role}")

    # users: không role nào SELECT được password_hash
    user_cols = ", ".join(USER_SAFE_COLUMNS)
    op.execute(f"GRANT SELECT ({user_cols}) ON users TO app_rw")
    op.execute(f"GRANT SELECT ({user_cols}) ON users TO app_auth")
    insert_cols = ", ".join(USER_INSERT_COLUMNS)
    update_cols = ", ".join(USER_UPDATE_COLUMNS)
    op.execute(f"GRANT INSERT ({insert_cols}) ON users TO app_auth")
    op.execute(f"GRANT UPDATE ({update_cols}) ON users TO app_auth")

    tenant_cols = ", ".join(TENANT_READ_COLUMNS)
    for role in ("app_rw", "app_auth"):
        op.execute(f"GRANT SELECT ({tenant_cols}) ON tenants TO {role}")
    op.execute("GRANT UPDATE (name, settings, updated_at) ON tenants TO app_rw")
    op.execute("GRANT INSERT (id, name, slug, plan, status, settings) ON tenants TO app_auth")

    common_functions = (
        "app_current_user_id()",
        "app_current_tenant_id()",
        "app_authorized_tenant_ids()",
        "app_is_tenant_admin(uuid)",
        "app_tenant_has_no_members(uuid)",
        "app_invitation_allows_membership(uuid)",
        "auth_user_by_email(citext)",
        "auth_tenant_slug_exists(text)",
        "tenant_member_directory()",
        "my_workspaces()",
    )
    for signature in common_functions:
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_rw, app_auth")
    # Policy RLS gọi các hàm này dưới quyền của role đang truy vấn
    for signature in common_functions[:6]:
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_worker, app_migrator")

    for signature in ("auth_credentials_by_email(citext)", "auth_password_hash_by_id(uuid)"):
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO app_auth")

    # /health/ready đọc phiên bản migration bằng role app_rw (sau bước REVOKE phía trên)
    op.execute("GRANT SELECT ON alembic_version TO app_rw")

    op.execute("GRANT EXECUTE ON FUNCTION worker_tenant_ids_with_jobs() TO app_worker")

    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_rw"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_worker"
    )
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO app_rw")


def upgrade() -> None:
    _create_roles()
    _transfer_ownership()
    _create_definer_functions()
    _recreate_policies()
    _grant_privileges()


def downgrade() -> None:
    for table in TENANT_TABLES:
        for policy in (
            "tenant_isolation",
            "memberships_select",
            "memberships_insert",
            "memberships_update",
            "memberships_delete",
        ):
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")

    # Trả ownership về role đang chạy downgrade (thường là owner gốc của database)
    op.execute(
        """
        DO $$
        DECLARE r record;
        BEGIN
            FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
                EXECUTE format('ALTER TABLE public.%I OWNER TO current_user', r.tablename);
            END LOOP;
            FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' LOOP
                EXECUTE format('ALTER SEQUENCE public.%I OWNER TO current_user', r.sequencename);
            END LOOP;
            FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
                     WHERE n.nspname = 'public' AND t.typtype = 'e' LOOP
                EXECUTE format('ALTER TYPE public.%I OWNER TO current_user', r.typname);
            END LOOP;
        END
        $$;
        """
    )

    for signature in DEFINER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM app_rw, app_auth, app_worker")
    for signature in ("auth_credentials_by_email(citext)", "auth_password_hash_by_id(uuid)"):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    for signature in (
        "app_authorized_tenant_ids()",
        "app_is_tenant_admin(uuid)",
        "app_tenant_has_no_members(uuid)",
        "app_invitation_allows_membership(uuid)",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")

    # Khôi phục auth_user_by_email có password_hash như 0003
    op.execute("DROP FUNCTION IF EXISTS auth_user_by_email(citext)")
    op.execute(
        """
        CREATE FUNCTION auth_user_by_email(p_email citext)
        RETURNS TABLE (
            id uuid, email citext, full_name text, status text, is_email_verified boolean,
            password_hash text, failed_login_count smallint, locked_until timestamptz,
            last_login_at timestamptz
        )
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
            SELECT u.id, u.email, u.full_name::text, u.status::text, u.is_email_verified,
                   u.password_hash, u.failed_login_count, u.locked_until, u.last_login_at
            FROM users u
            WHERE u.email = p_email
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
        $$
        """
    )

    # Trả policy của 0002/0003
    for table in TENANT_TABLES:
        match = "(tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)"
        user_match = "(user_id = nullif(current_setting('app.user_id', true), '')::uuid)"
        refresh_match = "(token_hash = nullif(current_setting('app.refresh_token', true), ''))"
        if table == "audit_logs":
            using, with_check = match, f"({match} OR tenant_id IS NULL)"
        elif table == "invitations":
            using = f"({match} OR token_hash = nullif(current_setting('app.invitation_token', true), ''))"
            with_check = match
        elif table == "memberships":
            using, with_check = f"({match} OR {user_match})", match
        elif table == "refresh_tokens":
            using = f"({match} OR {user_match} OR {refresh_match})"
            with_check = f"({match} OR {user_match})"
        else:
            using, with_check = match, match
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} FOR ALL TO app_rw "
            f"USING {using} WITH CHECK {with_check}"
        )

    for role in ("app_auth", "app_worker"):
        op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}")
        op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role}")
        op.execute(f"REVOKE ALL ON SCHEMA public FROM {role}")
    op.execute("REVOKE SELECT ON alembic_version FROM app_rw")
    op.execute("REVOKE CREATE ON SCHEMA public FROM app_migrator")
    op.execute("REVOKE ALL ON users, tenants FROM app_rw, app_auth, app_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_rw")
    op.execute("REVOKE DELETE ON audit_logs FROM app_rw")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM app_worker")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM app_rw")
