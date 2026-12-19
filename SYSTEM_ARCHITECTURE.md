# SYSTEM ARCHITECTURE — BÌNH YOUTUBE VIDEO INTELLIGENCE AI

> Phiên bản: `0.1.0-phase0` · Trạng thái: **Phase 0 hoàn tất — đã được chủ dự án xác nhận (2026-12-18). Chưa bắt đầu Phase 1.**
> Tài liệu liên quan: `DATABASE_SCHEMA.md`, `API_SPECIFICATION.md`, `SECURITY_PLAN.md`, `DEVELOPMENT_PLAN.md`, `TASK_TRACKER.md`

## 1. Mục tiêu sản phẩm

Nền tảng SaaS đa người dùng (multi-tenant) phân tích video YouTube, trong đó **Master Director** điều phối **10 AI Agent** chuyên môn để tạo ra báo cáo có thể hành động: hook, retention, tiêu đề, SEO, thumbnail, CTA, analytics, đối thủ, chiến lược nội dung.

Ba nguyên tắc bất biến:

1. **Không bịa dữ liệu.** Mọi con số (view, like, comment, CTR, retention, doanh thu) phải đến từ một nguồn có thể kiểm chứng và được gắn `evidence_id`. Nếu không có nguồn → trả về `kind: "unavailable"`, không suy diễn thành số.
2. **Không scraping, không tải video trái phép.** Chỉ dùng YouTube Data API v3, YouTube Analytics API (qua OAuth của chính chủ kênh), và media do người dùng tải lên/sở hữu cho FFmpeg.
3. **Không khoá cứng nhà cung cấp AI.** Mọi lời gọi model đi qua `ai_gateway` với interface thống nhất; Gemini là provider mặc định, có thể thay bằng provider khác hoặc `mock`.

## 2. Sơ đồ tổng thể

```mermaid
flowchart TB
    subgraph Client["Client (React + TS + Vite + Tailwind)"]
        UI[Dashboard / Analysis Studio / Agent Center / Report Center]
    end

    subgraph API["Backend (FastAPI)"]
        MW[Middleware: CORS, Request-ID, Auth, Tenant Context, Rate Limit, Audit]
        R1[api/v1 routers]
        SVC[services: analysis, report, usage, tenancy]
        JOBS[background_jobs worker]
    end

    subgraph Orchestration["Master Director"]
        MD[director.py<br/>plan → dispatch → validate → synthesize]
        REG[agent registry<br/>contracts + capabilities]
    end

    subgraph Agents["10 Agents"]
        A1[video_intelligence]
        A2[hook_analyst]
        A3[retention_analyst]
        A4[viral_title]
        A5[seo_specialist]
        A6[thumbnail_expert]
        A7[cta_engagement]
        A8[analytics_detective]
        A9[competitor_intelligence]
        A10[content_strategist]
    end

    subgraph Engines
        VE[video_engine<br/>FFmpeg / ffprobe]
        GW[ai_gateway<br/>gemini / mock / ollama]
        INT[integrations<br/>YouTube Data API, YouTube Analytics, Google OAuth]
    end

    subgraph Data["PostgreSQL (RLS theo tenant)"]
        DB[(tenants, users, analyses,<br/>agent_runs, agent_artifacts,<br/>evidence_items, reports, ...)]
    end

    subgraph Ops["Vận hành (Phase 5)"]
        ST[(Object storage<br/>local / S3 có SSE)]
        BK[backup_worker<br/>scheduler + advisory lock]
        OFF[(Đích ngoài: file:// / s3://<br/>manifest + SHA-256)]
        RDY[/health/ready<br/>DB + migration + storage/]
    end

    UI -->|HTTPS + JWT| MW --> R1 --> SVC
    SVC --> JOBS --> MD
    MD --> REG
    MD --> A1 & A2 & A3 & A4 & A5 & A6 & A7 & A8 & A9 & A10
    A1 & A2 --> VE
    A1 & A2 & A3 & A4 & A5 & A6 & A7 & A8 & A9 & A10 --> GW
    A1 & A3 & A4 & A5 & A6 & A7 & A8 & A9 --> INT
    A1 & A2 & A3 & A4 & A5 & A6 & A7 & A8 & A9 & A10 --> DB
    SVC --> DB
    MD --> DB
    SVC --> ST
    JOBS --> ST
    BK -->|đọc| ST
    BK -->|đẩy bản có manifest| OFF
    BK -->|log + cảnh báo SMTP| RDY
    RDY -->|probe| ST
    RDY --> DB
```

