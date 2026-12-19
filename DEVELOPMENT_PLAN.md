# DEVELOPMENT PLAN — BÌNH YOUTUBE VIDEO INTELLIGENCE AI

> Phiên bản: `0.1.0-phase0` · Mô hình: monorepo, 1 lập trình viên + AI agent hỗ trợ · Ngân sách: 0 đồng
> Task chi tiết và trạng thái: `TASK_TRACKER.md`

## 1. Nguyên tắc thực thi

1. **Contract trước, code sau**: mọi thay đổi schema/API/agent contract phải cập nhật tài liệu tương ứng trong cùng PR, và `tools/check_docs_consistency.py` phải xanh.
2. **Vertical slice**: mỗi phase tạo ra luồng chạy được từ UI → API → DB, không làm "nửa tầng".
3. **Mock-first cho phần phụ thuộc ngoài**: AI gateway và YouTube API có provider mock để phát triển và test không cần key.
4. **Không chặn bởi dịch vụ trả phí**: mọi thứ chạy được bằng Docker Compose local + free tier.
5. **Mỗi phase có exit gate**; không sang phase sau khi gate đỏ.

## 2. Tổng quan phase

| Phase | Tên | Mục tiêu | Ước lượng | Trạng thái |
|---|---|---|---|---|
| P0 | Tài liệu & kiến trúc | 7 tài liệu, cấu trúc thư mục, kiểm tra nhất quán | 1–2 ngày | Hoàn thành |
| P1 | Nền tảng backend | FastAPI skeleton, DB + migration + RLS, auth, tenant, CI, Docker | 5–7 ngày | ✅ Hoàn thành 2026-12-18 |
| P2 | Tích hợp & AI gateway | YouTube Data API, OAuth, AI provider + mock, video engine | 5–7 ngày | Chưa bắt đầu |
| P3 | Master Director + 4 agent | Orchestration, validation gate, 4 agent đầu, mock E2E | 6–8 ngày | Chưa bắt đầu |
| P4 | Frontend lõi | Auth, Dashboard, Analysis Studio, lịch sử, responsive | 7–9 ngày | Chưa bắt đầu |
| P5 | Agent Center + Report Center | 3 agent còn lại phần công khai, báo cáo, export | 5–7 ngày | Chưa bắt đầu |
| P6 | Analytics & đối thủ | OAuth Analytics, 3 agent analytics/đối thủ, so sánh | 6–8 ngày | Chưa bắt đầu |
| P7 | Hardening & triển khai | Bảo mật, hiệu năng, observability, deploy 0đ | 4–6 ngày | Chưa bắt đầu |

Ghi chú tiến độ (2026-12-18): P1 xong; P4 (frontend lõi) đã làm trước theo yêu cầu và đã kiểm bằng trình duyệt;
độ tin cậy runtime của P3 (checkpoint resume, sweeper analysis kẹt) và hạ tầng lưu trữ của P5/P7 (S3 thật, khoá phụ
thuộc, backup/restore) đã hoàn thành sớm — xem `TASK_TRACKER.md` §12–§14.

Tổng ước lượng: **39–54 ngày làm việc** cho một người. Có thể rút ngắn nếu dùng AI agent hỗ trợ code.

## 3. Chi tiết từng phase

### Phase 0 — Tài liệu & kiến trúc (hoàn thành)

**Deliverables**

