"""Ký HMAC cho identity context RLS.

Vì sao cần: policy RLS cũ tin `app.user_id` do ứng dụng đặt trong GUC. Một lỗ hổng SQL
injection đủ mạnh có thể `SET app.user_id = <nạn nhân>` và đọc dữ liệu của người đó.
Nay mỗi context phải kèm chữ ký HMAC do **tiến trình ứng dụng** tạo bằng khoá không bao
giờ đi vào database session. Database xác minh chữ ký bằng hàm `SECURITY DEFINER`
`app_identity_verified_user()` / `app_identity_verified_worker_tenant()`; chữ ký sai,
thiếu, hết hạn hoặc sai role → policy nhận `NULL` → 0 dòng.

Khoá nằm ở `RLS_SIGNING_KEY` (env) và trong bảng `app_rls_secret` (chỉ `app_definer`
đọc được). Kẻ tấn công chèn được SQL trong một request có thể đọc GUC nhưng **không**
đọc được khoá, nên không ký được danh tính khác.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid

from app.core.config import DEV_RLS_SIGNING_KEY, Settings


def signing_key(settings: Settings) -> bytes:
    return (settings.RLS_SIGNING_KEY or DEV_RLS_SIGNING_KEY).encode()


def _digest(settings: Settings, message: str) -> str:
    return hmac.new(signing_key(settings), message.encode(), hashlib.sha256).hexdigest()


def _canonical(value: uuid.UUID | str | None) -> str:
    return str(value).lower() if value else ""


def user_context(
    user_id: uuid.UUID | str,
    tenant_id: uuid.UUID | str | None,
    *,
    settings: Settings,
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> dict[str, str]:
    """GUC cho danh tính người dùng: user_id, tenant_id, exp, sig."""
    exp = (now if now is not None else int(time.time())) + (
        ttl_seconds if ttl_seconds is not None else settings.RLS_CONTEXT_TTL_SECONDS
    )
    user = _canonical(user_id)
    tenant = _canonical(tenant_id)
    return {
        "app.user_id": user,
        "app.tenant_id": tenant,
        "app.identity_exp": str(exp),
        "app.identity_sig": _digest(settings, f"user:{user}:{tenant}:{exp}"),
    }


def worker_context(
    tenant_id: uuid.UUID | str,
    *,
    settings: Settings,
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> dict[str, str]:
    """GUC cho worker: chỉ tenant của job đang xử lý (không có danh tính người dùng)."""
    exp = (now if now is not None else int(time.time())) + (
        ttl_seconds if ttl_seconds is not None else settings.RLS_CONTEXT_TTL_SECONDS
    )
    tenant = _canonical(tenant_id)
    return {
        "app.worker_tenant": tenant,
        "app.worker_exp": str(exp),
        "app.worker_sig": _digest(settings, f"worker:{tenant}:{exp}"),
    }
