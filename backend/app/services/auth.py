"""Nghiệp vụ xác thực: đăng ký, đăng nhập, refresh rotation, reset mật khẩu."""

from __future__ import annotations

import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    LockedError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    decode_password_reset_token,
    hash_password,
    new_opaque_token,
    reset_token_matches,
    sha256_hex,
    verify_password,
)
from app.db.base import MembershipRole
from app.db.functions import (
    credentials_by_email,
    password_hash_by_id,
    tenant_slug_exists,
    user_by_email,
)
from app.db.session import apply_rls
from app.models.identity import Invitation, Membership, RefreshToken, Tenant, User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services import audit
from app.services.email import EmailSender

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
INVITATION_TTL_DAYS = 7


@dataclass
class IssuedSession:
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_at: datetime
    tenant_id: uuid.UUID
    role: str


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized).strip("-").lower()
    return slug[:60] or "workspace"


async def _unique_slug(db: AsyncSession, name: str) -> str:
    base = slugify(name)
    for _ in range(5):
        candidate = f"{base}-{secrets.token_hex(3)}"
        if not await tenant_slug_exists(db, candidate):
            return candidate
    return f"{base}-{uuid.uuid4().hex[:8]}"


def _hash_ip(value: str | None) -> str | None:
    return sha256_hex(value) if value else None


async def _issue_session(
    db: AsyncSession,
    settings: Settings,
    *,
    user: User,
    tenant_id: uuid.UUID,
    role: str,
    ip: str | None,
    user_agent: str | None,
    family_id: uuid.UUID | None = None,
) -> IssuedSession:
    access_token, expires_in = create_access_token(
        user_id=user.id, tenant_id=tenant_id, role=role, settings=settings
    )
    raw_refresh = new_opaque_token()
    expires_at = datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_TTL_DAYS)
    db.add(
        RefreshToken(
            tenant_id=tenant_id,
            user_id=user.id,
            token_hash=sha256_hex(raw_refresh),
            family_id=family_id or uuid.uuid4(),
            expires_at=expires_at,
            ip_hash=_hash_ip(ip),
            user_agent_hash=_hash_ip(user_agent),
        )
    )
    await db.flush()
    return IssuedSession(
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=raw_refresh,
        refresh_expires_at=expires_at,
        tenant_id=tenant_id,
        role=role,
    )


async def register(
    db: AsyncSession,
    settings: Settings,
    payload: RegisterRequest,
    *,
    ip: str | None,
    user_agent: str | None,
) -> tuple[User, Tenant, IssuedSession]:
    email = payload.email.lower()
    if await user_by_email(db, email) is not None:
        raise ConflictError("Email đã được sử dụng.", code="EMAIL_TAKEN")

    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        locale=payload.locale,
    )
    workspace_name = payload.workspace_name or f"Workspace của {payload.full_name or email.split('@')[0]}"
    tenant = Tenant(id=uuid.uuid4(), name=workspace_name, slug=await _unique_slug(db, workspace_name))

    # RLS WITH CHECK của users/tenants yêu cầu context trùng id bản ghi mới
    await apply_rls(db, tenant_id=tenant.id, user_id=user.id)
    db.add(user)
    await db.flush()
    db.add(tenant)
    await db.flush()

    db.add(
        Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=MembershipRole.OWNER.value,
            status="active",
        )
    )
    await db.flush()
    await audit.record(
        db,
        action="auth.register",
        tenant_id=tenant.id,
        actor_user_id=user.id,
        resource_type="tenant",
        resource_id=tenant.id,
        ip=ip,
        user_agent=user_agent,
    )
    session = await _issue_session(
        db,
        settings,
        user=user,
        tenant_id=tenant.id,
        role=MembershipRole.OWNER.value,
        ip=ip,
        user_agent=user_agent,
    )
    return user, tenant, session


