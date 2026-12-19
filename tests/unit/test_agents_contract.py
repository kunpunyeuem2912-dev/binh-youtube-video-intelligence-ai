"""Hợp đồng gateway + agent: mock tất định, kiểm bằng chứng, fail-fast khi thiếu cấu hình."""

from __future__ import annotations

import json

import httpx
import pytest
from app.agents import AGENTS, AgentContext, AgentOutputInvalid, get_agent
from app.agents.schemas import AgentOutput
from app.ai_gateway import GatewayError, MockGateway, build_gateway
from app.ai_gateway.gemini import GeminiGateway
from app.core.config import Settings
from app.integrations.youtube_public import derive_facts, mock_video_metadata, parse_video_id

VIDEO = mock_video_metadata("dQw4w9WgXcQ")


def _context(data_mode: str = "mock", missing: list[str] | None = None) -> AgentContext:
    facts = derive_facts(VIDEO)
    return AgentContext(
        analysis_id="analysis-1",
        mode="video_public",
        data_mode=data_mode,
        video=VIDEO,
        evidence={
            "video_metadata": {"video_id": VIDEO["id"], "title": VIDEO["title"]},
            "derived_metrics": {"engagement": facts["engagement"]},
        },
        facts=facts,
        missing_inputs=missing or ["transcript"],
    )


@pytest.mark.parametrize("agent_key", [spec.key for spec in AGENTS])
async def test_mock_agent_output_is_schema_valid_and_cites_evidence(agent_key: str) -> None:
    agent = get_agent(agent_key)
    ctx = _context()
    result = await agent.run(ctx, MockGateway(lambda seed: agent.mock_payload(ctx)))

    output = AgentOutput.model_validate(result.output.model_dump())
    assert output.findings, "phải có ít nhất một finding"
    known = set(ctx.evidence)
    for finding in output.findings:
        assert finding.evidence_refs, "finding phải trỏ tới bằng chứng"
        assert set(finding.evidence_refs) <= known
    assert output.data_gaps, "thiếu transcript thì phải khai data_gaps"
    assert any("mock" in item.lower() for item in output.limitations)


async def test_mock_gateway_is_deterministic() -> None:
    agent = get_agent("seo_specialist")
    ctx = _context()
    gateway = MockGateway(lambda seed: agent.mock_payload(ctx))
    first = await agent.run(ctx, gateway)
    second = await agent.run(ctx, gateway)
    assert first.output.model_dump() == second.output.model_dump()


async def test_agent_rejects_evidence_ref_that_does_not_exist() -> None:
    agent = get_agent("hook_analyst")
    ctx = _context()
    bad_payload = {
        "summary": "Tóm tắt hợp lệ cho bài kiểm tra",
        "findings": [
            {
                "claim": "Kết luận dựa trên dữ liệu không tồn tại",
                "evidence_refs": ["khong_ton_tai"],
                "confidence": 0.5,
            }
        ],
        "recommendations": [
            {"action": "Làm việc cụ thể", "impact": "cao", "effort": "thap", "rationale": "Vì có lợi"}
        ],
        "limitations": [],
        "data_gaps": ["transcript"],
    }
    with pytest.raises(AgentOutputInvalid):
        await agent.run(ctx, MockGateway(lambda seed: bad_payload))


async def test_agent_requires_data_gaps_when_input_missing() -> None:
    agent = get_agent("retention_analyst")
    ctx = _context()
    payload = agent.mock_payload(ctx)
    payload["data_gaps"] = []
    with pytest.raises(AgentOutputInvalid):
        await agent.run(ctx, MockGateway(lambda seed: payload))


def test_gateway_registry_uses_mock_provider() -> None:
    settings = Settings(AI_PROVIDER="mock")
    gateway = build_gateway(settings, lambda seed: {})
    assert gateway.provider == "mock"


def test_gateway_registry_fails_without_gemini_key() -> None:
    settings = Settings(AI_PROVIDER="gemini", GEMINI_API_KEY="")
    with pytest.raises(GatewayError) as exc:
        build_gateway(settings, lambda seed: {})
    assert exc.value.code == "AI_NOT_CONFIGURED"


def test_gateway_registry_rejects_unknown_provider() -> None:
    settings = Settings(AI_PROVIDER="openai")
    with pytest.raises(GatewayError) as exc:
        build_gateway(settings, lambda seed: {})
    assert exc.value.code == "AI_PROVIDER_UNKNOWN"


async def test_gemini_gateway_parses_json_and_usage() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"summary": "ok"}'}]}}],
                "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = GeminiGateway("key-123", "gemini-2.0-flash", client=client)
        from app.ai_gateway.base import LLMRequest

        response = await gateway.generate_json(
            LLMRequest(system="s", user="u", schema_name="x", json_schema={"type": "object"})
        )

    assert response.payload == {"summary": "ok"}
    assert (response.tokens_in, response.tokens_out) == (11, 7)
    assert "gemini-2.0-flash" in str(captured["url"])
    assert captured["key"] == "key-123"
    body = captured["body"]
    assert body["generationConfig"]["responseMimeType"] == "application/json"  # type: ignore[index]


async def test_gemini_gateway_retries_retryable_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = GeminiGateway("key-123", "gemini-2.0-flash", max_retries=2, client=client)
        from app.ai_gateway.base import LLMRequest

        response = await gateway.generate_json(
            LLMRequest(system="s", user="u", schema_name="x", json_schema={})
        )
    assert calls["n"] == 2
    assert response.payload == {"a": 1}


async def test_gemini_gateway_raises_on_invalid_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "không phải json"}]}}]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = GeminiGateway("key-123", "gemini-2.0-flash", max_retries=1, client=client)
        from app.ai_gateway.base import LLMRequest

        with pytest.raises(GatewayError) as exc:
            await gateway.generate_json(LLMRequest(system="s", user="u", schema_name="x", json_schema={}))
    assert exc.value.code == "AI_INVALID_JSON"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?t=42", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ],
)
def test_parse_video_id_accepts_public_url_forms(raw: str, expected: str) -> None:
    assert parse_video_id(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "https://example.com/watch?v=dQw4w9WgXcQ", "javascript:alert(1)"])
def test_parse_video_id_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_video_id(raw)


def test_derive_facts_uses_only_public_metadata() -> None:
    facts = derive_facts(VIDEO)
    views = VIDEO["views"]
    assert facts["engagement"].endswith("%")
    expected = (VIDEO["likes"] + VIDEO["comments"]) / views
    assert facts["engagement"] == f"{expected * 100:.2f}%"
    assert facts["title_len"] == len(VIDEO["title"])
