# binh-youtube-video-intelligence-ai

Multi-Agent YouTube Analytics & Content Intelligence SaaS

Nền tảng SaaS đa người dùng phân tích video YouTube, do **Master Director** điều phối **10 AI Agent** chuyên môn. Giao diện tiếng Việt, responsive trên Android/iPhone/iPad/desktop.

> **Trạng thái: Phase 0 (tài liệu) + Phase 1 (nền tảng backend) hoàn tất.**
> Đã có backend chạy thật: xác thực, đa tenant có RLS, phân quyền, lời mời, quota, worker job, Docker + CI.
> **Chưa có frontend và chưa triển khai 10 agent** — thuộc Phase 2–5, đang chờ xác nhận sang Phase 2.

## Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) | Thành phần, Master Director, 10 agent, hợp đồng output, 3 chế độ phân tích, giới hạn free tier |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | 22 bảng, 12 enum, chỉ mục, Row-Level Security đa tenant |
| [API_SPECIFICATION.md](API_SPECIFICATION.md) | 51 endpoint, xác thực, phân quyền, định dạng lỗi, SSE |
| [SECURITY_PLAN.md](SECURITY_PLAN.md) | Mô hình mối đe doạ, mã hoá token OAuth, quản lý secret, runbook sự cố |
| [SECURITY_VERIFICATION.md](SECURITY_VERIFICATION.md) | Báo cáo xác minh bảo mật cuối: bảng PASS/FAIL, bằng chứng đo được, lệnh tái lập |
| [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) | 8 phase, exit gate, rủi ro, kế hoạch kiểm thử |
| [TASK_TRACKER.md](TASK_TRACKER.md) | 84 task, trạng thái, câu hỏi mở cần quyết định |
| [OPERATIONS_CHECKLIST.md](OPERATIONS_CHECKLIST.md) | Checklist vận hành chạy lại được: backup/restore, xoay khoá, readiness 3 tầng, phục hồi sự cố, biên bản PASS/FAIL |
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
├── tools/             # kiểm tra tài liệu, seed mock, restore_storage, ops_drill
├── infra/observability/  # Prometheus + Alertmanager + Grafana (profile `obs`)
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

## Chạy cục bộ

### Cách 1 — Docker Compose (khuyến nghị)

```bash
cp .env.example .env
python3 -c "import secrets,base64;print('SECRET_KEY='+secrets.token_urlsafe(48));print('RLS_SIGNING_KEY='+secrets.token_urlsafe(48));print('OAUTH_TOKEN_ENC_KEY='+base64.b64encode(secrets.token_bytes(32)).decode())"
# dán 3 giá trị vừa sinh vào .env
docker compose up -d --build     # db + migrate + api + worker
curl http://localhost:8000/api/v1/health/ready
# {"status":"ok","database":"ok","migrations":"0007"}
```

`RLS_SIGNING_KEY` là khoá HMAC ký identity context của RLS: API/worker ký `(user_id, tenant_id, exp)` cho mỗi
transaction, database xác minh trước khi policy chạy. Thiếu khoá (hoặc khoá khác khoá đã seed trong bảng
`app_rls_secret`) thì mọi truy vấn trả 0 dòng — fail-closed. Production bắt buộc đặt khoá ≥ 32 ký tự, khác giá trị
dev mặc định; migration `0006` đọc đúng biến này khi seed khoá.

Phân quyền credential trong Compose (không dùng `env_file`): `.env` chỉ dùng để nội suy `${...}`, mỗi service
khai báo đúng biến của mình. `api` nhận `DATABASE_URL` (`app_rw`) + `AUTH_DATABASE_URL` (`app_auth`), `worker` nhận
`DATABASE_URL` + `WORKER_DATABASE_URL` (`app_worker`), và **chỉ** service `migrate` nhận `MIGRATION_DATABASE_URL`
cùng mật khẩu các role. Ở `api`/`worker`, `MIGRATION_DATABASE_URL` được đặt rỗng; production sẽ từ chối khởi động
nếu biến này khác rỗng, hoặc nếu role kết nối có `rolsuper`/`rolbypassrls`/`rolcreaterole`.