async def login(
    db: AsyncSession,
    settings: Settings,
    payload: LoginRequest,
    *,
    ip: str | None,
    user_agent: str | None,
) -> tuple[User, IssuedSession]:
    email = payload.email.lower()
    lookup = await user_by_email(db, email)
    now = datetime.now(UTC)

    if lookup is None:
        await audit.record(
            db, action="auth.login.failed", ip=ip, user_agent=user_agent, meta={"reason": "unknown_email"}
        )
        await db.commit()
        raise UnauthorizedError("Email hoặc mật khẩu không đúng.", code="INVALID_CREDENTIALS")

    await apply_rls(db, user_id=lookup.id)
    user = await db.get(User, lookup.id)
    if user is None:
        raise UnauthorizedError("Email hoặc mật khẩu không đúng.", code="INVALID_CREDENTIALS")
    if user.status != "active":
        raise ForbiddenError("Tài khoản đã bị khoá.", code="ACCOUNT_DISABLED")
    if user.locked_until is not None and user.locked_until > now:
        raise LockedError(details={"locked_until": user.locked_until.isoformat()})

    credentials = await credentials_by_email(db, email)
    if credentials is None or not verify_password(credentials[1], payload.password):
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            user.failed_login_count = 0
        await audit.record(
            db,
            action="auth.login.failed",
            actor_user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            meta={"reason": "bad_password"},
        )
        # Phải commit để bộ đếm sai mật khẩu/lockout không bị rollback
        await db.commit()
        raise UnauthorizedError("Email hoặc mật khẩu không đúng.", code="INVALID_CREDENTIALS")

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now

    await apply_rls(db, user_id=user.id)
    memberships = (
        await db.scalars(
            select(Membership).where(Membership.user_id == user.id, Membership.status == "active")
        )
    ).all()
    if not memberships:
        raise ForbiddenError("Tài khoản chưa thuộc workspace nào.", code="NO_WORKSPACE")

    if payload.tenant_id is not None:
        membership = next((m for m in memberships if m.tenant_id == payload.tenant_id), None)
        if membership is None:
            raise ForbiddenError("Bạn không thuộc workspace này.", code="NOT_A_MEMBER")
    elif len(memberships) == 1:
        membership = memberships[0]
    else:
        raise ConflictError(
            "Vui lòng chọn workspace.",
            code="TENANT_SELECTION_REQUIRED",
            details={"tenants": [{"id": str(m.tenant_id), "role": m.role} for m in memberships]},
        )

    await apply_rls(db, tenant_id=membership.tenant_id, user_id=user.id)
    session = await _issue_session(
        db,
        settings,
        user=user,
        tenant_id=membership.tenant_id,
        role=membership.role,
        ip=ip,
        user_agent=user_agent,
    )
    await audit.record(
        db,
        action="auth.login.success",
        tenant_id=membership.tenant_id,
        actor_user_id=user.id,
        ip=ip,
        user_agent=user_agent,
    )
    return user, session


async def refresh(
    db: AsyncSession,
    settings: Settings,
    raw_token: str,
    *,
    ip: str | None,
    user_agent: str | None,
) -> tuple[User, IssuedSession]:
    token_hash = sha256_hex(raw_token)
    await apply_rls(db, refresh_token=token_hash)
    row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if row is None:
        raise UnauthorizedError("Phiên đăng nhập không hợp lệ.", code="REFRESH_TOKEN_INVALID")

    now = datetime.now(UTC)
    if row.revoked_at is not None or row.used_at is not None:
        await apply_rls(db, tenant_id=row.tenant_id, user_id=row.user_id)
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason="reuse_detected")
        )
        await audit.record(
            db,
            action="auth.refresh.reuse_detected",
            tenant_id=row.tenant_id,
            actor_user_id=row.user_id,
            ip=ip,
            user_agent=user_agent,
        )
        await db.commit()
        raise UnauthorizedError(
            "Refresh token đã được dùng lại, toàn bộ phiên đã bị thu hồi.",
            code="REFRESH_TOKEN_REUSE",
        )
    if row.expires_at <= now:
        raise UnauthorizedError("Phiên đăng nhập đã hết hạn.", code="REFRESH_TOKEN_EXPIRED")

    await apply_rls(db, tenant_id=row.tenant_id, user_id=row.user_id)
    user = await db.get(User, row.user_id)
    if user is None or user.status != "active":
        raise ForbiddenError("Tài khoản không còn hoạt động.", code="ACCOUNT_DISABLED")
    membership = await db.scalar(
        select(Membership).where(
            Membership.tenant_id == row.tenant_id,
            Membership.user_id == row.user_id,
            Membership.status == "active",
        )
    )
    if membership is None:
        raise ForbiddenError("Bạn không còn là thành viên của workspace này.", code="MEMBERSHIP_INACTIVE")

    row.used_at = now
    session = await _issue_session(
        db,
        settings,
        user=user,
        tenant_id=row.tenant_id,
        role=membership.role,
        ip=ip,
        user_agent=user_agent,
        family_id=row.family_id,
    )
    return user, session


