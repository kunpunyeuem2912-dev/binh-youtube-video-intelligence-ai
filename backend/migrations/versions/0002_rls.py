"""RLS đa tenant: role ứng dụng, policy cách ly và trigger updated_at.

Role `app_rw`/`app_auditor` là đối tượng cấp cluster (dùng chung mọi database), nên
downgrade chỉ thu hồi quyền và policy trong database hiện tại — KHÔNG drop role,
tránh làm hỏng database khác trên cùng cluster (dev/test/prod chung server).


Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import os
from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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

UPDATED_AT_TABLES = (
    "tenants",
    "users",
    "memberships",
    "oauth_connections",
    "channels",
    "videos",
    "analyses",
    "background_jobs",
)

TENANT_MATCH = "(tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)"
USER_MATCH = "(user_id = nullif(current_setting('app.user_id', true), '')::uuid)"
REFRESH_MATCH = "(token_hash = nullif(current_setting('app.refresh_token', true), ''))"


def _app_password() -> str:
    return os.environ.get("APP_DB_PASSWORD", "app_rw_dev_password").replace("'", "''")


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_rw') THEN
                CREATE ROLE app_rw LOGIN PASSWORD '{_app_password()}';
            ELSE
                ALTER ROLE app_rw WITH LOGIN PASSWORD '{_app_password()}';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_auditor') THEN
                CREATE ROLE app_auditor NOLOGIN BYPASSRLS;
            END IF;
        END
        $$;
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO app_rw")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_rw")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_rw")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_rw"
    )
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO app_rw")
    op.execute("REVOKE DELETE ON audit_logs FROM app_rw")

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

    for table in TENANT_TABLES:
        if table == "audit_logs":
            using = TENANT_MATCH
            with_check = f"({TENANT_MATCH} OR tenant_id IS NULL)"
        elif table == "invitations":
            using = (
                f"({TENANT_MATCH} OR token_hash = nullif(current_setting('app.invitation_token', true), ''))"
            )
            with_check = TENANT_MATCH
        elif table == "memberships":
            using = f"({TENANT_MATCH} OR {USER_MATCH})"
            with_check = TENANT_MATCH
        elif table == "refresh_tokens":
            using = f"({TENANT_MATCH} OR {USER_MATCH} OR {REFRESH_MATCH})"
            with_check = f"({TENANT_MATCH} OR {USER_MATCH})"
        else:
            using = TENANT_MATCH
            with_check = TENANT_MATCH
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} FOR ALL TO app_rw "
            f"USING {using} WITH CHECK {with_check}"
        )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in UPDATED_AT_TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
        )


def downgrade() -> None:
    for table in UPDATED_AT_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_updated_at ON {table}")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at()")
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM app_rw")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM app_rw")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM app_rw")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM app_rw")
    op.execute("REVOKE ALL ON SCHEMA public FROM app_rw")
