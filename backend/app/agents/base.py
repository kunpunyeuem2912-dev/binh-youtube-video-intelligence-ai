"""Khung chạy chung cho 10 agent: dựng prompt, gọi gateway, kiểm bằng chứng, trả kết quả."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.agents.schemas import OUTPUT_JSON_SCHEMA, AgentOutput
from app.agents.spec import AgentSpec
from app.ai_gateway.base import GatewayError, LLMGateway, LLMRequest
from app.ai_gateway.mock import _pick, _seed

SYSTEM_PROMPT = """Bạn là {name} trong hệ thống Binh YouTube Video Intelligence AI.
Nhiệm vụ: {mission}

QUY TẮC BẮT BUỘC:
1. Chỉ dùng dữ kiện có trong phần DU_LIEU. Không bịa số liệu YouTube, CTR, retention, doanh thu.
2. Mỗi `finding` phải có `evidence_refs` là các khoá trong DU_LIEU.evidence (ví dụ "video_metadata").
3. Thiếu dữ liệu để kết luận thì ghi vào `data_gaps`, không suy đoán như số liệu thật.
4. `confidence` là độ tin vào kết luận dựa trên bằng chứng, không phải độ hấp dẫn.
5. Trả về đúng JSON theo schema `{schema}`; không thêm chữ ngoài JSON.
6. Viết tiếng Việt, ngắn, cụ thể, có thể hành động.
"""

USER_PROMPT = """DU_LIEU:
{payload}

DANH_MUC_KIEM_TRA:
{checklist}

Hãy trả JSON với các khoá: summary, findings, recommendations, limitations, data_gaps.
"""


class AgentOutputInvalid(RuntimeError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "AGENT_OUTPUT_INVALID"


@dataclass(slots=True)
class AgentContext:
    analysis_id: str
    mode: str
    data_mode: str
    video: dict[str, Any]
    evidence: dict[str, dict[str, Any]]
    facts: dict[str, Any]
    missing_inputs: list[str] = field(default_factory=list)
    upstream: dict[str, dict[str, Any]] = field(default_factory=dict)

    def payload(self) -> dict[str, Any]:
        return {
            "analysis_id": self.analysis_id,
            "mode": self.mode,
            "data_mode": self.data_mode,
            "video": self.video,
            "derived": self.facts,
            "evidence": dict(self.evidence.items()),
            "missing_inputs": self.missing_inputs,
            "upstream_summaries": self.upstream,
        }


@dataclass(slots=True)
class AgentResult:
    agent_key: str
    output: AgentOutput
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    warnings: list[str] = field(default_factory=list)

    @property
    def confidence_avg(self) -> float:
        if not self.output.findings:
            return 0.0
        return round(sum(item.confidence for item in self.output.findings) / len(self.output.findings), 3)


def build_mock_payload(spec: AgentSpec, ctx: AgentContext, seed: int) -> dict[str, Any]:
    """Payload mock tất định, dùng đúng dữ kiện metadata để không bịa chỉ số không có."""
    facts = ctx.facts
    refs = [key for key in ("video_metadata", "derived_metrics") if key in ctx.evidence] or ["video_metadata"]
    findings = []
    for index, template in enumerate(spec.mock_claims):
        claim = _safe_format(template, facts)
        findings.append(
            {
                "claim": claim,
                "evidence_refs": [refs[(seed + index) % len(refs)]],
                "confidence": round(0.35 + ((seed + index * 7) % 25) / 100, 2),
            }
        )
    recommendations = [
        {
            "action": _safe_format(template, facts),
            "impact": _pick(["cao", "trung_binh"], seed, index),
            "effort": _pick(["thap", "trung_binh"], seed, index + 1),
            "rationale": "Suy ra từ metadata công khai trong chế độ mock.",
        }
        for index, template in enumerate(spec.mock_actions)
    ]
    return {
        "summary": f"[MOCK] {spec.name_vi}: {_safe_format(spec.mission, facts)}",
        "findings": findings,
        "recommendations": recommendations,
        "limitations": list(spec.limitations)
        + ["Chế độ mock: số liệu mô phỏng, không phải dữ liệu YouTube thật."],
        "data_gaps": ctx.missing_inputs,
    }


def _safe_format(template: str, facts: dict[str, Any]) -> str:
    class _Default(dict):
        def __missing__(self, key: str) -> str:  # pragma: no cover - nhánh phòng thủ
            return "không rõ"

    try:
        return template.format_map(_Default(**facts))
    except (KeyError, IndexError, ValueError):
        return template


class BaseAgent:
    def __init__(self, spec: AgentSpec) -> None:
        self.spec = spec

    def build_request(self, ctx: AgentContext) -> LLMRequest:
        payload = json.dumps(ctx.payload(), ensure_ascii=False, default=str)
        return LLMRequest(
            system=SYSTEM_PROMPT.format(
                name=self.spec.name_vi, mission=self.spec.mission, schema=self.spec.key
            ),
            user=USER_PROMPT.format(
                payload=payload, checklist="\n".join(f"- {item}" for item in self.spec.checklist)
            ),
            schema_name=self.spec.key,
            json_schema=OUTPUT_JSON_SCHEMA,
        )

    def mock_payload(self, ctx: AgentContext) -> dict[str, Any]:
        return build_mock_payload(
            self.spec, ctx, _seed(self.spec.key, ctx.analysis_id, ctx.video.get("id", ""))
        )

    async def run(self, ctx: AgentContext, gateway: LLMGateway) -> AgentResult:
        request = self.build_request(ctx)
        started = time.monotonic()
        response = await gateway.generate_json(request)
        latency_ms = response.latency_ms or int((time.monotonic() - started) * 1000)
        output = self._validate(response.payload, ctx)
        warnings = list(response.warnings)
        if ctx.data_mode == "mock" and not any("mock" in item.lower() for item in output.limitations):
            output.limitations.append("Chế độ mock: số liệu mô phỏng, không phải dữ liệu YouTube thật.")
        return AgentResult(
            agent_key=self.spec.key,
            output=output,
            provider=response.provider,
            model=response.model,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            latency_ms=latency_ms,
            warnings=warnings,
        )

    def _validate(self, payload: dict[str, Any], ctx: AgentContext) -> AgentOutput:
        try:
            output = AgentOutput.model_validate(payload)
        except ValidationError as exc:
            raise AgentOutputInvalid(
                f"{self.spec.key}: payload sai schema ({exc.error_count()} lỗi)"
            ) from exc
        known = set(ctx.evidence)
        for finding in output.findings:
            unknown = [ref for ref in finding.evidence_refs if ref not in known]
            if unknown:
                raise AgentOutputInvalid(
                    f"{self.spec.key}: finding trỏ tới bằng chứng không tồn tại {unknown}"
                )
        if ctx.missing_inputs and not output.data_gaps:
            raise AgentOutputInvalid(f"{self.spec.key}: thiếu dữ liệu nhưng không khai data_gaps")
        return output


def get_agent(key: str) -> BaseAgent:
    from app.agents.spec import AGENTS_BY_KEY

    spec = AGENTS_BY_KEY.get(key)
    if spec is None:
        raise GatewayError(f"Agent không tồn tại: {key}", code="AGENT_UNKNOWN")
    return BaseAgent(spec)
