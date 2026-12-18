"""Provider mock: sinh payload tất định, **luôn** được đánh dấu `data_mode=mock`.

Không gọi mạng, không giả vờ là dữ liệu thật. Cùng input → cùng output (băm SHA-256 của
`agent_key + evidence`), nhờ vậy test và demo tái lập được. Mọi con số trong payload là
suy luận từ metadata công khai, không phải số liệu YouTube thật.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.ai_gateway.base import LLMRequest, LLMResponse

MOCK_PROVIDER = "mock"
MOCK_MODEL = "mock-orchestrator-v1"


def _seed(*parts: str) -> int:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


def _pick(options: list[str], seed: int, offset: int = 0) -> str:
    return options[(seed + offset) % len(options)]


class MockGateway:
    provider = MOCK_PROVIDER
    model = MOCK_MODEL

    def __init__(self, builder: Any) -> None:
        """`builder(request, seed) -> dict` do agent cung cấp để payload khớp schema của nó."""
        self._builder = builder

    async def generate_json(self, request: LLMRequest) -> LLMResponse:
        seed = _seed(request.schema_name, request.user)
        payload = self._builder(seed)
        text = json.dumps(payload, ensure_ascii=False)
        return LLMResponse(
            payload=payload,
            model=self.model,
            provider=self.provider,
            tokens_in=len(request.user) // 4,
            tokens_out=len(text) // 4,
            latency_ms=0,
            raw_text=text,
            warnings=["mock: số liệu mô phỏng, không phải dữ liệu YouTube thật"],
        )


__all__ = ["MockGateway", "MOCK_MODEL", "MOCK_PROVIDER", "_pick", "_seed"]
