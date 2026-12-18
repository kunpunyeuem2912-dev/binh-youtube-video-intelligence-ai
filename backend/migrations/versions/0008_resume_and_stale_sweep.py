"""Checkpoint resume cho agent_runs + hàm phát hiện việc kẹt cho worker.

T4-R3: khi job `analysis.run` được thử lại, các bước đã `succeeded` phải được dùng lại
thay vì gọi lại LLM. Cột `agent_runs.resumed` ghi nhận bước nào lấy từ checkpoint.

T4-R4: worker chỉ thấy tenant có job đến hạn (`worker_tenant_ids_with_jobs()`), nên một
analysis kẹt `running` mà job đã chết sẽ không bao giờ được dọn. Hàm
`worker_tenant_ids_with_stale_work(cutoff)` trả về tenant có analysis chạy quá lâu hoặc
job `running` bị bỏ quên, để worker đánh dấu thất bại thay vì để trạng thái treo vĩnh viễn.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STALE_FUNCTION = """
CREATE OR REPLACE FUNCTION worker_tenant_ids_with_stale_work(cutoff timestamptz)
RETURNS TABLE (tenant_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT DISTINCT a.tenant_id
    FROM analyses a
    WHERE a.status IN ('planning', 'running', 'synthesizing')
      AND a.updated_at < cutoff
    UNION
    SELECT DISTINCT j.tenant_id
    FROM background_jobs j
    WHERE j.status = 'running' AND j.locked_at < cutoff
$$
"""


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("resumed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index(
        "idx_agent_runs_step_status", "agent_runs", ["analysis_id", "step_no", "status"]
    )

    op.execute(STALE_FUNCTION)
    op.execute("ALTER FUNCTION worker_tenant_ids_with_stale_work(timestamptz) OWNER TO app_definer")
    op.execute("REVOKE ALL ON FUNCTION worker_tenant_ids_with_stale_work(timestamptz) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION worker_tenant_ids_with_stale_work(timestamptz) TO app_worker")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS worker_tenant_ids_with_stale_work(timestamptz)")
    op.drop_index("idx_agent_runs_step_status", table_name="agent_runs")
    op.drop_column("agent_runs", "resumed")
