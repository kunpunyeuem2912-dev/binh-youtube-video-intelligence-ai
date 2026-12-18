"""Gộp router v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routers import analyses, auth, health, meta, tenants

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(meta.router)
api_router.include_router(auth.router)
api_router.include_router(tenants.router)
api_router.include_router(analyses.router)
