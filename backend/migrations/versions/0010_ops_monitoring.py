"""Bảng vận hành: backup_runs, restore_drills, alert_deliveries, ops_flags.

Bốn bảng cấp nền tảng (không có `tenant_id`), phục vụ monitoring và cảnh báo:

- `backup_runs`: mỗi lượt backup (kể cả lỗi) để tính tuổi bản backup và đếm thất bại.
- `restore_drills`: mỗi lượt diễn tập restore, gồm thời lượng và kết quả xác minh SHA-256.
- `alert_deliveries`: mỗi lần gửi cảnh báo (kênh, kết quả) — dùng cho cooldown và để chứng minh
  cảnh báo không im lặng.
- `ops_flags`: cờ vận hành dùng chung (maintenance mode, trạng thái xoay khoá RLS).

Quyền: `app_worker` ghi/đọc (backup, restore drill), `app_rw` chỉ đọc (metrics/ops status),
`app_auth` không có quyền (không cần cho luồng đăng nhập). Không role ứng dụng nào được DROP bảng.

Downgrade: xoá bốn bảng, không ảnh hưởng dữ liệu tenant.
"""

from __future__ import annotations

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


# asyncpg không cho nhiều câu lệnh trong một prepared statement → tách từng câu.
UPGRADE_STATEMENTS = (
    """
CREATE TABLE IF NOT EXISTS backup_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id varchar(40) NOT NULL UNIQUE,
    status varchar(20) NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    destination_kind varchar(10),
    object_count integer,
    total_bytes bigint,
    duration_seconds double precision,
    error text,
    created_at timestamptz NOT NULL DEFAULT now()
);
    """,
    """CREATE INDEX IF NOT EXISTS idx_backup_runs_status_started ON backup_runs (status, started_at);
    """,
    """CREATE TABLE IF NOT EXISTS restore_drills (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id varchar(40) NOT NULL,
    source varchar(300) NOT NULL,
    status varchar(20) NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    duration_seconds double precision,
    objects_restored integer,
    bytes_restored bigint,
    objects_verified integer,
    verified boolean,
    error text,
    created_at timestamptz NOT NULL DEFAULT now()
);
    """,
    """CREATE INDEX IF NOT EXISTS idx_restore_drills_status_started ON restore_drills (status, started_at);
    """,
    """CREATE TABLE IF NOT EXISTS alert_deliveries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_key varchar(120) NOT NULL,
    channel varchar(20) NOT NULL,
    severity varchar(10) NOT NULL,
    ok boolean NOT NULL,
    detail text,
    created_at timestamptz NOT NULL DEFAULT now()
);
    """,
    """CREATE INDEX IF NOT EXISTS idx_alert_deliveries_key_created
       ON alert_deliveries (alert_key, created_at);
    """,
    """CREATE TABLE IF NOT EXISTS ops_flags (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name varchar(60) NOT NULL UNIQUE,
    value jsonb NOT NULL DEFAULT '{}'::jsonb,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
    """,
    """ALTER TABLE backup_runs OWNER TO app_migrator;
    """,
    """ALTER TABLE restore_drills OWNER TO app_migrator;
    """,
    """ALTER TABLE alert_deliveries OWNER TO app_migrator;
    """,
    """ALTER TABLE ops_flags OWNER TO app_migrator;
    """,
    """REVOKE ALL ON backup_runs, restore_drills, alert_deliveries, ops_flags FROM PUBLIC;
    """,
    """GRANT SELECT, INSERT, UPDATE ON backup_runs, restore_drills, alert_deliveries, ops_flags
       TO app_worker;
    """,
    """GRANT SELECT ON backup_runs, restore_drills, alert_deliveries, ops_flags TO app_rw;
    """,
    """GRANT SELECT ON backup_runs, restore_drills, alert_deliveries, ops_flags TO app_migrator;
    """,
)

DOWNGRADE_STATEMENTS = (
    "DROP TABLE IF EXISTS alert_deliveries",
    "DROP TABLE IF EXISTS restore_drills",
    "DROP TABLE IF EXISTS backup_runs",
    "DROP TABLE IF EXISTS ops_flags",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
