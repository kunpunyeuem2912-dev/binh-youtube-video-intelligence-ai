"""Schema workspace, thành viên và lời mời."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field

from app.db.base import MembershipRole
from app.schemas.common import ORMModel


class TenantOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    plan: str
    status: str
    settings: dict[str, Any]
    created_at: datetime


class TenantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    settings: dict[str, Any] | None = None


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str | None
    role: str
    status: str
    created_at: datetime


class MemberRoleUpdate(BaseModel):
    role: MembershipRole


class InvitationCreate(BaseModel):
    email: EmailStr
    role: MembershipRole = MembershipRole.VIEWER


class InvitationOut(ORMModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    expires_at: datetime
    created_at: datetime


class InvitationCreated(InvitationOut):
    token: str = Field(description="Chỉ trả một lần cho người mời; khi có email sẽ gửi qua email.")


class InvitationAccepted(BaseModel):
    tenant_id: uuid.UUID
    role: str
    message: str