- `SYSTEM_ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `API_SPECIFICATION.md`, `SECURITY_PLAN.md`, `DEVELOPMENT_PLAN.md`, `TASK_TRACKER.md`, `README.md`.
- Cấu trúc thư mục `frontend/`, `backend/`, `agents/`, `video_engine/`, `ai_gateway/`, `integrations/`, `tests/`, `tools/`, `docs/`.
- `.env.example`, `AGENTS.md`.
- `tools/check_docs_consistency.py` kiểm tra chéo tài liệu.

**Exit gate**

- [x] 7 tài liệu tồn tại và không rỗng (đã được chủ dự án xác nhận ngày 2026-12-18).
- [x] 10 agent + Master Director có key thống nhất ở kiến trúc, DB enum, API.
- [x] Mọi bảng trong `DATABASE_SCHEMA.md` được ít nhất 1 endpoint tham chiếu.
- [x] Mọi biến trong `.env.example` được mô tả trong `SECURITY_PLAN.md`.
- [x] Script kiểm tra chạy xanh.

### Phase 1 — Nền tảng backend (5–7 ngày)

**Phạm vi**

- `backend/app/main.py`: FastAPI app, middleware (request-id, CORS, security headers, body limit, exception handler chuẩn hoá lỗi).
- Cấu hình `Settings` (pydantic-settings), fail-fast nếu thiếu biến bắt buộc ở production.
- SQLAlchemy 2.0 models cho **22 bảng**, Alembic `0001_initial` + `0002_rls`.
- Auth: register, login, refresh (rotation + reuse detection trên `refresh_tokens`), logout, forgot/reset password, chấp nhận lời mời.
- Tenancy: middleware `TenantContext`, dependency `require_role`, repository pattern.
- Rate limit in-process (thay được bằng Redis sau).
- `background_jobs` worker loop với `FOR UPDATE SKIP LOCKED`.
- Docker Compose: `db`, `api`, `worker`; `frontend` thêm ở Phase 4.
- CI GitHub Actions: ruff, mypy, bandit, pip-audit, gitleaks, pytest.
- Test: 4 test isolation tenant + test auth flow + test RLS trực tiếp.

**Exit gate**

- `docker compose up` chạy được, `GET /api/v1/health/ready` trả `200`.
- Đăng ký → đăng nhập → refresh → logout chạy end-to-end bằng test.
- 4 test isolation xanh; RLS chứng minh bằng SQL trực tiếp.
- CI xanh trên PR.

### Phase 2 — Tích hợp & AI gateway (5–7 ngày)

**Phạm vi**

- `integrations/youtube_data.py`: `videos.list`, `channels.list`, batch 50, cache, quota accounting vào `usage_ledger`; **không có wrapper `search.list`**.
- `integrations/google_oauth.py`: state ký, đổi code, mã hoá AES-GCM, refresh token, revoke.
- `integrations/youtube_analytics.py`: query `views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage` theo video; chỉ khi có scope.
- `ai_gateway/`: interface `AIProvider` (`generate_structured`), `GeminiProvider`, `MockProvider`, router theo `AI_PROVIDER`, retry/backoff, timeout, JSON-schema validate, đếm token vào `usage_ledger`.
- `video_engine/`: URL parser (allowlist), transcript parser (SRT/VTT), FFmpeg wrapper (chỉ media upload), loudness/scene detect cơ bản.
- Fixture mock: 3 video mẫu + 1 kênh mẫu, phản hồi API giả lập để test offline.

**Exit gate**

- Chạy toàn bộ integration test **không cần API key** (mock provider).
- Test quota: gọi vượt ngưỡng an toàn → `QUOTA_EXCEEDED`, không gọi upstream.
- Test SSRF: 10 URL độc hại bị từ chối.
- Token OAuth không xuất hiện trong bất kỳ response/log nào (test grep log).

### Phase 3 — Master Director + 4 agent (6–8 ngày)

**Phạm vi**

- `agents/registry.py`: 11 entry (kể cả `master_director`), capability, contract Pydantic.
- `agents/director.py`: plan → dispatch theo `depends_on` → validation gate 4 cổng → synthesize → lưu `agent_runs`/`agent_artifacts`.
- 4 agent: `video_intelligence`, `hook_analyst`, `viral_title`, `seo_specialist`.
- `AgentArtifact` validator: chặn `observed`/`derived` thiếu evidence.
- SSE `/analyses/{id}/events`.
- Prompt templates có version trong `agents/prompts/`.

**Exit gate**

- Chạy 1 analysis `video_public` với mock provider tạo đủ 4 artifact + evidence.
- Test: artifact thiếu evidence bị hạ cấp/loại bỏ.
- Test: agent `required` fail → analysis `failed`; agent optional fail → `partial: true`.
- Không có số liệu CTR/retention nào xuất hiện ở mode `video_public` (test khẳng định `kind="unavailable"`).

### Phase 4 — Frontend lõi (7–9 ngày)

**Phạm vi**

- Vite + React + TS + Tailwind, design token, layout responsive (mobile-first, breakpoints sm/md/lg).
- Trang: đăng ký, đăng nhập, quên mật khẩu, Dashboard, Video Analysis Studio, lịch sử phân tích, chi tiết analysis (timeline agent, findings, evidence).
- Access token trong memory, refresh tự động khi 401 (một lần), không lưu token vào storage.
- i18n tiếng Việt mặc định, chuỗi tập trung một file.
- Banner mock mode bắt buộc; trạng thái loading/empty/error đầy đủ; a11y cơ bản (focus ring, aria-label).

**Exit gate**

- Luồng đăng ký → phân tích → xem kết quả chạy trên mock, không lỗi console.
- Kiểm tra 375px, 768px, 1024px, 1440px không tràn layout.
- Lighthouse mobile: performance ≥ 80, accessibility ≥ 90.
- Không có secret trong bundle (`grep AIza dist/` rỗng).

### Phase 5 — Agent Center + Report Center (5–7 ngày)

**Phạm vi**

- 3 agent: `thumbnail_expert` (vision, có flag), `cta_engagement`, `content_strategist`.
- Endpoint xoá analysis (ANL-09) + cascade.
- Agent Center: danh sách 11 agent, capability, lần chạy gần nhất, chi phí token.
- Report Center: tạo report từ analysis, xem markdown, export markdown/json, watermark mock.
- Xoá analysis (cascade), tìm kiếm/lọc lịch sử.

**Exit gate**

- Report mock có watermark; report live không watermark.
- Export JSON round-trip đúng schema.
- Xoá analysis xoá sạch artifacts/evidence (test).

### Phase 6 — Analytics & đối thủ (6–8 ngày)

**Phạm vi**

- 3 agent: `retention_analyst`, `analytics_detective`, `competitor_intelligence`.
- Mode `channel_owned`: liên kết OAuth, chọn kênh, phân tích retention/CTR thật, ngắt kết nối (AUTH-11).
- Mode `competitor`: so sánh 2–5 kênh công khai, bảng so sánh, không suy đoán doanh thu.
- Export PDF (tuỳ chọn, dùng thư viện mã nguồn mở).

**Exit gate**

- Retention chỉ hiển thị khi có scope; nếu thiếu → UI nói rõ lý do.
- So sánh đối thủ chỉ dùng metric công khai; test khẳng định không có field doanh thu.
- Revoke OAuth → analysis `channel_owned` mới bị chặn với `OAUTH_CONNECTION_REQUIRED`.

### Phase 7 — Hardening & triển khai (4–6 ngày)

**Phạm vi**

- Load test nhẹ (locust/k6) cho endpoint đọc + SSE.
- Backup/restore Postgres, script migrate production.
- Observability: log JSON, `/health`, metric cơ bản.
- Runbook deploy: Docker Compose trên VPS hoặc free tier; hướng dẫn biến môi trường.
- Rà soát bảo mật theo checklist `SECURITY_PLAN.md` §15.

**Exit gate**

- Checklist bảo mật §15 hoàn tất 100%.
- Restore DB từ backup thành công trong môi trường sạch.
- Deploy thử trên máy khác từ README trong < 30 phút.

## 4. Định nghĩa hoàn thành (Definition of Done)

Một task chỉ được đánh `done` khi:

1. Code + test (nếu là logic) đã merge.
2. Tài liệu liên quan đã cập nhật và `check_docs_consistency.py` xanh.
3. Không có secret, không có `TODO` treo trong đường chạy chính.
4. CI xanh.
5. Với tính năng người dùng thấy được: đã kiểm tra trên mobile + desktop.

## 5. Rủi ro và phương án

| Rủi ro | Khả năng | Ảnh hưởng | Phương án |
|---|---|---|---|
| Quota YouTube 10k units/ngày không đủ khi nhiều tenant | Trung bình | Cao | Cache ≥ 24h, batch, cấm `search.list`, hàng đợi ưu tiên; xin tăng quota chỉ khi thật cần |
| Gemini free tier giới hạn RPM thấp | Cao | Trung bình | Hàng đợi + backoff, `AI_RPM_LIMIT`, mock cho dev, cho phép đổi provider |
| Chất lượng output agent không ổn định | Cao | Trung bình | JSON schema + validation gate + prompt versioning + test với fixture |
| Người dùng hiểu nhầm mock là thật | Trung bình | Cao | Watermark, banner, header `X-Data-Mode`, không cho tạo report live từ mock |
| Scope OAuth bị Google từ chối (verification) | Trung bình | Cao | Dùng testing mode với user test; chuẩn bị hồ sơ verification từ Phase 6 |
| Chi phí phát sinh ngoài dự kiến | Thấp | Cao | Mặc định 0đ, mọi dịch vụ trả phí phải bật thủ công bằng env |
| RLS bị vô hiệu do role có BYPASSRLS | Thấp | Rất cao | Migration tạo role riêng, test SQL trực tiếp trong CI |
| Dữ liệu analytics bị hiểu sai (retention thấp ≠ nội dung kém) | Trung bình | Trung bình | Agent bắt buộc nêu `limitations`, không kết luận nhân quả |

## 6. Kế hoạch kiểm thử

| Loại | Công cụ | Phạm vi | Phase |
|---|---|---|---|
| Unit | pytest | parser, validator, gateway, crypto | 1–3 |
| Integration | pytest + httpx AsyncClient | API + DB thật (Postgres trong Docker) | 1+ |
| Isolation | pytest | 4 test đa tenant + RLS | 1 |
| Contract | pytest | `AgentArtifact` schema, JSON-schema provider | 3 |
| E2E nhẹ | Playwright (tuỳ chọn) | đăng ký → phân tích mock → report | 5 |
| Bảo mật | bandit, pip-audit, gitleaks, npm audit | toàn repo | 1+ |
| Hiệu năng | k6/locust | endpoint đọc, SSE | 7 |

## 7. Những gì KHÔNG nằm trong kế hoạch này

- Thanh toán/subscription (chỉ có plan `free`).
- Mobile app native.
- Tải video từ YouTube, phân tích frame từ stream YouTube.
- Dự đoán doanh thu đối thủ.
- Multi-region, autoscaling Kubernetes.
