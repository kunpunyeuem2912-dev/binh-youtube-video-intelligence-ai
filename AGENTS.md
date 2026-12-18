# AGENTS.md — bộ nhớ kỹ thuật của repository

Tài liệu này dành cho agent/người tiếp nhận phiên làm việc sau. Đọc trước khi sửa code.

## 1. Dự án là gì

SaaS multi-tenant phân tích video YouTube, Master Director điều phối 10 AI Agent. Stack: React + TS + Vite + Tailwind, FastAPI, PostgreSQL + SQLAlchemy + Alembic, FFmpeg, AI gateway (Gemini mặc định, thay thế được). Ngân sách 0 đồng, không cần GPU.

## 2. Trạng thái hiện tại

- **Phase 0 hoàn thành và đã được chủ dự án xác nhận (2026-12-18)**: chỉ có tài liệu + skeleton thư mục, **chưa có mã nguồn chạy được**.
- Không có `docker-compose.yml`, `package.json`, `requirements.txt` — sẽ tạo ở Phase 1/4.
- Không tự ý triển khai 10 agent khi chưa được xác nhận sang Phase 1/3.

## 3. Nguồn sự thật

| Chủ đề | File |
|---|---|
| Thành phần, agent, hợp đồng output, giới hạn | `SYSTEM_ARCHITECTURE.md` |
| Bảng, cột, enum, RLS | `DATABASE_SCHEMA.md` |
| Endpoint, auth, lỗi, phân quyền | `API_SPECIFICATION.md` |
| Bảo mật, biến môi trường | `SECURITY_PLAN.md` |
| Phase, exit gate, rủi ro | `DEVELOPMENT_PLAN.md` |
| Task và trạng thái | `TASK_TRACKER.md` |

Sửa schema/API/agent key phải sửa tất cả nơi liên quan trong cùng thay đổi, rồi chạy:

```bash
python3 tools/check_docs_consistency.py
```

## 4. Bất biến không được vi phạm

1. `tenant_id` của tài nguyên chỉ đến từ JWT claim `tid`; không endpoint tài nguyên nào nhận `tenant_id` trong body/query. Chỉ `POST /auth/login` và `POST /auth/refresh` nhận `tenant_id` để chọn tenant (luôn verify membership).
2. Không endpoint nào trả `password_hash`, `access_token_enc`, `refresh_token_enc`, hay API key.
3. Mọi finding `observed`/`derived` phải có `evidence_id` tồn tại; thiếu nguồn → `kind="unavailable"`.
4. Không scrape YouTube, không tải video/audio từ URL. FFmpeg chỉ chạy trên file người dùng upload/sở hữu.
5. Không dùng `search.list` (100 units) trong luồng chính.
6. Mock phải được đánh dấu ở 3 nơi: `agent_artifacts.data_mode`, header `X-Data-Mode`, watermark report.
7. Không secret trong git, frontend bundle, log, hay error response.

## 5. Quy ước code (từ Phase 1)

- Router mỏng, nghiệp vụ ở `services/`; mọi query qua repository có `tenant_id`.
- Pydantic `extra="forbid"` cho request schema.
- Type hints đầy đủ, `mypy` sạch, `ruff` sạch.
- Test đặt ở `tests/{unit,integration,isolation}`; test isolation đa tenant là bắt buộc trong CI.
- Không comment mô tả lại code; chỉ comment cho bất biến/ngữ nghĩa không hiển nhiên.
- Chuỗi UI tiếng Việt tập trung ở `frontend/src/i18n/vi.ts`.

## 6. Môi trường phát triển hiện tại

| Công cụ | Trạng thái |
|---|---|
| Python | 3.13.15 (`/usr/local/bin/python3`) |
| Node / npm | 24.22.3 / 12.2.2 |
| Docker | 29.10.2 (daemon có sẵn) |
| ffmpeg / ffprobe | **chưa cài** — phải thêm vào Dockerfile ở Phase 2 |
| psql client | **chưa cài** — dùng `docker exec` vào container db |
| Git | shallow clone (`git rev-parse --is-shallow-repository` = true) |

Ghi chú: `.gitignore` có `var/`, nên thư mục runtime `var/storage` không được commit; ứng dụng tự tạo khi chạy.

## 7. Lệnh thường dùng

```bash
python3 tools/check_docs_consistency.py   # kiểm tra nhất quán tài liệu (Phase 0)
git status --short                        # xem thay đổi
# Phase 1+:
# docker compose up --build
# pytest tests -q
# alembic upgrade head
# ruff check . && mypy backend
```

## 8. Agent key chính thức (không đổi tên)

`master_director`, `video_intelligence`, `hook_analyst`, `retention_analyst`, `viral_title`, `seo_specialist`, `thumbnail_expert`, `cta_engagement`, `analytics_detective`, `competitor_intelligence`, `content_strategist`.

Phân bổ: Phase 3 = 4 agent đầu (trừ retention/analytics/competitor/thumbnail/cta/strategist), Phase 5 = `thumbnail_expert`, `cta_engagement`, `content_strategist`, Phase 6 = `retention_analyst`, `analytics_detective`, `competitor_intelligence`.

## 9. Việc cần làm tiếp

Xem `TASK_TRACKER.md`. Phase 1 bắt đầu từ `T1-01`. Trước khi bắt đầu, cần chủ dự án trả lời 6 câu hỏi mở ở `TASK_TRACKER.md` §4.
