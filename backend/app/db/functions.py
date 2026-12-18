"""Cổng tra cứu toàn cục qua hàm SECURITY DEFINER (xem migration 0003).

`app_rw` không đọc trực tiếp được `users`/`tenants` của tenant khác; mọi nhu cầu
tra cứu toàn cục đi qua đây và chỉ nhận đúng cột cần dùng.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class UserLookup:
    id: uuid.UUID
    email: str
    full_name: str | None
    status: str
    is_email_verified: bool
    failed_login_count: int
    locked_until: datetime | None
    last_login_at: datetime | None


@dataclass(frozen=True)
class MemberDirectoryEntry:
    id: uuid.UUID
    email: str
    full_name: str | None
    status: str


@dataclass(frozen=True)
class WorkspaceEntry:
    tenant_id: uuid.UUID
    name: str
    slug: str
    role: str


async def user_by_email(db: AsyncSession, email: str) -> UserLookup | None:
    row = (
        (
            await db.execute(
                text(
                    """
                    SELECT id, email, full_name, status, is_email_verified,
                           failed_login_count, locked_until, last_login_at
                    FROM auth_user_by_email(:email)
                    """
                ),
                {"email": email},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return UserLookup(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        status=row["status"],
        is_email_verified=row["is_email_verified"],
        failed_login_count=row["failed_login_count"],
        locked_until=row["locked_until"],
        last_login_at=row["last_login_at"],
    )


async def credentials_by_email(db: AsyncSession, email: str) -> tuple[uuid.UUID, str] | None:
    """Chỉ role `app_auth` được EXECUTE hàm này; trả về đúng một email cụ thể."""
    row = (
        (
            await db.execute(
                text("SELECT id, password_hash FROM auth_credentials_by_email(:email)"),
                {"email": email},
            )
        )
        .mappings()
        .first()
    )
    if row is None or not row["password_hash"]:
        return None
    return row["id"], row["password_hash"]


async def password_hash_by_id(db: AsyncSession, user_id: uuid.UUID) -> str | None:
    """Chỉ role `app_auth` được EXECUTE; dùng cho luồng đặt lại mật khẩu."""
    value = await db.scalar(text("SELECT auth_password_hash_by_id(:user_id)"), {"user_id": str(user_id)})
    return str(value) if value else None


async def tenant_slug_exists(db: AsyncSession, slug: str) -> bool:
    return bool(await db.scalar(text("SELECT auth_tenant_slug_exists(:slug)"), {"slug": slug}))


async def member_directory(db: AsyncSession) -> list[MemberDirectoryEntry]:
    rows = (
        (await db.execute(text("SELECT id, email, full_name, status FROM tenant_member_directory()")))
        .mappings()
        .all()
    )
    return [
        MemberDirectoryEntry(
            id=row["id"],
            email=row["email"],
            full_name=row["full_name"],
            status=row["status"],
        )
        for row in rows
    ]


async def my_workspaces(db: AsyncSession) -> list[WorkspaceEntry]:
    rows = (
        (await db.execute(text("SELECT tenant_id, name, slug, role FROM my_workspaces()"))).mappings().all()
    )
    return [
        WorkspaceEntry(tenant_id=row["tenant_id"], name=row["name"], slug=row["slug"], role=row["role"])
        for row in rows
    ]