Sau khi chạy `pytest` (migration test đặt lại mật khẩu role cấp cluster), nếu container `api`/`worker` báo
`password authentication failed`, căn lại mật khẩu theo `.env`:

```bash
tools/align_db_role_passwords.sh
```

### Cách 2 — Chạy trực tiếp (dev)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
cp .env.example .env    # điền DATABASE_URL, MIGRATION_DATABASE_URL, APP_DB_PASSWORD, SECRET_KEY, RLS_SIGNING_KEY, OAUTH_TOKEN_ENC_KEY

cd backend
alembic -c alembic.ini upgrade head        # dùng MIGRATION_DATABASE_URL
uvicorn app.main:app --reload              # http://localhost:8000/docs
python -m app.worker                       # tiến trình xử lý background_jobs
```

Frontend (Phase 4):

```bash
cd frontend && npm install && npm run dev   # http://localhost:5173
```

Chạy frontend sau proxy/tunnel (Vite 5.4 chặn host lạ, phải khai báo):

```bash
cd frontend && VITE_ALLOWED_HOSTS=<host-cua-ban> npm run dev -- --host 0.0.0.0 --port 12000
```

Dev server proxy `/api` → `http://127.0.0.1:8000`, nên API phải chạy cùng máy (docker compose hoặc uvicorn).

## Kiểm thử và chất lượng mã

```bash
python -m pytest                      # 297 test (cần PostgreSQL 16; 2 test Redis skip nếu không có Redis)
ruff check backend tests              # lint
ruff format --check backend tests     # format
python -m mypy                        # type check (40 file, 0 lỗi)
python3 tools/check_docs_consistency.py
```

Test dùng PostgreSQL thật và S3 thật khi có endpoint (không mock DB, không mock kết quả): tạo database `byvia_test`, chạy migration, rồi kiểm tra cách ly tenant
ở cả tầng API và tầng RLS. Biến `TEST_DB_*` cho phép trỏ tới server khác (CI dùng đúng cơ chế này).

Bộ test bảo mật chạy bằng **đúng role database** của từng thành phần, không dùng superuser để kiểm chứng quyền:

| File | Chứng minh |
|---|---|
| `tests/isolation/test_rls.py` | RLS chặn đọc/ghi chéo tenant; `app.tenant_id` một mình không đủ |
| `tests/isolation/test_tenant_context_tamper.py` | Giả mạo `app.tenant_id`/`app.user_id` (mô phỏng SQL injection) không đọc, không ghi, không tự thêm membership, không nâng role |
| `tests/isolation/test_role_privileges.py` | `app_rw` không đọc được `password_hash`, không `DELETE` `users/tenants`; `app_auth` chỉ đọc hash theo đúng email; `app_worker` không chạm bảng danh tính; không role nào là superuser/BYPASSRLS |
| `tests/isolation/test_db_privileges.py` | Quyền bảng/cột/hàm đúng thiết kế least-privilege |
| `tests/integration/test_auth_hardening.py` | Không endpoint nào trả hash; token, cookie, audit, rate limit |

Ba URL kết nối theo role: `DATABASE_URL` (`app_rw`), `AUTH_DATABASE_URL` (`app_auth`), `WORKER_DATABASE_URL` (`app_worker`).
Chi tiết ma trận quyền: `SECURITY_PLAN.md` §5.1.

### Test với S3 thật

`tests/integration/test_s3_storage.py` cần một S3 API thật. Có sẵn service `s3mock` trong compose:

```bash
docker compose --profile s3 up -d s3mock
TEST_S3_ENDPOINT=http://127.0.0.1:9090 TEST_S3_BUCKET=byvia-test \
TEST_S3_ACCESS_KEY=s3mock TEST_S3_SECRET_KEY=s3mock \
python -m pytest tests/integration/test_s3_storage.py
```

