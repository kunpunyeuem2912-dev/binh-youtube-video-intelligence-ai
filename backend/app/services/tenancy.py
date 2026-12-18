"""Nghiệp vụ workspace: thành viên, lời mời, bất biến owner."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.security import new_opaque_token, sha256_hex
from app.db.functions import MemberDirectoryEntry, member_directory, user_by_email
from app.models.identity import Invitation, Membership, Tenant
from app.schemas.tenant import InvitationCreate, TenantUpdate
from app.services import audit

INVITATION_TTL_DAYS = 7
INVITABLE_ROLES = {"admin", "analyst", "viewer"}


async def get_tenant(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Không tìm thấy workspace.", code="TENANT_NOT_FOUND")
    return tenant


async def update_tenant(
    db: AsyncSession, tenant: Tenant, payload: TenantUpdate, actor_id: uuid.UUID
) -> Tenant:
    if payload.name is not None:
        tenant.name = payload.name
    if payload.settings is not None:
        tenant.settings = payload.settings
    await audit.record(
        db,
        action="tenant.updated",
        tenant_id=tenant.id,
        actor_user_id=actor_id,
        resource_type="tenant",
        resource_id=tenant.id,
    )
    await db.flush()
    return tenant


@dataclass(frozen=True)
class MemberRow:
    membership: Membership
    user: MemberDirectoryEntry


async def list_members(db: AsyncSession, tenant_id: uuid.UUID) -> list[MemberRow]:
    """Thành viên của tenant hiện tại; hồ sơ user lấy qua directory (không đọc bảng users)."""
    directory = {entry.id: entry for entry in await member_directory(db)}
    memberships = (
        await db.scalars(
            select(Membership).where(Membership.tenant_id == tenant_id).order_by(Membership.created_at)
        )
    ).all()
    return [
        MemberRow(membership=membership, user=directory[membership.user_id])
        for membership in memberships
        if membership.user_id in directory
    ]


async def _owner_count(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.tenant_id == tenant_id,
                Membership.role == "owner",
                Membership.status == "active",
            )
        )
        or 0
    )


async def get_membership(db: AsyncSession, tenant_id: uuid.UUID, membership_id: uuid.UUID) -> Membership:
    membership = await db.scalar(
        select(Membership).where(Membership.id == membership_id, Membership.tenant_id == tenant_id)
    )
    if membership is None:
        raise NotFoundError("Không tìm thấy thành viên.", code="MEMBER_NOT_FOUND")
    return membership


async def update_member_role(
    db: AsyncSession, tenant_id: uuid.UUID, membership_id: uuid.UUID, role: str, actor_id: uuid.UUID
) -> Membership:
    membership = await get_membership(db, tenant_id, membership_id)
    if membership.role == "owner" and role != "owner" and await _owner_count(db, tenant_id) <= 1:
        raise ConflictError("Workspace phải có ít nhất một owner.", code="LAST_OWNER")
    membership.role = role
    await audit.record(
        db,
        action="member.role_changed",
        tenant_id=tenant_id,
        actor_user_id=actor_id,
        resource_type="membership",
        resource_id=membership.id,
        meta={"role": role},
    )
    await db.flush()
    return membership


async def remove_member(
    db: AsyncSession, tenant_id: uuid.UUID, membership_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    membership = await get_membership(db, tenant_id, membership_id)
    if membership.role == "owner" and await _owner_count(db, tenant_id) <= 1:
        raise ConflictError("Workspace phải có ít nhất một owner.", code="LAST_OWNER")
    await db.delete(membership)
    await audit.record(
        db,
        action="member.removed",
        tenant_id=tenant_id,
        actor_user_id=actor_id,
        resource_type="membership",
        resource_id=membership_id,
    )
    await db.flush()


async def create_invitation(
    db: AsyncSession, tenant_id: uuid.UUID, payload: InvitationCreate, actor_id: uuid.UUID
) -> tuple[Invitation, str]:
    email = payload.email.lower()
    if payload.role not in INVITABLE_ROLES:
        raise ConflictError("Không thể mời với role owner.", code="ROLE_NOT_INVITABLE")

    existing_user = await user_by_email(db, email)
    if existing_user is not None:
        membership = await db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id, Membership.user_id == existing_user.id
            )
        )
        if membership is not None and membership.status == "active":
            raise ConflictError("Người này đã là thành viên.", code="ALREADY_MEMBER")

    pending = await db.scalar(
        select(Invitation.id).where(
            Invitation.tenant_id == tenant_id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
    )
    if pending is not None:
        raise ConflictError("Đã có lời mời đang chờ cho email này.", code="INVITATION_EXISTS")

    raw_token = new_opaque_token()
    invitation = Invitation(
        tenant_id=tenant_id,
        email=email,
        role=payload.role.value,
        token_hash=sha256_hex(raw_token),
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(days=INVITATION_TTL_DAYS),
        created_by=actor_id,
    )
    db.add(invitation)
    await db.flush()
    await audit.record(
        db,
        action="member.invited",
        tenant_id=tenant_id,
        actor_user_id=actor_id,
        resource_type="invitation",
        resource_id=invitation.id,
        meta={"role": payload.role.value},
    )
    return invitation, raw_token


async def revoke_invitation(
    db: AsyncSession, tenant_id: uuid.UUID, invitation_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    invitation = await db.scalar(
        select(Invitation).where(Invitation.id == invitation_id, Invitation.tenant_id == tenant_id)
    )
    if invitation is None:
        raise NotFoundError("Không tìm thấy lời mời.", code="INVITATION_NOT_FOUND")
    if invitation.status != "pending":
        raise ConflictError("Lời mời không còn ở trạng thái chờ.", code="INVITATION_NOT_PENDING")
    invitation.status = "revoked"
    await audit.record(
        db,
        action="member.invitation_revoked",
        tenant_id=tenant_id,
        actor_user_id=actor_id,
        resource_type="invitation",
        resource_id=invitation.id,
    )
    await db.flush()