## 3. Thành phần và trách nhiệm

| Thư mục | Trách nhiệm | Công nghệ | Phase |
|---|---|---|---|
| `frontend/` | SPA tiếng Việt, responsive (Android/iPhone/iPad/desktop), không chứa secret | React 18, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router | 4–6 |
| `backend/` | REST API, auth, tenant context, quản lý job, xuất báo cáo | FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, Uvicorn | 1+ |
| `backend/app/models/` | ORM models ánh xạ 1-1 với `DATABASE_SCHEMA.md` | SQLAlchemy 2.0 typed | 1 |
| `backend/migrations/` | Alembic revisions, bao gồm policy RLS | Alembic | 1 |
| `agents/` | Master Director, registry, 10 agent, contract Pydantic cho output | Python thuần (không bắt buộc CrewAI) | 3–6 |
| `video_engine/` | Parse URL, metadata, transcript do người dùng cung cấp, phân tích media bằng FFmpeg | FFmpeg/ffprobe CLI, pysrt, Pillow | 2–3 |
| `ai_gateway/` | Interface provider, routing model, retry/timeout, JSON-schema validation, đếm token | httpx, Pydantic | 2 |
| `integrations/` | Google OAuth 2.0, YouTube Data API v3, YouTube Analytics API, quota accounting | httpx, google-auth (tuỳ chọn) | 2 |
| `tests/` | Unit + integration + isolation test đa tenant + contract test agent | pytest, httpx AsyncClient, testcontainers (tuỳ chọn) | 1+ |
| `tools/` | Script kiểm tra nhất quán tài liệu, seed dữ liệu mock | Python stdlib | 0+ |
| `infra/observability/` | Prometheus scrape `/metrics`, 14 luật cảnh báo, Alertmanager, dashboard Grafana (profile `obs`, chỉ bind loopback) | Prometheus, Alertmanager, Grafana OSS | 7 |
| `docs/` | ADR, runbook, hướng dẫn triển khai | Markdown | 1+ |
| `backend/app/backup_worker.py` | Scheduler backup ra đích ngoài (`file://`/`s3://`), advisory lock chống chạy chồng, retention, cảnh báo email khi lỗi | Python asyncio, boto3, smtplib | 5 |
| `backend/app/services/storage.py` | Trừu tượng object storage (local/S3, SSE, ranh giới tenant), probe sức khoẻ có cache cho readiness | boto3 | 5 |

Quy ước: **không** có logic nghiệp vụ trong router; router chỉ validate → gọi service. **Không** agent nào gọi thẳng HTTP ra ngoài; agent dùng `integrations/` và `ai_gateway/`.

## 4. Master Director

### 4.1 Trách nhiệm

Nhận `analysis` (một job), lập kế hoạch, phân công agent, kiểm tra chất lượng output, xử lý lỗi, tổng hợp báo cáo cuối.

### 4.2 Vòng đời một analysis

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> planning
    planning --> running
    running --> running: agent xong / retry
    running --> synthesizing
    synthesizing --> completed
    planning --> failed
    running --> failed
    synthesizing --> failed
    queued --> cancelled
    planning --> cancelled
    running --> cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

### 4.3 Kế hoạch (plan) — có thể kiểm tra được

