"""Ghi audit log (không chứa dữ liệu nhạy cảm thô)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import sha256_hex
from app.models.identity import AuditLog


def _hash(value: str | None) -> str | None:
    if not value:
        return None
    return sha256_hex(f"{get_settings().SECRET_KEY}:{value}")


async def record(
    db: AsyncSession,
    *,
    action: str,
    tenant_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    # Sinh id/created_at phía client để INSERT không dùng RETURNING: bản ghi audit
    # toàn cục (tenant_id NULL) không thoả policy SELECT của RLS.
    db.add(
        AuditLog(
            id=uuid.uuid4(),
            created_at=datetime.now(UTC),
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_hash=_hash(ip),
            user_agent_hash=_hash(user_agent),
            meta=meta,
        )
    )
    await db.flush()
