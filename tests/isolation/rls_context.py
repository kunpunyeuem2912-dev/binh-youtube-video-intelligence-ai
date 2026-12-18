"""Helper test: đặt RLS context **đã ký** hoặc cố tình giả mạo.

Dùng `set_user_context` để mô phỏng ứng dụng hợp lệ, `forge_*` để mô phỏng SQL injection
(đặt GUC không có chữ ký, chữ ký sai, chữ ký của người khác, hoặc đã hết hạn).
"""

from __future__ import annotations

import uuid

from app.core.config import get_settings
from app.core.identity import user_context, worker_context
from sqlalchemy import text


async def _set(conn, values: dict[str, str]) -> None:
    for key, value in values.items():
        await conn.execute(text("SELECT set_config(:k, :v, true)"), {"k": key, "v": value})


async def set_user_context(
    conn,
    *,
    user_id: uuid.UUID | str,
    tenant_id: uuid.UUID | str | None = None,
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> dict[str, str]:
    context = user_context(user_id, tenant_id, settings=get_settings(), ttl_seconds=ttl_seconds, now=now)
    await _set(conn, context)
    return context


async def set_worker_context(
    conn,
    *,
    tenant_id: uuid.UUID | str,
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> dict[str, str]:
    context = worker_context(tenant_id, settings=get_settings(), ttl_seconds=ttl_seconds, now=now)
    await _set(conn, context)
    return context


async def forge_user_context(
    conn,
    *,
    user_id: uuid.UUID | str,
    tenant_id: uuid.UUID | str | None = None,
    signature: str | None = None,
    exp: str | None = None,
) -> None:
    """Đặt GUC danh tính như SQL injection có thể làm — không có chữ ký hợp lệ."""
    values = {
        "app.user_id": str(user_id).lower(),
        "app.tenant_id": str(tenant_id).lower() if tenant_id else "",
    }
    if exp is not None:
        values["app.identity_exp"] = exp
    if signature is not None:
        values["app.identity_sig"] = signature
    await _set(conn, values)


async def forge_worker_context(
    conn,
    *,
    tenant_id: uuid.UUID | str,
    signature: str | None = None,
    exp: str | None = None,
) -> None:
    values = {"app.worker_tenant": str(tenant_id).lower()}
    if exp is not None:
        values["app.worker_exp"] = exp
    if signature is not None:
        values["app.worker_sig"] = signature
    await _set(conn, values)
