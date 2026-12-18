"""Hàng `tenants` phải yêu cầu membership (đóng R-3).

`0003` tạo `tenants_self_select USING (id = app_current_tenant_id())`: chỉ cần context đã ký cho
tenant X là đọc được tên/slug của X dù **không** phải thành viên. Đường API vẫn chặn (403
`MEMBERSHIP_INACTIVE`) nhưng đó là lớp ứng dụng, không phải lớp dữ liệu.

Nay SELECT/UPDATE trên `tenants` đòi thêm một trong ba điều kiện, tất cả đều không thể đoán:

1. `id IN (SELECT app_authorized_tenant_ids())` — người dùng là thành viên active.
2. `app_tenant_has_no_members(id)` — tenant vừa tạo trong luồng đăng ký, chưa có membership nào
   (bắt buộc: `INSERT … RETURNING` của PostgreSQL cần policy SELECT thoả trên hàng mới).
3. `app_invitation_allows_membership(id)` — người dùng đang nhận lời mời cho tenant đó.

Cửa sổ (2) chỉ mở cho tenant rỗng và chỉ khi ứng dụng đã ký context `(user, tenant)` — mà ứng
dụng chỉ ký sau khi xác thực người dùng và tenant vừa được tạo trong cùng transaction.

Downgrade: trả lại policy của `0003`.
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

MEMBER = "id IN (SELECT app_authorized_tenant_ids())"
EMPTY_TENANT = "app_tenant_has_no_members(id)"
INVITATION = "app_invitation_allows_membership(id)"
SCOPED = f"id = app_current_tenant_id() AND ({MEMBER} OR {EMPTY_TENANT} OR {INVITATION})"


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_self_select ON tenants")
    op.execute(f"CREATE POLICY tenants_self_select ON tenants FOR SELECT USING ({SCOPED})")

    # Cập nhật tenant (đổi tên, trạng thái) chỉ dành cho thành viên; không có ngoại lệ đăng ký.
    op.execute("DROP POLICY IF EXISTS tenants_self_update ON tenants")
    op.execute(
        "CREATE POLICY tenants_self_update ON tenants FOR UPDATE "
        f"USING (id = app_current_tenant_id() AND {MEMBER}) "
        f"WITH CHECK (id = app_current_tenant_id() AND {MEMBER})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_self_select ON tenants")
    op.execute("CREATE POLICY tenants_self_select ON tenants FOR SELECT USING (id = app_current_tenant_id())")
    op.execute("DROP POLICY IF EXISTS tenants_self_update ON tenants")
    op.execute(
        "CREATE POLICY tenants_self_update ON tenants FOR UPDATE "
        "USING (id = app_current_tenant_id()) WITH CHECK (id = app_current_tenant_id())"
    )
