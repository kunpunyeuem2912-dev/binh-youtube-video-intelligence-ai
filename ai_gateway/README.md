# ai_gateway/

Lớp trừu tượng gọi model AI. Gemini là provider mặc định; có thể thay bằng provider khác hoặc mock.

## Trạng thái

**Phase 0: chưa có mã nguồn.** Triển khai ở Phase 2 (`TASK_TRACKER.md` T2-04, T2-05).

## Thành phần dự kiến

```
ai_gateway/
├── base.py               # AIProvider (generate_structured), AIRequest/AIResponse
├── router.py             # chọn provider theo AI_PROVIDER + fallback
├── schema.py             # validate JSON theo Pydantic/JSON Schema
├── budget.py             # đếm token, chặn vượt AI_MONTHLY_TOKEN_BUDGET
└── providers/
    ├── gemini.py         # REST API Gemini, timeout, retry backoff
    ├── mock.py           # phản hồi cố định theo fixture, không gọi mạng
    └── openai_compat.py  # tuỳ chọn: endpoint tương thích OpenAI (vd Ollama local)
```

## Bất biến

- Không lộ API key ra client; key chỉ đọc từ env phía server.
- Mọi output phải qua JSON-schema validation trước khi trả về agent.
- Provider `mock` phải chạy được toàn bộ test mà không cần key.
- Ghi `provider`, `model`, `prompt_version`, token vào `agent_runs`/`usage_ledger`.