async def logout(db: AsyncSession, raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = sha256_hex(raw_token)
    await apply_rls(db, refresh_token=token_hash)
    row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if row is None:
        return
    await apply_rls(db, tenant_id=row.tenant_id, user_id=row.user_id)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC), revoked_reason="logout")
    )
    await audit.record(db, action="auth.logout", tenant_id=row.tenant_id, actor_user_id=row.user_id)


async def request_password_reset(
    db: AsyncSession,
    settings: Settings,
    email: str,
    sender: EmailSender,
    *,
    ip: str | None,
) -> None:
    """Luôn trả về thành công để tránh dò email tồn tại."""
    lookup = await user_by_email(db, email.lower())
    if lookup is None or lookup.status != "active":
        return
    credentials = await credentials_by_email(db, email.lower())
    if credentials is None:
        return
    token = create_password_reset_token(user_id=lookup.id, password_hash=credentials[1], settings=settings)
    link = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/reset-password?token={token}"
    await sender.send(
        to=lookup.email,
        subject="[Bình YouTube Intelligence] Đặt lại mật khẩu",
        body=f"Mở liên kết sau để đặt lại mật khẩu (hết hạn sau 30 phút):\n{link}",
    )
    await audit.record(db, action="auth.password.reset_requested", actor_user_id=lookup.id, ip=ip)


async def reset_password(
    db: AsyncSession, settings: Settings, token: str, new_password: str, *, ip: str | None
) -> None:
    try:
        claims = decode_password_reset_token(token, settings)
    except Exception as exc:
        raise UnauthorizedError(
            "Liên kết đặt lại mật khẩu không hợp lệ.", code="RESET_TOKEN_INVALID"
        ) from exc

    try:
        user_id = uuid.UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise UnauthorizedError("Liên kết không hợp lệ.", code="RESET_TOKEN_INVALID") from exc

    await apply_rls(db, user_id=user_id)
    user = await db.get(User, user_id)
    current_hash = await password_hash_by_id(db, user_id)
    if user is None or not current_hash or not reset_token_matches(claims, current_hash):
        raise UnauthorizedError(
            "Liên kết đã được sử dụng hoặc không còn hiệu lực.", code="RESET_TOKEN_INVALID"
        )

    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC), revoked_reason="password_reset")
    )
    await audit.record(db, action="auth.password.reset", actor_user_id=user.id, ip=ip)


async def accept_invitation(
    db: AsyncSession, *, token: str, user: User, ip: str | None
) -> tuple[uuid.UUID, str]:
    token_hash = sha256_hex(token)
    await apply_rls(db, invitation_token=token_hash)
    invitation = await db.scalar(select(Invitation).where(Invitation.token_hash == token_hash))
    if invitation is None:
        raise NotFoundError("Lời mời không tồn tại.", code="INVITATION_NOT_FOUND")
    now = datetime.now(UTC)
    if invitation.status != "pending":
        raise ConflictError("Lời mời đã được sử dụng hoặc bị thu hồi.", code="INVITATION_NOT_PENDING")
    if invitation.expires_at <= now:
        invitation.status = "expired"
        raise ConflictError("Lời mời đã hết hạn.", code="INVITATION_EXPIRED")
    if invitation.email.lower() != user.email.lower():
        raise ConflictError("Email đăng nhập không khớp với lời mời.", code="INVITATION_EMAIL_MISMATCH")

    await apply_rls(db, tenant_id=invitation.tenant_id, user_id=user.id)
    existing = await db.scalar(
        select(Membership).where(Membership.tenant_id == invitation.tenant_id, Membership.user_id == user.id)
    )
    if existing is not None and existing.status == "active":
        raise ConflictError("Bạn đã là thành viên của workspace này.", code="ALREADY_MEMBER")
    if existing is not None:
        existing.status = "active"
        existing.role = invitation.role
    else:
        db.add(
            Membership(
                tenant_id=invitation.tenant_id,
                user_id=user.id,
                role=invitation.role,
                status="active",
                invited_by=invitation.created_by,
            )
        )
    # Thứ tự quan trọng: policy membership cần lời mời còn 'pending' tại thời điểm INSERT
    await db.flush()
    invitation.status = "accepted"
    invitation.accepted_at = now
    await db.flush()
    await audit.record(
        db,
        action="member.invited_joined",
        tenant_id=invitation.tenant_id,
        actor_user_id=user.id,
        resource_type="membership",
        ip=ip,
    )
    return invitation.tenant_id, invitation.role
