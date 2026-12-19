"""Hợp đồng của AI gateway: mọi model phải trả JSON đã kiểm schema, có token usage.

Không có lớp nào được tự sinh dữ liệu khi provider lỗi: lỗi phải nổi lên để Master Director
đánh dấu agent thất bại và báo cáo là `partial` (xem `SECURITY_PLAN.md` §21).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class GatewayError(RuntimeError):
    """Lỗi tầng gateway. `retryable=True` thì Master Director được phép thử lại."""

    def __init__(self, message: str, *, code: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class GatewayNotConfigured(GatewayError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="AI_NOT_CONFIGURED", retryable=False)


@dataclass(slots=True)
class LLMRequest:
    system: str
    user: str
    schema_name: str
    json_schema: dict[str, Any]
    temperature: float = 0.2
    max_output_tokens: int = 2048
    model: str | None = None


@dataclass(slots=True)
class LLMResponse:
    payload: dict[str, Any]
    model: str
    provider: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    raw_text: str = ""
    warnings: list[str] = field(default_factory=list)


class LLMGateway(Protocol):
    provider: str
    model: str

    async def generate_json(self, request: LLMRequest) -> LLMResponse: ...
