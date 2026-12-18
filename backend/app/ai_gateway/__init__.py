"""AI gateway: Gemini trước, có thể thay provider (mock cho test/demo)."""

from app.ai_gateway.base import GatewayError, GatewayNotConfigured, LLMGateway, LLMRequest, LLMResponse
from app.ai_gateway.gemini import GeminiGateway
from app.ai_gateway.mock import MOCK_MODEL, MOCK_PROVIDER, MockGateway
from app.ai_gateway.registry import build_gateway

__all__ = [
    "GatewayError",
    "GatewayNotConfigured",
    "GeminiGateway",
    "LLMGateway",
    "LLMRequest",
    "LLMResponse",
    "MOCK_MODEL",
    "MOCK_PROVIDER",
    "MockGateway",
    "build_gateway",
]
