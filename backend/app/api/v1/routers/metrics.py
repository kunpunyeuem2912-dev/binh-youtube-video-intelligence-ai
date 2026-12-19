"""`/metrics` theo Prometheus text exposition format.

Bảo vệ: nếu `METRICS_TOKEN` được đặt, yêu cầu `Authorization: Bearer <token>` (so sánh
constant-time). Không đặt token thì endpoint mở — chỉ nên dùng khi Prometheus scrape qua mạng nội bộ.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.db.session import get_db
from app.services import metrics

router = APIRouter(tags=["system"])

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics(
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    if not settings.METRICS_ENABLED:
        response.status_code = status.HTTP_404_NOT_FOUND
        return Response(status_code=status.HTTP_404_NOT_FOUND)

    expected = settings.METRICS_TOKEN.strip()
    if expected:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip(), expected):
            raise UnauthorizedError("Metrics cần token hợp lệ.", code="METRICS_UNAUTHORIZED")

    samples = await metrics.collect(db, settings)
    return Response(content=metrics.render(samples), media_type=CONTENT_TYPE)