Master Director sinh plan dạng dữ liệu, lưu vào `analyses.plan` (JSONB) để audit lại:

```json
{
  "plan_version": "1.0",
  "mode": "video_public",
  "data_mode": "live",
  "steps": [
    {"step": 1, "agent_key": "video_intelligence", "depends_on": [], "required": true},
    {"step": 2, "agent_key": "hook_analyst", "depends_on": [1], "required": true},
    {"step": 3, "agent_key": "retention_analyst", "depends_on": [1], "required": false, "skip_reason": "no_analytics_scope"},
    {"step": 4, "agent_key": "viral_title", "depends_on": [1, 2], "required": true},
    {"step": 5, "agent_key": "seo_specialist", "depends_on": [1], "required": true},
    {"step": 6, "agent_key": "thumbnail_expert", "depends_on": [1], "required": false},
    {"step": 7, "agent_key": "cta_engagement", "depends_on": [1, 2], "required": true},
    {"step": 8, "agent_key": "analytics_detective", "depends_on": [1], "required": false},
    {"step": 9, "agent_key": "competitor_intelligence", "depends_on": [1], "required": false, "skip_reason": "mode_not_competitor"},
    {"step": 10, "agent_key": "content_strategist", "depends_on": [2, 4, 5, 7], "required": true}
  ],
  "budget": {"max_llm_calls": 24, "max_youtube_units": 60, "max_seconds": 600}
}
```

Quy tắc lập kế hoạch:

- `required=false` khi thiếu capability (ví dụ `retention_analyst` cần scope `yt-analytics.readonly` và kênh thuộc sở hữu). Agent bị bỏ qua phải được ghi vào báo cáo với lý do, **không** được thay bằng số liệu giả.
- `content_strategist` luôn chạy cuối vì tổng hợp từ các agent trước.
- Plan bị giới hạn bởi `budget`; vượt budget → dừng và trả báo cáo một phần kèm `partial: true`.

### 4.4 Kiểm tra kết quả (validation gate)

Mỗi output agent phải qua 4 cổng trước khi được chấp nhận:

| Cổng | Kiểm tra | Thất bại thì |
|---|---|---|
| Schema | Khớp Pydantic contract của agent | Retry 1 lần với prompt sửa lỗi |
| Evidence | Mọi finding có `kind in (observed, derived)` phải có ≥1 `evidence_id` tồn tại trong `evidence_items` | Hạ cấp finding thành `estimated` hoặc loại bỏ |
| Consistency | Không mâu thuẫn số liệu với artifact trước (cùng metric, cùng nguồn) | Đánh dấu `conflict` + ghi chú |
| Policy | Không chứa hướng dẫn vi phạm ToS, không bịa số | Từ chối, chạy lại với prompt an toàn |

### 4.5 Xử lý lỗi

- Lỗi tạm thời (429, 5xx, timeout) → retry exponential backoff, tối đa 3 lần, có jitter.
- Lỗi quota YouTube (`quotaExceeded`) → không retry, đánh dấu agent `skipped: quota_exceeded`, báo cáo tiếp tục với dữ liệu đã có.
- Lỗi vĩnh viễn (video private/deleted, 403 scope) → agent `failed` với `error_code` chuẩn hoá.
- Agent `required` fail → toàn bộ analysis `failed` (không tổng hợp báo cáo nửa vời).
- Agent không `required` fail → analysis vẫn `completed` nhưng `partial: true`.

## 5. Danh sách Agent (registry chính thức)

