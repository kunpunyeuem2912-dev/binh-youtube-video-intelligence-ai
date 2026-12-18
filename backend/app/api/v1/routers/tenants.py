"""TEN-01..07: workspace, thành viên và lời mời."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.db.deps import CurrentPrincipal, TenantDb, require_role
from app.models.identity import User
from app.schemas.auth import MessageResponse
from app.schemas.tenant import (
    InvitationCreate,
    InvitationCreated,
    MemberOut,
    MemberRoleUpdate,
    TenantOut,
    TenantUpdate,
)
from app.services import tenancy

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.get("/current", response_model=TenantOut)
async def get_current(principal: CurrentPrincipal, db: TenantDb) -> TenantOut:
    tenant = await tenancy.get_tenant(db, principal.tenant_id)
    return TenantOut.model_validate(tenant)


@router.patch("/current", response_model=TenantOut)
async def update_current(
    payload: TenantUpdate,
    principal: CurrentPrincipal,
    db: TenantDb,
    _admin: Annotated[object, Depends(require_role("admin"))],
) -> TenantOut:
    tenant = await tenancy.get_tenant(db, principal.tenant_id)
    tenant = await tenancy.update_tenant(db, tenant, payload, principal.user_id)
    await db.commit()
    return TenantOut.model_validate(tenant)


@router.get("/current/members", response_model=list[MemberOut])
async def list_members(principal: CurrentPrincipal, db: TenantDb) -> list[MemberOut]:
    rows = await tenancy.list_members(db, principal.tenant_id)
    return [
        MemberOut(
            id=row.membership.id,
            user_id=row.user.id,
            email=row.user.email,
            full_name=row.user.full_name,
            role=row.membership.role,
            status=row.membership.status,
            created_at=row.membership.created_at,
        )
        for row in rows
    ]


@router.patch("/current/members/{membership_id}", response_model=MemberOut)
async def update_member(
    membership_id: uuid.UUID,
    payload: MemberRoleUpdate,
    principal: CurrentPrincipal,
    db: TenantDb,
    _admin: Annotated[object, Depends(require_role("admin"))],
) -> MemberOut:
    membership = await tenancy.update_member_role(
        db, principal.tenant_id, membership_id, payload.role.value, principal.user_id
    )
    await db.commit()
    user = await db.get(User, membership.user_id)
    return MemberOut(
        id=membership.id,
        user_id=membership.user_id,
        email=user.email if user else "",
        full_name=user.full_name if user else None,
        role=membership.role,
        status=membership.status,
        created_at=membership.created_at,
    )


@router.delete("/current/members/{membership_id}", response_model=MessageResponse)
async def remove_member(
    membership_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: TenantDb,
    _admin: Annotated[object, Depends(require_role("admin"))],
) -> MessageResponse:
    await tenancy.remove_member(db, principal.tenant_id, membership_id, principal.user_id)
    await db.commit()
    return MessageResponse(message="Đã xoá thành viên khỏi workspace.")


@router.post(
    "/current/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitation(
    payload: InvitationCreate,
    principal: CurrentPrincipal,
    db: TenantDb,
    _admin: Annotated[object, Depends(require_role("admin"))],
) -> InvitationCreated:
    invitation, raw_token = await tenancy.create_invitation(
        db, principal.tenant_id, payload, principal.user_id
    )
    await db.commit()
    return InvitationCreated(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        status=invitation.status,
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
        token=raw_token,
    )


@router.delete("/current/invitations/{invitation_id}", response_model=MessageResponse)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: TenantDb,
    _admin: Annotated[object, Depends(require_role("admin"))],
) -> MessageResponse:
    await tenancy.revoke_invitation(db, principal.tenant_id, invitation_id, principal.user_id)
    await db.commit()
    return MessageResponse(message="Đã thu hồi lời mời.")