Không có `TEST_S3_ENDPOINT` thì các test S3 bị skip (CI luôn chạy vì job backend có service `s3mock`).
`tests/integration/test_backup_scheduler.py` và `test_storage_readiness.py` cũng dùng S3 thật khi có
`TEST_S3_ENDPOINT` (đích backup S3, bucket thiếu, cache probe readiness).

Sau khi chạy `pytest`, role DB của môi trường dev bị đặt lại mật khẩu theo biến của test. Khôi phục:

```bash
sudo python3 tools/repair_dev_credentials.py   # đọc .env, đổi mật khẩu role về đúng .env
docker compose restart api worker
```

### Sao lưu và phục hồi kho object

```bash
# Backend local trong Docker: volume tên `byvia_storage` (api + worker dùng chung)
sudo STORAGE_LOCAL_DIR=/var/lib/docker/volumes/byvia_storage/_data \
  python3 tools/backup_storage.py --dest ./backups/byvia-$(date +%F)

# Backend S3: chạy như bình thường, đọc STORAGE_* từ .env
python3 tools/backup_storage.py --dest ./backups/byvia-$(date +%F)
python3 tools/backup_storage.py --dest ./backups/byvia-2026-12-18 --verify
python3 tools/restore_storage.py --src ./backups/byvia-2026-12-18     # kiểm SHA-256 rồi phục hồi
```

Backup 0 object bị coi là **lỗi** (exit 2) vì đó thường là trỏ nhầm `STORAGE_LOCAL_DIR` hoặc thiếu credential S3 —
dùng `--allow-empty` chỉ khi storage thật sự trống.

Chi tiết kiểm soát và rủi ro còn lại: `SECURITY_PLAN.md` §21.

### Backup tự động ra đích ngoài máy chính (P5-R1)

Service `backup` chạy scheduler trong container riêng, đẩy bản backup ra **đích ngoài** thay vì chỉ
giữ trên máy chủ:

```bash
mkdir -p backups-offsite && sudo chown 10001:10001 backups-offsite   # container chạy uid 10001
# .env: BACKUP_ENABLED=true, BACKUP_DESTINATION=file:///backup
docker compose --profile backup up -d backup

# Hoặc đẩy sang bucket khác (tài khoản riêng) — nên bật versioning + lifecycle cho bucket đó:
# BACKUP_DESTINATION=s3://byvia-backups/byvia
# BACKUP_S3_REGION=... BACKUP_S3_ACCESS_KEY=... BACKUP_S3_SECRET_KEY=... BACKUP_S3_SSE=AES256

# Chạy một lượt (cron ngoài, systemd timer, GitHub Actions...):
docker compose --profile backup run --rm backup python -m app.backup_worker --once

# Diễn tập restore tự động một lượt (đọc lại đúng BACKUP_DESTINATION rồi verify SHA-256):
docker compose --profile drill run --rm restore-drill python -m app.restore_drill_worker --once
```

Compose không dùng `env_file` (xem đầu `docker-compose.yml`), nên `BACKUP_*` và `RESTORE_DRILL_*`
được chuyển tường minh vào container `backup`/`restore-drill`; `api` chỉ nhận các ngưỡng tuổi
(`BACKUP_MAX_AGE_HOURS`, `RESTORE_DRILL_MAX_AGE_HOURS`, `RESTORE_DRILL_INTERVAL_HOURS`) cho metric
`byvia_backup_stale`/`byvia_restore_drill_stale`, không nhận credential S3.

Mỗi lượt drill ghi `restore_drills.source_backup` (bản backup đã kiểm chứng) và chỉ được coi là thành
công khi `verify_restored_tree` xác nhận hash, kích thước, manifest và không có file thừa. Chưa có drill
thành công trong `RESTORE_DRILL_MAX_AGE_HOURS` ⇒ cảnh báo `restore.drill_overdue`.

