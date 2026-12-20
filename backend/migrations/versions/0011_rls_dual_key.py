"""Xoay `RLS_SIGNING_KEY` không downtime: chấp nhận đồng thời khoá hiện tại và khoá trước.

Trước migration này, khoá ký chỉ có một bản trong `app_rls_secret`. Đổi khoá phải làm đồng thời
ở DB và env của api/worker, nếu lệch thứ tự thì policy trả 0 dòng (fail-closed nhưng là sự cố).

Sau migration:

- `app_rls_secret` có thêm `previous_secret` và `rotated_at`.
- Hàm `app_identity_signature_matches(message, sig)` chấp nhận chữ ký khớp **một trong hai** khoá.
  Hai hàm xác minh context dùng hàm này thay vì so sánh trực tiếp.
- Quy trình xoay: `prepare` (ghi khoá mới vào `secret`, dồn khoá cũ sang `previous_secret`) →
  deploy env mới cho api/worker → `finalize` (xoá `previous_secret`). Rollback = trả env về khoá cũ
  (vẫn được chấp nhận) rồi `rollback` để đưa khoá cũ về `secret`.

Downgrade: xoá `previous_secret`, khôi phục hai hàm xác minh so sánh một khoá (như 0006).
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

UUID_RE = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

SIGNATURE_HELPER_SQL = """
CREATE OR REPLACE FUNCTION app_identity_signature_matches(p_message text, p_sig text)
RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_sig text := lower(coalesce(p_sig, ''));
    v_key bytea;
BEGIN
    IF p_message IS NULL OR v_sig = '' THEN
        RETURN false;
    END IF;
    FOR v_key IN
        SELECT k FROM (
            SELECT s.secret AS k FROM app_rls_secret s WHERE s.id = 1
            UNION ALL
            SELECT s.previous_secret FROM app_rls_secret s WHERE s.id = 1
        ) keys
        WHERE k IS NOT NULL
    LOOP
        IF encode(public.hmac(convert_to(p_message, 'UTF8'), v_key, 'sha256'), 'hex') = v_sig THEN
            RETURN true;
        END IF;
    END LOOP;
    RETURN false;
END
$$
"""

VERIFY_CONTEXT_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_context()
RETURNS TABLE (user_id uuid, tenant_id uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_user text := nullif(current_setting('app.user_id', true), '');
    v_tenant text := coalesce(nullif(current_setting('app.tenant_id', true), ''), '');
    v_exp text := nullif(current_setting('app.identity_exp', true), '');
    v_sig text := nullif(current_setting('app.identity_sig', true), '');
BEGIN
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
    IF NOT app_identity_signature_matches(
        'user:' || v_user || ':' || v_tenant || ':' || v_exp, v_sig
    ) THEN
        RETURN;
    END IF;
    RETURN QUERY SELECT v_user::uuid, nullif(v_tenant, '')::uuid;
END
$$
"""

VERIFY_WORKER_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_worker_tenant() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_tenant text := nullif(current_setting('app.worker_tenant', true), '');
    v_exp text := nullif(current_setting('app.worker_exp', true), '');
    v_sig text := nullif(current_setting('app.worker_sig', true), '');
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
    IF NOT app_identity_signature_matches('worker:' || v_tenant || ':' || v_exp, v_sig) THEN
        RETURN NULL;
    END IF;
    RETURN v_tenant::uuid;
END
$$
"""

# Bản một khoá (dùng cho downgrade) — giống 0006.
SINGLE_KEY_CONTEXT_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_context()
RETURNS TABLE (user_id uuid, tenant_id uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_user text := nullif(current_setting('app.user_id', true), '');
    v_tenant text := coalesce(nullif(current_setting('app.tenant_id', true), ''), '');
    v_exp text := nullif(current_setting('app.identity_exp', true), '');
    v_sig text := nullif(current_setting('app.identity_sig', true), '');
    v_key bytea;
BEGIN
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
    IF encode(public.hmac(convert_to('user:' || v_user || ':' || v_tenant || ':' || v_exp, 'UTF8'),
                          v_key, 'sha256'), 'hex') <> lower(v_sig) THEN
        RETURN;
    END IF;
    RETURN QUERY SELECT v_user::uuid, nullif(v_tenant, '')::uuid;
END
$$
"""

SINGLE_KEY_WORKER_SQL = f"""
CREATE OR REPLACE FUNCTION app_identity_verified_worker_tenant() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_tenant text := nullif(current_setting('app.worker_tenant', true), '');
    v_exp text := nullif(current_setting('app.worker_exp', true), '');
    v_sig text := nullif(current_setting('app.worker_sig', true), '');
    v_key bytea;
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
    IF encode(public.hmac(convert_to('worker:' || v_tenant || ':' || v_exp, 'UTF8'),
                          v_key, 'sha256'), 'hex') <> lower(v_sig) THEN
        RETURN NULL;
    END IF;
    RETURN v_tenant::uuid;
END
$$
"""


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
            "Migration 0011 cần role có quyền thay đổi object của app_definer "
            "(superuser hoặc thành viên app_definer). Dùng MIGRATION_DATABASE_URL."
        )


def upgrade() -> None:
    _require_privilege()
    op.execute("ALTER TABLE app_rls_secret ADD COLUMN IF NOT EXISTS previous_secret bytea")
    op.execute("ALTER TABLE app_rls_secret ADD COLUMN IF NOT EXISTS rotated_at timestamptz")
    op.execute(SIGNATURE_HELPER_SQL)
    op.execute(VERIFY_CONTEXT_SQL)
    op.execute(VERIFY_WORKER_SQL)
    op.execute("ALTER FUNCTION app_identity_signature_matches(text, text) OWNER TO app_definer")
    op.execute("REVOKE ALL ON FUNCTION app_identity_signature_matches(text, text) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION app_identity_signature_matches(text, text) "
        "TO app_rw, app_auth, app_worker, app_migrator"
    )


def downgrade() -> None:
    op.execute(SINGLE_KEY_CONTEXT_SQL)
    op.execute(SINGLE_KEY_WORKER_SQL)
    op.execute("DROP FUNCTION IF EXISTS app_identity_signature_matches(text, text)")
    op.execute("ALTER TABLE app_rls_secret DROP COLUMN IF EXISTS previous_secret")
    op.execute("ALTER TABLE app_rls_secret DROP COLUMN IF EXISTS rotated_at")
