"""Dependency: xác thực, phân quyền và session có tenant context."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError, LockedError, UnauthorizedError
from app.core.security import decode_access_token
from app.db.session import get_db, get_session_factory, set_rls_context
from app.models.identity import Membership, Tenant, User

ROLE_RANK = {"viewer": 1, "analyst": 2, "admin": 3, "owner": 4}


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    jti: str

    @property
    def rank(self) -> int:
        return ROLE_RANK.get(self.role, 0)


def _extract_bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise UnauthorizedError("Thiếu access token.", code="UNAUTHORIZED")
    return token.strip()


async def get_principal(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Principal:
    token = _extract_bearer(request)
    try:
        claims = decode_access_token(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Phiên đăng nhập đã hết hạn.", code="TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Token không hợp lệ.", code="TOKEN_INVALID") from exc

    try:
        user_id = uuid.UUID(str(claims["sub"]))
        tenant_id = uuid.UUID(str(claims["tid"]))
    except (KeyError, ValueError) as exc:
        raise UnauthorizedError("Token không hợp lệ.", code="TOKEN_INVALID") from exc

    # Context phải được đặt TRƯỚC truy vấn đầu tiên: RLS chỉ áp dụng ở after_begin.
    set_rls_context(db, tenant_id=tenant_id, user_id=user_id)
    user = await db.get(User, user_id)
    if user is None or user.status != "active":
        raise ForbiddenError("Tài khoản đã bị khoá hoặc tạm ngưng.", code="ACCOUNT_DISABLED")
    if user.locked_until is not None and user.locked_until > datetime.now(UTC):
        raise LockedError(
            "Tài khoản đang tạm khoá do đăng nhập sai nhiều lần.",
            details={"locked_until": user.locked_until.isoformat()},
        )

    # Kiểm tra membership trước: tenant của người khác không hiện với người không phải thành viên,
    # nên nếu đọc tenant trước sẽ báo nhầm TENANT_SUSPENDED.
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None or membership.status != "active":
        raise ForbiddenError("Bạn không còn là thành viên của workspace này.", code="MEMBERSHIP_INACTIVE")

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        raise ForbiddenError("Workspace đã bị tạm ngưng.", code="TENANT_SUSPENDED")
    if membership.role != claims.get("role"):
        raise UnauthorizedError(
            "Quyền trong token không còn hiệu lực, hãy đăng nhập lại.", code="TOKEN_STALE"
        )

    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        role=membership.role,
        jti=str(claims.get("jti", "")),
    )


def require_role(*roles: str) -> Callable[[Principal], Awaitable[Principal]]:
    """Chấp nhận role tối thiểu; owner luôn cao nhất."""
    minimum = min(ROLE_RANK[role] for role in roles)

    async def _dependency(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if principal.rank < minimum:
            raise ForbiddenError("Bạn không có quyền thực hiện thao tác này.", code="FORBIDDEN")
        return principal

    return _dependency


async def get_tenant_db(
    principal: Annotated[Principal, Depends(get_principal)],
) -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        set_rls_context(session, tenant_id=principal.tenant_id, user_id=principal.user_id)
        yield session


async def get_platform_admin(
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Principal:
    """Chỉ platform admin (cờ trên user) được xem/điều khiển vận hành nền tảng."""
    user = await db.get(User, principal.user_id)
    if user is None or not user.is_platform_admin:
        raise ForbiddenError(
            "Chỉ quản trị nền tảng được thực hiện thao tác này.", code="PLATFORM_ADMIN_REQUIRED"
        )
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
PlatformAdmin = Annotated[Principal, Depends(get_platform_admin)]
TenantDb = Annotated[AsyncSession, Depends(get_tenant_db)]
