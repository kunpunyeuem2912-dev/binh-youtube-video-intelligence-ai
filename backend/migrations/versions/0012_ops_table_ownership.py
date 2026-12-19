"""Sửa quyền sở hữu bảng vận hành khi migration 0010 chạy bằng superuser.

`0010` tạo bảng bằng role đang chạy migration. Ở môi trường migrate bằng superuser (`postgres`),
bốn bảng vận hành thuộc `postgres` thay vì `app_migrator`, phá vỡ bất biến "mọi bảng public thuộc
app_migrator/app_definer" và làm `app_migrator` không thể ALTER khi cần.

Migration này đưa quyền sở hữu về `app_migrator` cho các DB đã ở 0010/0011. Bản cài mới đã có
`ALTER TABLE ... OWNER TO app_migrator` ngay trong 0010 nên migration này là no-op với chúng.
"""

from __future__ import annotations

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

OPS_TABLES = ("backup_runs", "restore_drills", "alert_deliveries", "ops_flags")


def upgrade() -> None:
    for table in OPS_TABLES:
        op.execute(f"ALTER TABLE IF EXISTS {table} OWNER TO app_migrator")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON backup_runs, restore_drills, alert_deliveries, ops_flags "
        "TO app_worker"
    )
    op.execute("GRANT SELECT ON backup_runs, restore_drills, alert_deliveries, ops_flags TO app_rw")


def downgrade() -> None:
    """Không hạ quyền sở hữu: trả bảng về superuser sẽ làm mất khả năng migrate an toàn."""
