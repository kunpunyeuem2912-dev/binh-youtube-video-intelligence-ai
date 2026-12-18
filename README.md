# binh-youtube-video-intelligence-ai

Multi-Agent YouTube Analytics & Content Intelligence SaaS

Nền tảng SaaS đa người dùng phân tích video YouTube, do **Master Director** điều phối **10 AI Agent** chuyên môn. Giao diện tiếng Việt, responsive trên Android/iPhone/iPad/desktop.

> **Trạng thái: Phase 0 — Kiến trúc & tài liệu hoàn tất và đã được xác nhận. Chưa có mã nguồn ứng dụng.**
> Chưa triển khai 10 agent. Phase 1 chưa bắt đầu, đang chờ quyết định của chủ dự án.

## Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) | Thành phần, Master Director, 10 agent, hợp đồng output, 3 chế độ phân tích, giới hạn free tier |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | 18 bảng, 12 enum, chỉ mục, Row-Level Security đa tenant |
| [API_SPECIFICATION.md](API_SPECIFICATION.md) | 48 endpoint, xác thực, phân quyền, định dạng lỗi, SSE |
| [SECURITY_PLAN.md](SECURITY_PLAN.md) | Mô hình mối đe doạ, mã hoá token OAuth, quản lý secret, runbook sự cố |
| [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) | 8 phase, exit gate, rủi ro, kế hoạch kiểm thử |
| [TASK_TRACKER.md](TASK_TRACKER.md) | 60 task, trạng thái, câu hỏi mở cần quyết định |
| [AGENTS.md](AGENTS.md) | Bộ nhớ kỹ thuật cho phiên làm việc tiếp theo |

## Cấu trúc repository

```
.
├── frontend/          # React + TypeScript + Vite + Tailwind (Phase 4)
├── backend/           # FastAPI + SQLAlchemy + Alembic (Phase 1)
│   ├── app/           # api, core, db, models, schemas, services
│   └── migrations/    # Alembic revisions
├── agents/            # Master Director + 10 agent (Phase 3/5/6)
├── video_engine/      # URL parser, transcript, FFmpeg (Phase 2)
├── ai_gateway/        # Gemini / mock / provider thay thế (Phase 2)
├── integrations/      # Google OAuth, YouTube Data API, YouTube Analytics (Phase 2)
├── tests/             # unit, integration, isolation (Phase 1+)
├── tools/             # kiểm tra tài liệu, seed mock
└── docs/              # ADR, runbook
```

## Sản phẩm sẽ có

- Đăng ký, đăng nhập, quản lý workspace nhiều thành viên (owner/admin/analyst/viewer).
- Dashboard, **Video Analysis Studio**, **Agent Center**, **Report Center**, lịch sử phân tích.
- 3 chế độ: phân tích video công khai, phân tích kênh cá nhân qua Google OAuth + YouTube Analytics API, nghiên cứu đối thủ từ dữ liệu công khai.
- Chế độ **Mock** được đánh dấu rõ ràng ở UI, API header và file export.

## Giới hạn và chi phí (ngân sách 0 đồng)

| Dịch vụ | Miễn phí | Giới hạn cần biết | Có thể phát sinh chi phí |
|---|---|---|---|
| YouTube Data API v3 | 10.000 units/ngày | `videos.list` = 1 unit, `search.list` = 100 units → **không dùng `search.list`** | Xin tăng quota cần audit, không mất phí nhưng mất thời gian |
| YouTube Analytics API | Miễn phí | Chỉ kênh của chính người dùng cấp quyền | Không |
| Google OAuth | Miễn phí | Cần verification nếu mở cho công chúng với scope nhạy cảm | Không |
| Gemini API | Free tier có hạn mức RPM/RPD thay đổi theo model | Không đảm bảo SLA | **Bật paid tier là phát sinh phí** — mặc định không bật |
| FFmpeg | Mã nguồn mở | Chạy CPU, không cần GPU | Không |
| PostgreSQL | Tự host Docker | 1 máy | Free tier PaaS thường ngủ/giới hạn RAM, nâng cấp là phí |
| Hosting | Docker Compose local | 1 VPS nhỏ nếu muốn online | VPS, domain, object storage là phí tuỳ chọn |
| Email giao dịch | Log ra console khi dev | Gửi email thật cần SMTP | SendGrid/Mailgun free tier có hạn mức |
| Export PDF | Thư viện mã nguồn mở | Chạy CPU | Không |

**Không bắt buộc GPU.** Không có thành phần nào mặc định gọi dịch vụ trả phí; mọi tích hợp trả phí phải được bật thủ công bằng biến môi trường.

## Nguyên tắc dữ liệu (bắt buộc)

1. Không bịa dữ liệu: mọi con số phải có bằng chứng (`evidence_items`) hoặc bị đánh dấu `unavailable`.
2. CTR, retention, impressions, doanh thu **chỉ** có khi phân tích kênh của chính người dùng qua YouTube Analytics API.
3. Không scraping HTML YouTube, không tải video/audio từ URL, không dùng proxy lách giới hạn.
4. Không API key trong frontend hoặc trong git; chỉ `.env` phía server.
5. Mỗi finding có `kind`: `observed` / `derived` / `estimated` / `unavailable` — UI hiển thị rõ.

## Chạy cục bộ (sẽ hoàn thiện ở Phase 1–2)

```bash
cp .env.example .env          # điền SECRET_KEY, DATABASE_URL, GEMINI_API_KEY, YOUTUBE_API_KEY
docker compose up --build     # db + api + worker
# http://localhost:8000/api/v1/health/ready
```

Frontend (Phase 4):

```bash
cd frontend && npm install && npm run dev   # http://localhost:5173
```

## Kiểm tra tính nhất quán tài liệu

```bash
python3 tools/check_docs_consistency.py
```

Script kiểm tra chéo: agent key giữa kiến trúc ↔ DB enum ↔ README thư mục agent; bảng ↔ endpoint; biến môi trường giữa `.env.example` ↔ `SECURITY_PLAN.md`; thư mục đề xuất có tồn tại; phase ↔ task; và quét mẫu secret phổ biến.

## Lộ trình

P0 tài liệu (xong) → P1 backend + auth + multi-tenant → P2 integrations + AI gateway + video engine → P3 Master Director + 4 agent → P4 frontend lõi → P5 Agent Center + Report Center → P6 Analytics + đối thủ → P7 hardening + triển khai.

Chi tiết: [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md).

## Đóng góp

- Mọi thay đổi schema/API/agent contract phải cập nhật tài liệu tương ứng trong cùng PR.
- Chạy `python3 tools/check_docs_consistency.py` trước khi mở PR.
- Không commit `.env`, không commit khoá bí mật.