| # | Agent key | Tên tiếng Việt | Nhiệm vụ chính | Capability bắt buộc | Phase |
|---|---|---|---|---|---|
| 0 | `master_director` | Master Director | Lập kế hoạch, phân công, kiểm tra, tổng hợp | `ai_llm`, `db` | 3 |
| 1 | `video_intelligence` | Video Intelligence Agent | Bóc tách metadata, cấu trúc video, chủ đề, đối tượng | `youtube_data_api`, `ai_llm` | 3 |
| 2 | `hook_analyst` | Hook Analyst | Phân tích 0–30s: kiểu hook, nhịp mở đầu, điểm yếu | `transcript_or_media`, `ai_llm` | 3 |
| 3 | `retention_analyst` | Retention Analyst | Đọc retention curve thật từ YouTube Analytics, phát hiện drop-off | `youtube_analytics_api`, `ai_llm` | 6 |
| 4 | `viral_title` | Viral Title Agent | Sinh và chấm điểm tiêu đề theo CTR pattern đã biết | `youtube_data_api`, `ai_llm` | 3 |
| 5 | `seo_specialist` | SEO Specialist | Keyword, tag, mô tả, khả năng tìm kiếm | `youtube_data_api`, `ai_llm` | 3 |
| 6 | `thumbnail_expert` | Thumbnail Expert | Đánh giá thumbnail công khai (bố cục, chữ, tương phản) | `ai_vision`, `youtube_data_api` | 5 |
| 7 | `cta_engagement` | CTA & Engagement Agent | CTA, comment bait, mức tương tác thực tế | `youtube_data_api`, `ai_llm` | 5 |
| 8 | `analytics_detective` | Analytics Detective | Tìm bất thường trong dữ liệu công khai + analytics (nếu có) | `youtube_analytics_api`, `ai_llm` | 6 |
| 9 | `competitor_intelligence` | Competitor Intelligence | So sánh kênh/video đối thủ từ dữ liệu công khai | `youtube_data_api`, `ai_llm` | 6 |
| 10 | `content_strategist` | Content Strategist | Tổng hợp thành kế hoạch nội dung ưu tiên | `ai_llm` | 5 |

Phase 3 chỉ triển khai **4 agent** (`video_intelligence`, `hook_analyst`, `viral_title`, `seo_specialist`) để khoá contract trước khi mở rộng. Phase 5 thêm 3 agent (`thumbnail_expert`, `cta_engagement`, `content_strategist`); Phase 6 thêm 3 agent phụ thuộc OAuth/analytics (`retention_analyst`, `analytics_detective`, `competitor_intelligence`).

## 6. Hợp đồng output của Agent (bắt buộc)

Mọi agent trả về **một** object theo envelope sau (Pydantic model `AgentArtifact`):

```json
{
  "agent_key": "hook_analyst",
  "artifact_version": "1.0",
  "data_mode": "live",
  "summary": "Video mở bằng câu hỏi trực tiếp, nhưng mất 8 giây đầu không có hình ảnh chuyển động.",
  "findings": [
    {
      "claim": "Hook là câu hỏi trực tiếp",
      "kind": "observed",
      "value": "question",
      "unit": null,
      "evidence_ids": ["ev_01J8..."],
      "confidence": 0.82
    },
    {
      "claim": "Retention trung bình 30s",
      "kind": "unavailable",
      "value": null,
      "reason": "Cần scope yt-analytics.readonly của chủ kênh",
      "evidence_ids": [],
      "confidence": null
    }
  ],
  "recommendations": [
    {"action": "Cắt 0–3s thành 3 cảnh ngắn", "priority": "high", "expected_impact": "estimated"}
  ],
  "limitations": ["Không có transcript chính thức; phân tích dựa trên tiêu đề + mô tả + frame do người dùng tải lên"],
  "metrics_used": ["viewCount", "likeCount"],
  "llm": {"provider": "gemini", "model": "gemini-2.0-flash", "prompt_version": "hook_analyst@1"}
}
```

`kind` chỉ nhận: `observed` (API trả về), `derived` (tính toán từ observed), `estimated` (suy luận của model, có confidence), `unavailable` (không có nguồn).

**Đây là cơ chế chống bịa số liệu ở tầng kiểu dữ liệu**, không chỉ ở prompt.

## 7. Ba chế độ phân tích + Mock

