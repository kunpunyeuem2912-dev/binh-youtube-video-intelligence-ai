"""Thêm `restore_drills.source_backup` — dấu vết bản backup nguồn của mỗi lượt diễn tập.

Trước đây chỉ có `source` (đích, ví dụ `file:///backup`), không biết drill đã kiểm chứng **bản nào**.
Cột này lưu `run_id` của bản backup (khớp `backup_runs.run_id`) để đối chiếu trực tiếp.
"""

from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS restore_drills ADD COLUMN IF NOT EXISTS source_backup varchar(40)")
    # Quyền là mức bảng nên cột mới tự kế thừa; vẫn siết chủ sở hữu như 0012 phòng DB cũ.
    op.execute("ALTER TABLE IF EXISTS restore_drills OWNER TO app_migrator")


def downgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS restore_drills DROP COLUMN IF EXISTS source_backup")
