"""Chọn provider theo cấu hình. Không có nhánh nào tự hạ cấp từ live sang mock."""

from __future__ import annotations

from typing import Any

from app.ai_gateway.base import GatewayError, LLMGateway
from app.ai_gateway.gemini import GeminiGateway
from app.ai_gateway.mock import MockGateway
from app.core.config import Settings


def build_gateway(settings: Settings, mock_builder: Any) -> LLMGateway:
    provider = settings.ai_provider
    if provider == "mock":
        return MockGateway(mock_builder)
    if provider == "gemini":
        return GeminiGateway(
            api_key=settings.GEMINI_API_KEY,
            model=settings.GEMINI_MODEL_DEFAULT,
            timeout_seconds=float(settings.AI_TIMEOUT_SECONDS),
            max_retries=settings.AI_MAX_RETRIES,
        )
    raise GatewayError(f"AI_PROVIDER không hỗ trợ: {provider}", code="AI_PROVIDER_UNKNOWN")


__all__ = ["build_gateway"]