| Mode | Nguồn dữ liệu | Yêu cầu | Ghi chú |
|---|---|---|---|
| `video_public` | YouTube Data API v3 | Chỉ video ID công khai | Không có CTR/retention/doanh thu → `unavailable` |
| `channel_owned` | Data API + YouTube Analytics API | Google OAuth, scope `yt-analytics.readonly`, user là chủ kênh | Có retention, impressions, CTR thật |
| `competitor` | YouTube Data API v3 trên kênh đối thủ | Dữ liệu công khai | Không có analytics nội bộ của đối thủ, không suy đoán doanh thu |

Mock mode:

- Bật bằng `FEATURE_MOCK_MODE=true` **và** chọn `data_mode: "mock"` khi tạo analysis.
- Mọi artifact mock có `data_mode: "mock"`; UI hiển thị banner cảnh báo; report export có watermark "DỮ LIỆU MÔ PHỎNG".
- API trả `X-Data-Mode: mock`; không bao giờ trộn mock và live trong cùng một artifact.
- Seed dữ liệu mock nằm ở `tools/seed_mock.py` (thêm ở Phase 3), không nằm trong đường chạy production.

## 8. Luồng dữ liệu: phân tích video công khai

```mermaid
sequenceDiagram
    participant U as User (Browser)
    participant API as FastAPI
    participant DB as PostgreSQL
    participant W as Worker
    participant MD as Master Director
    participant YT as YouTube Data API
    participant AI as AI Gateway
    U->>API: POST /api/v1/analyses {mode: video_public, video_url}
    API->>API: validate URL → video_id, check quota + rate limit
    API->>DB: INSERT analyses(status=queued, tenant_id)
    API-->>U: 202 {analysis_id}
    U->>API: GET /analyses/{id}/events (SSE)
    W->>DB: claim job (FOR UPDATE SKIP LOCKED)
    W->>MD: run(analysis_id)
    MD->>YT: videos.list(part=statistics,contentDetails,snippet)
    YT-->>MD: metadata (1 unit)
    MD->>DB: INSERT videos, video_metrics_snapshots, evidence_items
    MD->>AI: prompt(agent=video_intelligence, schema)
    AI-->>MD: JSON artifact
    MD->>MD: validation gates
    MD->>DB: INSERT agent_runs, agent_artifacts
    MD-->>W: report payload
    W->>DB: UPDATE analyses(status=completed)
    API-->>U: SSE event analysis.completed
```

## 9. Giới hạn kỹ thuật và ngân sách 0 đồng

| Hạng mục | Giới hạn thực tế | Ảnh hưởng thiết kế |
|---|---|---|
| YouTube Data API v3 | 10.000 units/ngày (quota mặc định). `videos.list` = 1 unit, `channels.list` = 1, `search.list` = 100, `captions.list` = 50 | **Cấm dùng `search.list`** trong luồng chính; batch 50 ID/lần; cache metadata ≥ 24h |
| YouTube Analytics API | Miễn phí, chỉ chủ kênh, cần OAuth | Retention/CTR chỉ có ở mode `channel_owned` |
| Gemini API free tier | RPM/RPD thay đổi theo model và theo thời điểm | Không hardcode; cấu hình `AI_RPM_LIMIT`, có backoff và fallback provider |
| GPU | Không cần | Không dùng model local nặng; FFmpeg chạy CPU |
| FFmpeg | Miễn phí, CPU | Giới hạn `VIDEO_ENGINE_MAX_SECONDS`, xử lý trong worker |
| Hosting | Docker Compose local = 0đ. Free tier PaaS có RAM 512MB–1GB, DB free thường ngủ | Kiến trúc 1 service API + 1 worker + 1 Postgres; không phụ thuộc dịch vụ trả phí |
| Storage | Local disk cho dev; S3-compatible (AWS S3/R2/MinIO) cho production | Interface `StorageBackend` (local + S3 thật, có `list` cho backup); object luôn dưới `tenants/<tenant_id>/`; SSE mặc định `AES256`; backup/restore kiểm SHA-256 (`tools/backup_storage.py`, `tools/restore_storage.py`) |

