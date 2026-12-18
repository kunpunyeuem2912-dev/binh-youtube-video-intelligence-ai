"""Schema đầu ra bắt buộc của mọi agent.

Mọi `finding` phải trỏ tới ít nhất một `evidence_ref` tồn tại trong ngữ cảnh phân tích.
Không có bằng chứng thì phải khai vào `data_gaps`, không được bịa.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Impact = Literal["cao", "trung_binh", "thap"]


class Finding(BaseModel):
    claim: str = Field(min_length=10, max_length=800)
    evidence_refs: list[str] = Field(min_length=1, max_length=6)
    confidence: float = Field(ge=0.0, le=1.0)


class Recommendation(BaseModel):
    action: str = Field(min_length=5, max_length=400)
    impact: Impact
    effort: Impact
    rationale: str = Field(min_length=5, max_length=400)


class AgentOutput(BaseModel):
    summary: str = Field(min_length=10, max_length=1200)
    findings: list[Finding] = Field(min_length=1, max_length=8)
    recommendations: list[Recommendation] = Field(min_length=1, max_length=6)
    limitations: list[str] = Field(default_factory=list, max_length=8)
    data_gaps: list[str] = Field(default_factory=list, max_length=8)


OUTPUT_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "evidence_refs": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "number"},
                },
                "required": ["claim", "evidence_refs", "confidence"],
            },
        },
        "recommendations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "impact": {"type": "string", "enum": ["cao", "trung_binh", "thap"]},
                    "effort": {"type": "string", "enum": ["cao", "trung_binh", "thap"]},
                    "rationale": {"type": "string"},
                },
                "required": ["action", "impact", "effort", "rationale"],
            },
        },
        "limitations": {"type": "array", "items": {"type": "string"}},
        "data_gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "findings", "recommendations", "limitations", "data_gaps"],
}
