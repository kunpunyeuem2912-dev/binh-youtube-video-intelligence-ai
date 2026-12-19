"""Điểm vào FastAPI."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import APP_VERSION
from app.api.v1.router import api_router
from app.api.v1.routers.health import router as health_router
from app.api.v1.routers.metrics import router as metrics_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import ROLE_WORKER, dispose_engine, get_engine, get_session_factory, verify_runtime_role
from app.services import maintenance, request_metrics

logger = logging.getLogger("app.request")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    settings.validate_for_startup()
    role = await verify_runtime_role(get_engine())
    logger.info("app.startup", extra={"env": str(settings.APP_ENV), "db_role": role})
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Bình YouTube Video Intelligence AI",
        version=APP_VERSION,
        description="API phân tích video YouTube đa tenant (Phase 1: nền tảng).",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Client-Type"],
        expose_headers=["X-Request-ID", "X-Data-Mode"],
    )

    @app.middleware("http")
    async def maintenance_gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Chặn route nghiệp vụ trong cửa sổ bảo trì, vẫn cho health/metrics đi qua."""
        path = request.url.path
        if not maintenance.is_allowed_path(path):
            window = await _maintenance_window(settings)
            if window["enabled"]:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "error": {
                            "code": "MAINTENANCE_MODE",
                            "message": settings.MAINTENANCE_MESSAGE,
                            "details": {"until": window["until"], "reason": window["reason"]},
                        }
                    },
                    headers={"Retry-After": "300"},
                )
        return await call_next(request)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        request_metrics.inc_in_flight()
        try:
            response = await call_next(request)
        finally:
            request_metrics.dec_in_flight()
        elapsed = time.perf_counter() - started
        duration_ms = int(elapsed * 1000)
        if request.url.path != "/metrics":
            # Route template, không phải URL thật: giữ số series cố định theo số endpoint.
            route = getattr(request.scope.get("route"), "path", None) or "unmatched"
            request_metrics.observe(request.method, route, response.status_code, elapsed)
        response.headers["X-Request-ID"] = request_id
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        logger.info(
            "http.request",
            extra={
                "request_id": request_id,
                "route": f"{request.method} {request.url.path}",
                "status": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    root_router = APIRouter(include_in_schema=False)
    root_router.include_router(health_router)
    root_router.include_router(metrics_router)
    app.include_router(root_router)
    return app


async def _maintenance_window(settings: Settings) -> dict[str, object]:
    """Đọc cờ bảo trì qua cache của service (ngắn, có invalidate khi admin đổi cờ)."""
    try:
        async with get_session_factory(ROLE_WORKER)() as session:
            window = await maintenance.cached_state(session, settings)
    except Exception as exc:  # noqa: BLE001 - DB lỗi thì ưu tiên phục vụ, không chặn toàn hệ thống
        logger.warning("maintenance.check_failed", extra={"error": str(exc)[:200]})
        window = {"enabled": settings.MAINTENANCE_MODE, "reason": "env", "until": None}
    return window


app = create_app()
