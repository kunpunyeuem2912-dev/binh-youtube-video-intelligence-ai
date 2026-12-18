# agents/

Master Director và 10 AI Agent chuyên môn. Python thuần, không bắt buộc CrewAI (ADR-002).

## Trạng thái

**Phase 0: chưa có mã nguồn.** Triển khai từ Phase 3 (`TASK_TRACKER.md` T3-01 → T3-07).

## Thành phần dự kiến

```
agents/
├── registry.py        # 11 agent: key, capability, contract, phase
├── director.py        # plan → dispatch → validation → synthesize
├── base.py            # BaseAgent, AgentContext, AgentArtifact
├── validators.py      # 4 cổng kiểm tra output
├── prompts/           # prompt có version (vd hook_analyst@1.md)
├── video_intelligence.py
├── hook_analyst.py
├── retention_analyst.py
├── viral_title.py
├── seo_specialist.py
├── thumbnail_expert.py
├── cta_engagement.py
├── analytics_detective.py
├── competitor_intelligence.py
└── content_strategist.py
```

## Bất biến

- Output theo envelope `AgentArtifact` (`SYSTEM_ARCHITECTURE.md` §6).
- `kind in (observed, derived)` bắt buộc có `evidence_ids` tồn tại.
- Không agent nào tự gọi mạng; chỉ dùng `integrations/` và `ai_gateway/`.
- Thiếu dữ liệu → `kind: "unavailable"` + lý do, không suy diễn thành số.