Chi tiết chi phí tiềm ẩn: xem `README.md` mục "Giới hạn và chi phí".

## 10. Quyết định kiến trúc (ADR tóm tắt)

| ADR | Quyết định | Lý do | Hệ quả |
|---|---|---|---|
| ADR-001 | Monorepo, backend là trung tâm; frontend gọi REST | Đơn giản, 0đ, dễ deploy 1 máy | Không SSR; SEO trang public hạn chế (chấp nhận được cho SaaS sau đăng nhập) |
| ADR-002 | Điều phối agent bằng Python thuần, không bắt buộc CrewAI | Kiểm soát plan/validation/budget, tránh phụ thuộc nặng; CrewAI có thể bọc sau | Tự viết registry + contract; bù lại test dễ và deterministic |
| ADR-003 | Shared schema + `tenant_id` + PostgreSQL RLS | Ít bảng, dễ migrate, cách ly 3 lớp (token, ứng dụng, database) | Mọi query phải set `app.tenant_id`; có test isolation bắt buộc |
| ADR-004 | JWT access (15 phút) + refresh cookie httpOnly, xoay vòng | Chuẩn, không lưu token nhạy cảm trong localStorage | Cần CSRF protection cho refresh endpoint |
| ADR-005 | Hàng đợi job trong Postgres (`background_jobs` + `SKIP LOCKED`) | Không cần Redis ở Phase 1, 0đ | Khi scale lớn mới thêm Redis/Celery; interface `JobExecutor` giữ ổn định |
| ADR-006 | AI gateway bắt buộc JSON-schema validation | Chống hallucination cấu trúc | Cần retry khi model trả sai schema |
| ADR-007 | FFmpeg chỉ dùng cho media người dùng sở hữu/tải lên | Tuân thủ ToS YouTube | Không có tính năng "tải video từ URL" |

## 11. Những gì hệ thống KHÔNG làm

- Không tải/xuống video, audio hay stream từ YouTube.
- Không scrape HTML YouTube, không dùng proxy để lách giới hạn.
- Không hiển thị CTR, retention, impressions, doanh thu cho video/kênh không thuộc sở hữu người dùng.
- Không ước lượng doanh thu đối thủ thành con số cụ thể (chỉ có thể nêu khoảng nếu có nguồn công khai, gắn `estimated` + confidence thấp).
- Không đưa API key vào frontend, không commit secret.
- Không dùng dịch vụ trả phí mặc định; mọi tích hợp trả phí phải là tuỳ chọn do người vận hành bật.

## 16. Vận hành: readiness, xoay khoá và diễn tập

- **Readiness 3 tầng** (`SYS-02`): DB (`SELECT 1` + migration head) và storage thật. Mọi lỗi trả `503`
  kèm `database_detail`/`storage_detail`; không bao giờ trả `500` cho tình huống hạ tầng, vì
  orchestrator/load balancer chỉ hiểu `503` là "tạm thời ngừng đẩy traffic".
- **Khoá mã hoá token OAuth**: `oauth_keyring()` đọc `OAUTH_TOKEN_ENC_KEYS` (JSON `id→base64`).
  Mã hoá bằng khoá `OAUTH_TOKEN_ENC_KEY_ID`; giải mã theo `oauth_connections.token_key_id` nên xoay
  khoá không làm mất token đã lưu. Xoá khoá còn tham chiếu → lỗi rõ ràng, không trả dữ liệu rác.
- **Diễn tập vận hành**: `tools/ops_drill.py` chạy 20 hạng mục trên stack thật (backup/restore,
  xoay khoá, readiness, phục hồi sự cố). Biên bản và runbook: `OPERATIONS_CHECKLIST.md`.
