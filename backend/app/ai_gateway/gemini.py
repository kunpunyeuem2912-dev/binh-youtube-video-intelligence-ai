"""Gemini provider qua REST (không SDK riêng, không phụ thuộc trả phí khác).

Dùng `generateContent` với `responseMimeType=application/json`. Khoá API chỉ đọc từ
settings phía server, không bao giờ gửi xuống frontend (xem `SECURITY_PLAN.md` §21).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from app.ai_gateway.base import GatewayError, LLMRequest, LLMResponse

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class GeminiGateway:
    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 45.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key.strip():
            raise GatewayError("Thiếu GEMINI_API_KEY", code="AI_NOT_CONFIGURED")
        self._api_key = api_key.strip()
        self.model = model
        self._timeout = timeout_seconds
        self._max_retries = max(1, max_retries)
        self._client = client

    async def generate_json(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self.model
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [{"role": "user", "parts": [{"text": request.user}]}],
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_output_tokens,
                "responseMimeType": "application/json",
                "responseSchema": request.json_schema,
            },
        }
        last_error: GatewayError | None = None
        for attempt in range(1, self._max_retries + 1):
            started = time.monotonic()
            try:
                data = await self._post(model, body)
            except GatewayError as exc:
                last_error = exc
                if not exc.retryable or attempt == self._max_retries:
                    raise
                await asyncio.sleep(min(2 ** (attempt - 1), 8))
                continue
            latency_ms = int((time.monotonic() - started) * 1000)
            return self._parse(data, model, latency_ms)
        raise last_error or GatewayError("Gemini không phản hồi", code="AI_UPSTREAM_ERROR")

    async def _post(self, model: str, body: dict[str, Any]) -> dict[str, Any]:
        url = GEMINI_ENDPOINT.format(model=model)
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}
        try:
            if self._client is not None:
                response = await self._client.post(url, json=body, headers=headers, timeout=self._timeout)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise GatewayError("Gemini quá thời gian chờ", code="AI_TIMEOUT", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise GatewayError(
                f"Lỗi mạng tới Gemini: {type(exc).__name__}", code="AI_NETWORK", retryable=True
            ) from exc
        if response.status_code in RETRY_STATUS:
            raise GatewayError(f"Gemini trả {response.status_code}", code="AI_UPSTREAM_ERROR", retryable=True)
        if response.status_code >= 400:
            raise GatewayError(
                f"Gemini từ chối yêu cầu ({response.status_code})", code="AI_UPSTREAM_REJECTED"
            )
        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            raise GatewayError("Gemini trả body không phải JSON", code="AI_BAD_RESPONSE") from exc
        return payload

    @staticmethod
    def _parse(data: dict[str, Any], model: str, latency_ms: int) -> LLMResponse:
        candidates = data.get("candidates") or []
        if not candidates:
            blocked = (data.get("promptFeedback") or {}).get("blockReason", "unknown")
            raise GatewayError(f"Gemini không trả candidate (blockReason={blocked})", code="AI_BLOCKED")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts).strip()
        if not text:
            raise GatewayError("Gemini trả nội dung rỗng", code="AI_EMPTY_RESPONSE", retryable=True)
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise GatewayError(
                "Gemini trả JSON không hợp lệ", code="AI_INVALID_JSON", retryable=True
            ) from exc
        if not isinstance(payload, dict):
            raise GatewayError("Gemini trả JSON không phải object", code="AI_INVALID_JSON")
        usage = data.get("usageMetadata") or {}
        return LLMResponse(
            payload=payload,
            model=model,
            provider="gemini",
            tokens_in=int(usage.get("promptTokenCount") or 0),
            tokens_out=int(usage.get("candidatesTokenCount") or 0),
            latency_ms=latency_ms,
            raw_text=text,
        )
