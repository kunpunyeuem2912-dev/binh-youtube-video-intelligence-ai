"""Schema cho đăng ký, đăng nhập, token và lời mời."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel, TenantSummary

COMMON_PASSWORDS = {
    "password1234",
    "123456789012",
    "qwertyuiop12",
    "matkhau12345",
    "admin1234567",
}


def validate_password_strength(value: str) -> str:
    if len(value) < 12:
        raise ValueError("Mật khẩu phải có ít nhất 12 ký tự.")
    if len(value) > 128:
        raise ValueError("Mật khẩu không được vượt quá 128 ký tự.")
    if value.lower() in COMMON_PASSWORDS:
        raise ValueError("Mật khẩu quá phổ biến, hãy chọn mật khẩu khác.")
    if len(set(value)) < 4:
        raise ValueError("Mật khẩu quá đơn giản.")
    return value


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str | None = Field(default=None, max_length=120)
    workspace_name: str | None = Field(default=None, max_length=120)
    locale: str = Field(default="vi", max_length=10)

    _password = field_validator("password")(validate_password_strength)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    tenant_id: uuid.UUID | None = None


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=20, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=512)
    new_password: str

    _password = field_validator("new_password")(validate_password_strength)


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=20, max_length=512)


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    locale: str
    is_email_verified: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    tenant_id: uuid.UUID
    role: str
    user: UserOut
    refresh_token: str | None = Field(
        default=None, description="Chỉ trả trong body khi client không dùng cookie (mobile native)."
    )


class MeResponse(BaseModel):
    user: UserOut
    tenant_id: uuid.UUID
    role: str
    tenants: list[TenantSummary]


class MessageResponse(BaseModel):
    message: str