- Một lượt chạy tại một thời điểm nhờ advisory lock Postgres; lượt thứ hai trả `skipped`.
- Mỗi lượt ghi log JSON `backup.ok` / `backup.failed` và `last_status.json` trong `BACKUP_WORK_DIR`.
- Thất bại → gửi email tới `BACKUP_ALERT_EMAIL` (cần `EMAIL_BACKEND=smtp` + `SMTP_*`) và log `backup.alert_skipped` nếu chưa cấu hình.
- Retention: bản cũ hơn `BACKUP_RETENTION_DAYS` bị xoá khỏi đích, danh sách xoá nằm trong `removed_runs`.
- `BACKUP_ENABLED=false` thì container ngồi im (không thoát) để `restart: unless-stopped` không quay vòng.

### Readiness kiểm cả storage (P5-R5)

`GET /api/v1/health/ready` kiểm 3 tầng: DB (`SELECT 1`), migration head, và storage thật
(`head_bucket` với S3, tạo/ghi thử thư mục với local). Kết quả:

```json
{"status": "ok", "database": "ok", "migrations": "0009", "storage": "ok", "storage_detail": null}
```

Bucket thiếu hoặc mất quyền → `503` kèm `storage: "error"` và `storage_detail` nêu đúng bucket/lỗi
(ví dụ `bucket backup 'byvia-x' chưa tồn tại`). Kết quả probe được cache
`STORAGE_HEALTH_CACHE_SECONDS` giây để load balancer không gọi S3 mỗi request.

### Giám sát: Prometheus + Alertmanager + Grafana (profile `obs`)

```bash
docker compose --profile obs up -d
curl -s http://127.0.0.1:9091/api/v1/targets   # byvia-api: up
curl -s http://127.0.0.1:9091/api/v1/rules     # 14 luật cảnh báo
open http://127.0.0.1:3001                     # dashboard "BYVIA — Vận hành tổng quan"
```

Ba dịch vụ chỉ bind `127.0.0.1`, đều là OSS miễn phí. `/metrics` phơi số liệu backup, restore drill,
DB/storage, request (counter + histogram độ trễ) và tài nguyên tiến trình. Chi tiết danh mục metric,
ngưỡng cảnh báo, cách nối kênh nhận và giới hạn miễn phí: `infra/observability/README.md`.

Khi DB chết, `/metrics` vẫn trả `200` với `byvia_db_up 0` (không chết theo DB), để Prometheus còn
bắn được `ByviaDatabaseDown`.

### Khoá phụ thuộc

`backend/requirements.lock` và `backend/requirements-dev.lock` là nguồn cài đặt (Dockerfile + CI). Sau khi đổi
`requirements*.txt`, regenerate bằng `uv pip compile ... --python-version 3.12 --upgrade --exclude-newer 2026-12-15`
(lệnh đầy đủ ở `SECURITY_PLAN.md` §21.4); CI có bước `Verify lock files are in sync` nên quên regenerate sẽ đỏ.
Mốc `--exclude-newer` giữ bước kiểm tra tất định, không đỏ chỉ vì PyPI ra bản vá mới.

## API đã có (Phase 1)

| Nhóm | Endpoint |
|---|---|
| Hệ thống | `GET /api/v1/health`, `GET /api/v1/health/ready`, `GET /api/v1/meta/limits` |
| Xác thực | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/forgot-password`, `/auth/reset-password`, `GET /auth/me`, `POST /auth/invitations/accept` |
| Workspace | `GET/PATCH /tenants/current`, `GET /tenants/current/members`, `PATCH/DELETE /tenants/current/members/{id}`, `POST /tenants/current/invitations`, `DELETE /tenants/current/invitations/{id}` |

Đặc điểm bảo mật đã kiểm chứng bằng test: refresh token rotation + phát hiện dùng lại, cookie httpOnly + CSRF,
khoá tài khoản sau 5 lần sai, RLS chặn đọc/ghi chéo tenant, `audit_logs` không thể xoá bằng role ứng dụng,
token cũ bị vô hiệu khi đổi role (TOKEN_STALE), workspace bị tạm ngưng bị chặn (TENANT_SUSPENDED).

Migration được kiểm tra đảo ngược (`upgrade → downgrade → upgrade`) và so khớp ORM ↔ database (bảng, cột, 12 enum).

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
