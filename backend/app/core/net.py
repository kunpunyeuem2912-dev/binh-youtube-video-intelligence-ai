"""Tiện ích mạng: lấy IP client tôn trọng TRUSTED_PROXY."""

from __future__ import annotations

from fastapi import Request

from app.core.config import Settings


def client_ip(request: Request, settings: Settings) -> str:
    if settings.TRUSTED_PROXY > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            index = min(settings.TRUSTED_PROXY, len(parts))
            return parts[-index]
    return request.client.host if request.client else "unknown"
