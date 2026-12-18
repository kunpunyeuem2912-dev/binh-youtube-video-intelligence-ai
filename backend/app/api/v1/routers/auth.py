"""AUTH-01..07, AUTH-10."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.core.net import client_ip
from app.core.rate_limit import AUTH_RATE_LIMIT_PER_MINUTE, rate_limiter
from app.db.deps import CurrentPrincipal, Principal, get_principal
from app.db.session import apply_rls, get_db
from app.models.identity import Membership, Tenant, User
from app.schemas.auth import (
    AcceptInvitationRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserOut,
)
from app.schemas.common import TenantSummary
from app.schemas.tenant import InvitationAccepted
from app.services import auth as auth_service
from app.services.email import get_email_sender

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "refresh_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"
COOKIE_PATH = "/api/v1/auth"


def _rate_limit(request: Request, settings: Settings, scope: str) -> str:
    ip = client_ip(request, settings)
    rate_limiter.check(f"{scope}:{ip}", limit=AUTH_RATE_LIMIT_PER_MINUTE)
    return ip


def _set_session_cookies(response: Response, token: str, settings: Settings) -> None:
    max_age = settings.REFRESH_TOKEN_TTL_DAYS * 86400
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path=COOKIE_PATH,
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=max_age,
        httponly=False,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH, secure=settings.is_production)
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.is_production)


def _token_response(
    request: Request, response: Response, settings: Settings, user: User, session
) -> TokenResponse:
    _set_session_cookies(response, session.refresh_token, settings)
    native = request.headers.get("x-client-type", "").lower() == "native"
    return TokenResponse(
        access_token=session.access_token,
        expires_in=session.expires_in,
        tenant_id=session.tenant_id,
        role=session.role,
        user=UserOut.model_validate(user),
        refresh_token=session.refresh_token if native else None,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    ip = _rate_limit(request, settings, "register")
    user, _tenant, session = await auth_service.register(
        db, settings, payload, ip=ip, user_agent=request.headers.get("user-agent")
    )
    await db.commit()
    return _token_response(request, response, settings, user, session)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    ip = _rate_limit(request, settings, "login")
    user, session = await auth_service.login(
        db, settings, payload, ip=ip, user_agent=request.headers.get("user-agent")
    )
    await db.commit()
    return _token_response(request, response, settings, user, session)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: RefreshRequest | None = None,
) -> TokenResponse:
    ip = _rate_limit(request, settings, "refresh")
    cookie_token = request.cookies.get(REFRESH_COOKIE)
    body_token = payload.refresh_token if payload else None
    raw = body_token or cookie_token
    if not raw:
        raise UnauthorizedError("Không có phiên đăng nhập.", code="REFRESH_TOKEN_MISSING")
    if body_token is None and cookie_token is not None:
        csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
        csrf_header = request.headers.get(CSRF_HEADER, "")
        if not csrf_cookie or not secrets.compare_digest(csrf_cookie, csrf_header):
            raise UnauthorizedError("Thiếu hoặc sai CSRF token.", code="CSRF_FAILED")

    user, session = await auth_service.refresh(
        db, settings, raw, ip=ip, user_agent=request.headers.get("user-agent")
    )
    await db.commit()
    return _token_response(request, response, settings, user, session)


@router.post("/logout", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def logout(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: RefreshRequest | None = None,
) -> MessageResponse:
    cookie_token = request.cookies.get(REFRESH_COOKIE)
    body_token = payload.refresh_token if payload else None
    raw = body_token or cookie_token
    if body_token is None and cookie_token is not None:
        csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
        csrf_header = request.headers.get(CSRF_HEADER, "")
        if not csrf_cookie or not secrets.compare_digest(csrf_cookie, csrf_header):
            raise UnauthorizedError("Thiếu hoặc sai CSRF token.", code="CSRF_FAILED")
    await auth_service.logout(db, raw)
    await db.commit()
    _clear_session_cookies(response, settings)
    return MessageResponse(message="Đã đăng xuất.")


@router.get("/me", response_model=MeResponse)
async def me(
    principal: CurrentPrincipal,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MeResponse:
    user = await db.get(User, principal.user_id)
    if user is None:
        raise UnauthorizedError("Không tìm thấy người dùng.", code="USER_NOT_FOUND")
    await apply_rls(db, user_id=user.id)
    rows = (
        await db.execute(
            select(Membership, Tenant)
            .join(Tenant, Tenant.id == Membership.tenant_id)
            .where(Membership.user_id == user.id, Membership.status == "active")
        )
    ).all()
    tenants = [
        TenantSummary(id=tenant.id, name=tenant.name, slug=tenant.slug, role=membership.role)
        for membership, tenant in rows
    ]
    return MeResponse(
        user=UserOut.model_validate(user),
        tenant_id=principal.tenant_id,
        role=principal.role,
        tenants=tenants,
    )


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MessageResponse:
    ip = _rate_limit(request, settings, "forgot")
    await auth_service.request_password_reset(db, settings, payload.email, get_email_sender(settings), ip=ip)
    await db.commit()
    return MessageResponse(message="Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi.")


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MessageResponse:
    ip = _rate_limit(request, settings, "reset")
    await auth_service.reset_password(db, settings, payload.token, payload.new_password, ip=ip)
    await db.commit()
    return MessageResponse(message="Đã đặt lại mật khẩu. Vui lòng đăng nhập lại.")


@router.post("/invitations/accept", response_model=InvitationAccepted)
async def accept_invitation(
    payload: AcceptInvitationRequest,
    request: Request,
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> InvitationAccepted:
    user = await db.get(User, principal.user_id)
    if user is None:
        raise UnauthorizedError("Không tìm thấy người dùng.", code="USER_NOT_FOUND")
    tenant_id, role = await auth_service.accept_invitation(
        db, token=payload.token, user=user, ip=client_ip(request, settings)
    )
    await db.commit()
    return InvitationAccepted(tenant_id=tenant_id, role=role, message="Đã tham gia workspace.")
