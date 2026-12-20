# TASK TRACKER — BÌNH YOUTUBE VIDEO INTELLIGENCE AI

> Cập nhật lần cuối: 2026-12-18 · Phase hiện tại: **P1 hoàn thành nền tảng backend, chờ xác nhận sang P2**
> Trạng thái hợp lệ: `todo`, `in_progress`, `done`, `blocked`

## 1. Tổng hợp theo phase

| Phase | Tổng task | done | in_progress | todo | blocked |
|---|---|---|---|---|---|
| P0 | 9 | 9 | 0 | 0 | 0 |
| P1 | 35 | 35 | 0 | 0 | 0 |
| P2 | 8 | 0 | 0 | 8 | 0 |
| P3 | 7 | 0 | 0 | 7 | 0 |
| P4 | 8 | 0 | 0 | 8 | 0 |
| P5 | 6 | 0 | 0 | 6 | 0 |
| P6 | 6 | 0 | 0 | 6 | 0 |
| P7 | 5 | 0 | 0 | 5 | 0 |
| **Tổng** | **77** | **37** | **0** | **40** | **0** |

## 2. Danh sách task

| ID | Task | Phase | Status | Phụ thuộc | Ghi chú |
|---|---|---|---|---|---|
| T0-01 | Kiểm tra repository, git, toolchain (python/node/docker/ffmpeg/psql) | P0 | done | - | Repo chỉ có README + .gitignore; thiếu ffmpeg, psql |
| T0-02 | Viết `SYSTEM_ARCHITECTURE.md` | P0 | done | T0-01 | 11 agent, 7 ADR, giới hạn free tier |
| T0-03 | Viết `DATABASE_SCHEMA.md` | P0 | done | T0-02 | 18 bảng, 12 enum, RLS 16 bảng |
| T0-04 | Viết `API_SPECIFICATION.md` | P0 | done | T0-03 | 48 endpoint, ma trận phân quyền |
| T0-05 | Viết `SECURITY_PLAN.md` | P0 | done | T0-02 | 46 biến môi trường, runbook |
| T0-06 | Viết `DEVELOPMENT_PLAN.md` + `TASK_TRACKER.md` | P0 | done | T0-02 | 8 phase, exit gate |
| T0-07 | Tạo cấu trúc thư mục + `.env.example` + `AGENTS.md` | P0 | done | T0-02 | Có README con trong mỗi thư mục |
| T0-08 | Cập nhật `README.md` (giữ nội dung gốc) | P0 | done | T0-06 | Thêm giới hạn, chi phí, quickstart |
| T0-09 | Viết `tools/check_docs_consistency.py` và chạy xanh | P0 | done | T0-03, T0-04, T0-05 | 8 nhóm kiểm tra |
| T1-01 | Khởi tạo `backend/` (FastAPI app, settings, logging, error handler) | P1 | done | T0-09 | `app/main.py`, `core/{config,errors,logging}.py`; fail-fast khi thiếu secret ở production |
| T1-02 | SQLAlchemy models 18 bảng + Alembic `0001_initial` | P1 | done | T1-01 | `models/*` 18 bảng + `0001_initial_schema.py`; đã chạy trên PostgreSQL 16 |
| T1-03 | Migration `0002_rls`: bật RLS, policy, role `app_rw` | P1 | done | T1-02 | `0002_rls.py`: role `app_rw`/`app_auditor`, 16 policy, trigger `updated_at`; kiểm chứng bằng test |
| T1-04 | Auth: register/login/refresh rotation/reuse detection/logout | P1 | done | T1-02 | Argon2id, JWT 15 phút, refresh rotation + phát hiện reuse, lockout 5 lần/15 phút |
| T1-05 | Auth: forgot/reset password + audit log | P1 | done | T1-04 | Reset token stateless gắn `password_hash`, TTL 30 phút; gửi qua cổng `services/email.py` |
| T1-06 | Tenancy middleware + `require_role` + repository pattern | P1 | done | T1-03 | `db/deps.py`: `get_db`, `get_principal`, `get_tenant_db`, `require_role`; RLS `SET LOCAL` |
| T1-07 | Rate limit + quota guard + `usage_ledger` service | P1 | done | T1-06 | `core/rate_limit.py` (in-process) + `services/usage.py`: 10.000 unit YouTube/ngày, 60 lượt/ngày |
| T1-08 | Worker `background_jobs` với `FOR UPDATE SKIP LOCKED` | P1 | done | T1-02 | `services/jobs.py` + `app/worker.py`: SKIP LOCKED, backoff luỹ thừa, `--once` để test |
| T1-09 | Docker Compose (db/api/worker) + CI GitHub Actions | P1 | done | T1-01 | `docker-compose.yml`, `backend/Dockerfile`, CI ruff + pytest + docs; image và container đã chạy thật |
| T1-10 | Test: 4 isolation tenant + RLS trực tiếp + auth flow | P1 | done | T1-03, T1-04 | 67 test xanh trên PostgreSQL thật: 12 cách ly tenant, 5 RLS trực tiếp, 3 migration/ORM, 7 RBAC, 10 gia cố bảo mật |
| T1-11 | Chấp nhận lời mời (AUTH-10): token, kiểm tra email khớp, tạo membership | P1 | done | T1-06 | `POST /auth/invitations/accept` + `services/tenancy.py`; hash một lần, TTL 7 ngày |
| T1-12 | Least privilege DB cho `users`/`tenants`: RLS theo hàng + 5 hàm `SECURITY DEFINER` | P1 | done | T1-03 | `0003_least_privilege.py`: 6 policy, thu hồi `DELETE`, `app_current_user_id()/app_current_tenant_id()`, hàm `auth_user_by_email`, `auth_tenant_slug_exists`, `tenant_member_directory`, `my_workspaces`, `worker_tenant_ids_with_jobs`; `db/functions.py` |
| T1-13 | Kiểm tra trạng thái tài khoản trên **mọi** request (locked/suspended, kể cả token còn hạn) | P1 | done | T1-06 | `db/deps.py`: `ACCOUNT_DISABLED` 403, `ACCOUNT_LOCKED` 423; refresh cũng bị chặn |
| T1-14 | An toàn migration: không DROP ROLE/xoá dữ liệu, test tĩnh + roundtrip trước khi áp dụng | P1 | done | T1-03 | `tests/integration/test_migration_safety.py`: chặn `DROP ROLE/DATABASE/SCHEMA`, `TRUNCATE TABLE`, `DELETE FROM`, `DROP TABLE` trong downgrade, kiểm tra single head |
| T1-15 | CI security gate: bandit, pip-audit, gitleaks | P1 | done | T1-09 | Job `Security (bandit + pip-audit)` và `Secret scan (gitleaks)`; nâng `cryptography>=50,<51` để vá 4 CVE; bandit 0 phát hiện |
| T1-16 | Rate limit Redis cho nhiều instance + fallback in-process có cảnh báo | P1 | done | T1-07 | `core/rate_limit.py`: `RedisRateLimiter` (INCR/EXPIRE), `RATE_LIMIT_FAIL_CLOSED`, test 2 instance chia sẻ bộ đếm; CI chạy Redis 7 service |
| T1-17 | Cô lập `password_hash`: bỏ khỏi kết quả `user_by_email`, thêm `auth_credentials_by_email`/`auth_password_hash_by_id`, cột `deferred` ở ORM | P1 | done | T1-15 | Chỉ `app_auth` EXECUTE; `app_rw` không có quyền cột; `test_role_privileges` + `test_api_never_returns_password_hash` |
| T1-18 | RLS không tin GUC: policy đòi `tenant_id IN app_authorized_tenant_ids()`, `memberships` tách 4 policy, worker là role riêng | P1 | done | T1-17 | `test_tenant_context_tamper.py` (9 test) mô phỏng SQL injection đổi `app.tenant_id`/`app.user_id` |
| T1-19 | Tách role DB: `app_auth`, `app_worker`, `app_migrator`, `app_definer` + chuyển ownership schema | P1 | done | T1-18 | `0004_security_roles`; ma trận quyền ở `SECURITY_PLAN.md` §5.1 |
| T1-20 | mypy chạy trong CI (40 file, 0 lỗi) | P1 | done | T1-01 | `[tool.mypy]` trong `pyproject.toml`, bước "Type check" trong job backend |
| T1-21 | Kiểm chứng role migration: `app_migrator` chạy được DDL nhưng vẫn bị RLS | P1 | done | T1-19 | `test_app_migrator_can_run_ddl_for_future_migrations`, `test_app_migrator_is_still_subject_to_rls` — **lưu ý:** test này là dương tính giả trước `0005` (xem T1-26) |
| T1-22 | Ghi mô hình đe doạ SQL injection + rủi ro còn lại (mạo danh `app.user_id`) | P1 | done | T1-18 | `SECURITY_PLAN.md` §5.2, §5.3 |
| T1-23 | Sửa healthcheck worker trong Docker (image kiểm tra cổng 8000 nên worker luôn unhealthy) | P1 | done | T1-19 | Compose override kiểm tra `/proc/1/cmdline`; `docker compose ps` → worker `healthy` |
| T1-24 | Audit F-1: cô lập credential theo service, bỏ `env_file: .env` ở `api`/`worker`, `MIGRATION_DATABASE_URL` rỗng ở runtime | P1 | done | T1-23 | `docker compose exec api env` chỉ có `app_rw`/`app_auth`; `tests/unit/test_compose_secrets.py`; guard production trong `Settings.validate_for_startup()` |
| T1-25 | Audit F-2: `FORCE ROW LEVEL SECURITY` cho 18/18 bảng tenant + thu hồi `CREATE` trên `public`/database | P1 | done | T1-19 | `0005_force_rls`; đo lại `app_migrator` thấy `channels=0`; `test_all_tenant_tables_force_rls` |
| T1-26 | Audit F-3: sửa test dương tính giả `test_app_migrator_is_still_subject_to_rls` (seed dữ liệu thật) | P1 | done | T1-25 | Test đỏ khi `alembic downgrade 0004`, xanh ở `0005` |
| T1-27 | Audit F-4: alembic fail-closed, chỉ dùng `MIGRATION_DATABASE_URL` | P1 | done | T1-19 | `backend/migrations/env.py`; `alembic` không có biến → `RuntimeError` rõ ràng |
| T1-28 | Audit F-5: `verify_runtime_role()` chặn role `rolsuper`/`rolbypassrls`/`rolcreaterole`, log `db_role` | P1 | done | T1-24 | `tests/integration/test_runtime_role_guard.py` (3 test) |
| T1-29 | Audit: 28 test SQL injection + giả mạo tenant context qua API thật | P1 | done | T1-18 | `tests/isolation/test_sql_injection.py`: không 5xx, không lộ dữ liệu, token `tid` tenant lạ → 403 `MEMBERSHIP_INACTIVE` |
| T1-30 | Audit: kiểm chứng migration trên DB trắng, DB đang ở `0004`, và vòng `downgrade`/`upgrade` | P1 | done | T1-25 | DB trắng `0001→0005`; DB có dữ liệu giữ nguyên 2 tenant/2 user/2 channel; `forced` 2 → 18 → 2 → 18 |
| T1-31 | Audit vòng 2 F-9: danh tính do server ký HMAC, không tin `app.user_id` từ phía gọi | P1 | done | T1-29 | `0006_identity_signing`; `app/core/identity.py`; `app_identity_verified_context()`; `tests/isolation/test_identity_forgery.py` (17 test) |
| T1-32 | Audit vòng 2 F-10: bỏ nhánh policy `current_user='app_worker'`, worker chỉ trong tenant đã ký | P1 | done | T1-31 | `0006` xoá nhánh bypass; `app.worker_sig` + `session_user='app_worker'`; `tests/isolation/test_worker_scope.py` (12 test) |
| T1-33 | Audit vòng 2 F-11: hàm definer dùng danh tính đã ký, thu hồi EXECUTE hàm PII khỏi worker | P1 | done | T1-31 | `tenant_member_directory()`, `my_workspaces()`; test danh bạ + `test_worker_cannot_call_pii_functions` |
| T1-34 | Audit vòng 2 F-12: ghim thuộc tính role và cắt membership chéo giữa các role ứng dụng | P1 | done | T1-31 | `ALTER ROLE ... NOSUPERUSER NOBYPASSRLS NOCREATEROLE`; `REVOKE app_definer`; `tests/isolation/test_migrator_control.py` (10 test) |
| T1-35 | Audit vòng 2 F-13: khoá ký bắt buộc ở production + test đối chiếu khoá DB với tiến trình | P1 | done | T1-31 | `RLS_SIGNING_KEY`/`RLS_CONTEXT_TTL_SECONDS`; `test_signing_key_matches_database_secret`; `tests/unit/test_config.py` |
| T2-01 | `integrations/youtube_data.py` (videos.list, channels.list, batch, cache) | P2 | todo | T1-07 | Không có `search.list` |
| T2-02 | `integrations/google_oauth.py` (state, code exchange, AES-GCM, refresh, revoke) | P2 | todo | T1-04 | AAD = tenant:user:provider |
| T2-03 | `integrations/youtube_analytics.py` (metrics theo video) | P2 | todo | T2-02 | Chỉ khi có scope |
| T2-04 | `ai_gateway/` interface + `GeminiProvider` + `MockProvider` | P2 | todo | T1-01 | JSON-schema validate, retry |
| T2-05 | Đếm token + quota vào `usage_ledger`, guard budget | P2 | todo | T2-04 | Chặn trước khi gọi |
| T2-06 | `video_engine/` URL parser allowlist + transcript parser | P2 | todo | T1-01 | Chống SSRF |
| T2-07 | `video_engine/` FFmpeg wrapper (chỉ media upload) | P2 | todo | T2-06 | Loudness, scene detect |
| T2-08 | Fixture mock (3 video, 1 kênh) + integration test offline | P2 | todo | T2-01, T2-04 | Không cần API key |
| T3-01 | `agents/registry.py` 11 entry + contract Pydantic | P3 | todo | T2-04 | Khớp enum `agent_key` |
| T3-02 | `agents/director.py`: plan, dispatch theo `depends_on`, budget | P3 | todo | T3-01 | Lưu `analyses.plan` |
| T3-03 | Validation gate 4 cổng (schema/evidence/consistency/policy) | P3 | todo | T3-02 | Hạ cấp hoặc loại finding sai |
| T3-04 | Agent `video_intelligence` + prompt v1 | P3 | todo | T3-03 | Có evidence bắt buộc |
| T3-05 | Agent `hook_analyst` + `viral_title` + `seo_specialist` | P3 | todo | T3-04 | Không bịa CTR |
| T3-06 | SSE `/analyses/{id}/events` + lưu `agent_runs` | P3 | todo | T3-02 | Heartbeat 15s |
| T3-07 | Test: mock E2E, evidence thiếu, optional agent fail → partial | P3 | todo | T3-05 | Khẳng định `unavailable` |
| T4-01 | Khởi tạo `frontend/` (Vite, TS, Tailwind, design token, layout) | P4 | todo | T3-06 | Mobile-first |
| T4-02 | Auth pages + AuthProvider (token trong memory, refresh 1 lần) | P4 | todo | T4-01 | Không localStorage |
| T4-03 | Dashboard (usage, analysis gần đây, CTA) | P4 | todo | T4-02 | Banner mock |
| T4-04 | Video Analysis Studio (nhập URL, chọn mode, tiến trình SSE) | P4 | todo | T4-02 | Hiển thị `X-Data-Mode` |
| T4-05 | Trang chi tiết analysis (timeline agent, findings, evidence) | P4 | todo | T4-04 | Evidence click được |
| T4-06 | Lịch sử phân tích + filter + phân trang | P4 | todo | T4-03 | |
| T4-07 | i18n tiếng Việt mặc định + chuỗi tập trung | P4 | todo | T4-01 | |
| T4-08 | Responsive QA 375/768/1024/1440 + a11y cơ bản | P4 | todo | T4-05 | Lighthouse a11y ≥ 90 |
| T5-01 | Agent `thumbnail_expert` (vision, feature flag) | P5 | todo | T3-07 | `FEATURE_THUMBNAIL_VISION` |
| T5-02 | Agent `cta_engagement` + `content_strategist` | P5 | todo | T3-07 | Tổng hợp cuối |
| T5-03 | Agent Center (11 agent, capability, lần chạy, token) | P5 | todo | T4-03 | |
| T5-04 | Report Center: tạo/xem report, export markdown/json | P5 | todo | T4-05 | Watermark mock |
| T5-05 | Xoá analysis (ANL-09, cascade) + xoá report file | P5 | todo | T5-04 | Chặn khi đang chạy, `409 ANALYSIS_RUNNING` |
| T5-06 | Test: report watermark, export round-trip, cascade delete | P5 | todo | T5-05 | |
| T6-01 | OAuth flow UI + trang quản lý kết nối Google (kể cả ngắt kết nối AUTH-11) | P6 | todo | T5-01 | Scope tối thiểu |
| T6-02 | Mode `channel_owned`: sync kênh + snapshot định kỳ | P6 | todo | T6-01 | Tôn trọng quota |
| T6-03 | Agent `retention_analyst` + `analytics_detective` | P6 | todo | T6-02 | Chỉ dữ liệu thật |
| T6-04 | Agent `competitor_intelligence` + mode `competitor` | P6 | todo | T6-02 | Chỉ metric công khai |
| T6-05 | Trang so sánh đối thủ (2–5 kênh) | P6 | todo | T6-04 | Không field doanh thu |
| T6-06 | Export PDF (thư viện mã nguồn mở, chạy CPU) | P6 | todo | T5-04 | Trả `501 FEATURE_DISABLED` trước Phase 6 |
| T7-01 | Load test k6/locust endpoint đọc + SSE | P7 | todo | T6-06 | |
| T7-02 | Backup/restore Postgres + script migrate production | P7 | todo | T6-06 | Phải restore thử trên môi trường sạch |
| T7-03 | Observability: log JSON, metric, alert ngưỡng quota | P7 | todo | T7-01 | |
| T7-04 | Runbook deploy 0đ (Docker Compose / free tier) | P7 | todo | T7-02 | < 30 phút từ README |
| T7-05 | Rà soát checklist bảo mật §15 + pen-test nội bộ | P7 | todo | T7-04 | 100% checklist |

## 3. Nhật ký phase

| Ngày | Phase | Sự kiện |
|---|---|---|
| 2026-12-18 | P0 | Khởi tạo tài liệu kiến trúc, schema, API, bảo mật, kế hoạch; tạo skeleton thư mục; script kiểm tra nhất quán chạy xanh |
| 2026-12-18 | P0 | Rà soát toàn bộ: bổ sung bảng `refresh_tokens` (18 bảng), endpoint ANL-09/AUTH-11 (48 endpoint), sửa audit_logs FK, chuẩn hoá cách ly 3 lớp, thêm `TRUSTED_PROXY` |
| 2026-12-18 | P0 | Chủ dự án xác nhận hoàn thành Phase 0 |
| 2026-12-18 | P1 | Chủ dự án xác nhận Phase 0 + chốt Q1–Q6 (kèm 3 yêu cầu: Storage Adapter, kiến trúc email sẵn sàng, giữ kế hoạch Google OAuth) |
| 2026-12-18 | P1 | Dựng backend FastAPI + 18 bảng ORM + 2 migration (schema, RLS) chạy thật trên PostgreSQL 16 |
| 2026-12-18 | P1 | Auth đầy đủ (register/login/refresh rotation/logout/reset), tenancy + RBAC, lời mời, quota, rate limit, worker job |
| 2026-12-18 | P1 | Sửa 2 lỗi phát hiện qua test: `INSERT ... RETURNING` trên `audit_logs` toàn cục bị policy SELECT chặn; bộ đếm sai mật khẩu bị rollback khi raise |
| 2026-12-18 | P1 | Docker image build + chạy container thật: `/health` và `/health/ready` trả `migrations: 0002` |
| 2026-12-18 | P1 | Rà soát PR #1: 4 lỗi thật được sửa (RLS context sai thứ tự, tenant suspended, downgrade DROP ROLE, thiếu log 5xx) + 20 test mới |
| 2026-12-18 | P1 | Least privilege `users`/`tenants`: RLS theo hàng + 5 hàm `SECURITY DEFINER`, worker không quét toàn bộ tenant |
| 2026-12-18 | P1 | Kiểm tra trạng thái tài khoản mọi request; 9 test quyền DB, 8 test an toàn migration, 5 test khoá tài khoản |
| 2026-12-18 | P1 | CI security gate: bandit + pip-audit + gitleaks; nâng cryptography 50.0.2 vá 4 CVE |
| 2026-12-18 | P1 | Rate limit Redis cho nhiều instance + fallback in-process; test 2 instance chia sẻ bộ đếm |

## 4. Câu hỏi mở — ĐÃ CHỐT (2026-12-18)

Chủ dự án chấp nhận toàn bộ đề xuất mặc định Q1–Q6, kèm 3 yêu cầu bổ sung:

1. **Storage**: Phase 1 dùng local storage nhưng phải có **Storage Adapter** để chuyển sang Cloud Storage — đã hiện thực
   ở `backend/app/services/storage.py` (`LocalStorageBackend`, `S3StorageBackend`, `get_storage`, `tenant_key`).
2. **SMTP**: không cần ở Phase 1, nhưng kiến trúc phải sẵn sàng — đã có cổng `EmailSender` + registry backend,
   hiện dùng `ConsoleEmailSender`.
3. **Google login**: có thể lùi sang P6/P7 nhưng **không được xoá** kế hoạch Google OAuth để kết nối kênh YouTube
   (cần cho YouTube Analytics) — kế hoạch P1/P2 giữ nguyên (`GOOGLE_OAUTH_*`, `integrations/google_oauth.py`).

| # | Câu hỏi | Quyết định |
|---|---|---|
| Q1 | Triển khai thử trên VPS riêng hay chỉ Docker Compose local? | Docker Compose local trước, VPS ở P7 |
| Q2 | Có cần xác thực email thật (SMTP) ở Phase 1 không? | Không bắt buộc: log link ra console ở dev, cấu hình SMTP ở P7 |
| Q3 | Có cần đăng nhập Google (OIDC) cho tài khoản người dùng, ngoài OAuth YouTube? | Để P6, Phase 1 chỉ email/mật khẩu |
| Q4 | Có cần PDF export ngay từ P5? | Không, P6 |
| Q5 | Ngôn ngữ thứ hai cho UI (English)? | Chưa, kiến trúc i18n sẵn sàng |
| Q6 | Tên miền và tên thương hiệu chính thức? | Dùng tạm "Bình YouTube Intelligence" |

## 5. Quy ước cập nhật

- Mỗi PR phải cập nhật đúng một dòng task tương ứng (hoặc thêm task mới).
- Task bị chặn phải ghi lý do vào cột `Ghi chú` và đổi status thành `blocked`.
- Không đánh `done` khi CI đỏ hoặc tài liệu chưa cập nhật.

## 6. Exit gate P1 — kết quả kiểm chứng (2026-12-18)

| Hạng mục | Lệnh | Kết quả |
|---|---|---|
| Nhất quán tài liệu | `python3 tools/check_docs_consistency.py` | ✅ 1700 kiểm tra xanh |
| Lint | `ruff check backend tests` | ✅ 0 lỗi |
| Format | `ruff format --check backend tests` | ✅ 63 file đã chuẩn |
| Test | `python -m pytest` | ✅ 95 passed + 2 skipped (không có Redis); **97 passed** khi có `TEST_REDIS_URL` (unit 22, integration 54, isolation 21) |
| Quyền DB | `tests/isolation/test_db_privileges.py` | ✅ 9/9: `users`/`tenants` vô hình khi thiếu context, không đọc chéo, không `DELETE`, definer pin `search_path` |
| Tài khoản bị khoá | `test_auth_hardening.py` (5 test mới) | ✅ token còn hạn vẫn bị chặn: `403 ACCOUNT_DISABLED`, `423 ACCOUNT_LOCKED`, refresh bị chặn |
| An toàn migration | `tests/integration/test_migration_safety.py` | ✅ 8/8 (không DROP ROLE, không xoá dữ liệu, single head) |
| Bảo mật phụ thuộc | `bandit -r backend/app -ll` / `pip-audit -r backend/requirements.txt` | ✅ bandit 0 phát hiện; pip-audit 0 CVE (sau khi nâng `cryptography` 50.0.2) |
| Quét secret | `gitleaks detect` (Docker, 6 commit) | ✅ no leaks found |
| Migration đảo ngược | test `upgrade head → downgrade base → upgrade head` trên DB riêng | ✅ 18 bảng/22 policy tái tạo đúng |
| Drift ORM ↔ DB | test so khớp cột + 12 enum với `information_schema`/`pg_enum` | ✅ không lệch |
| RBAC | test ma trận role viewer/analyst/admin/owner | ✅ 403 đúng chỗ, TOKEN_STALE khi đổi role |
| Gia cố bảo mật | test token hết hạn/không hợp lệ, cookie flags, audit, rate limit 429, tenant bị ngưng | ✅ 10/10 |
| CI thật (vòng 1) | GitHub Actions run [50206976273](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50206976273) | ✅ success — `67 passed`, lint + format + docs |
| CI thật (vòng 2 — bảo mật) | run [50210492795](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50210492795) | ✅ 4/4 job success: Backend `97 passed in 21.42s` (Redis thật, không skip), Docs, Security (bandit + pip-audit), Secret scan (gitleaks) |
| Migration | `alembic upgrade head` trên PostgreSQL 16 | ✅ 18 bảng + 22 policy RLS + 5 hàm definer |
| Container | `docker build` + `docker run` | ✅ `/health/ready` trả `migrations: 0003`, đăng ký/đăng nhập qua container OK |

## 7. Việc còn lại trước khi mở P2

- **CI chỉ chạy trên `pull_request` và push vào `main`** (theo `on:` trong workflow). Push lên nhánh tính năng
  không tạo run, và `workflow_dispatch` chỉ khả dụng khi workflow đã có trên nhánh mặc định — đó là lý do
  trước khi mở PR #1 thấy 0 run. Không kết luận "CI đỏ/xanh" từ việc không thấy run.
- mypy đã bật trong CI (T1-20): `python -m mypy` → 0 lỗi trên 40 file.
- Rủi ro còn lại đã ghi nhận: SQL injection đủ mạnh để `SET app.user_id` có thể mạo danh một user (không đọc được hash,
  không sang tenant khác). Hướng xử lý triệt để: role DB theo tenant + `SET ROLE` (`SECURITY_PLAN.md` §5.3).
- Migration đầu tiên trên database trắng cần role owner (tạo schema); từ `0004` object thuộc `app_migrator`.
- Rate limit: Redis đã hiện thực (`REDIS_URL`); nếu chạy nhiều instance mà **không** đặt `REDIS_URL` thì bộ đếm
  tách rời từng tiến trình — giới hạn này được log cảnh báo và ghi trong `SECURITY_PLAN.md` §11.
- Frontend (P4) và Google OAuth/YouTube integrations (P2) chưa có — đúng thứ tự kế hoạch.
- Các endpoint còn lại trong 48 (analysis, agents, reports) thuộc P3/P5.
- Chưa có `.env` thật trên máy; dùng `.env.example` + `MIGRATION_DATABASE_URL` khi chạy local.

## 8. Audit bảo mật PR #1 — kết quả chạy lại toàn bộ (2026-12-18)

Bảng ở mục 6 ghi nhận các vòng kiểm chứng trước. Sau vòng audit này, số liệu hiện hành:

| Hạng mục | Lệnh | Kết quả |
|---|---|---|
| Nhất quán tài liệu | `python3 tools/check_docs_consistency.py` | ✅ 1793 kiểm tra xanh |
| Lint | `ruff check backend tests` | ✅ All checks passed |
| Format | `ruff format --check backend tests` | ✅ 68 file đã chuẩn |
| Type check | `python -m mypy` | ✅ 0 lỗi / 40 file |
| Test | `python -m pytest` | ✅ **159 passed, 2 skipped** (skip = test Redis khi không có `REDIS_URL`) |
| Migration DB trắng | `alembic upgrade head` | ✅ `0001 → 0005`, 19 bảng, `forced=18` |
| Migration DB đang có dữ liệu | `upgrade 0004` → seed → `upgrade head` → `downgrade 0004` → `upgrade head` | ✅ dữ liệu giữ nguyên; `forced` 2 → 18 → 2 → 18 |
| Cô lập credential | `docker compose config --format json`, `docker compose exec api/worker env` | ✅ chỉ `migrate` có `MIGRATION_DATABASE_URL`/`APP_MIGRATOR_DB_PASSWORD` |
| Docker build + chạy | `docker compose build` + `docker compose up -d` | ✅ api/worker/db `healthy`, `alembic_version=0005`, `/api/v1/health` 200, đăng ký/đăng nhập/`/me` OK |
| Bandit | `bandit -r backend/app -ll` | ✅ 0 phát hiện (2 `#nosec B105` cho enum, đã giải thích) |
| pip-audit | `pip-audit -r backend/requirements.txt` | ✅ 0 CVE |
| CI | GitHub Actions run [50236751414](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50236751414) trên `683b84d` | ✅ 4/4 job success: Backend `161 passed in 37.86s`, Docs consistency, Security (bandit + pip-audit), Secret scan (gitleaks) |

### 8.1 Lỗi phát hiện trong audit (chi tiết ở `SECURITY_PLAN.md` §17)

| ID | Mức độ | Tóm tắt | Trạng thái |
|---|---|---|---|
| F-1 | Cao (trong container) | `env_file: .env` đưa DSN role owner + mật khẩu mọi role vào `api`/`worker` | ✅ đã sửa |
| F-2 | Trung bình | 16/18 bảng tenant thiếu `FORCE RLS` → `app_migrator` đọc được dữ liệu mọi tenant | ✅ đã sửa (`0005`) |
| F-3 | Trung bình | Test cô lập `app_migrator` là dương tính giả (assert trên bảng rỗng) | ✅ đã sửa |
| F-4 | Thấp | `migrations/env.py` fallback sang `DATABASE_URL` của app | ✅ đã sửa |
| F-5 | Thấp | Không kiểm tra role runtime (chạy nhầm `postgres` thì RLS bị bỏ qua) | ✅ đã sửa |
| F-6 | Thông tin | Hàm policy không schema-qualified (đã chứng minh không khai thác được) | ✅ có test chống tái phát |
| F-7 | Thông tin (chấp nhận) | `app_worker` đọc được dữ liệu mọi tenant theo thiết kế | ✅ đã sửa ở vòng 2 (F-10) |

## 9. Audit bảo mật vòng 2 — identity context & worker (2026-12-18)

Phạm vi: hai rủi ro phải xử lý **trước khi merge** PR #1, cộng kiểm soát role migration.
Chi tiết bằng chứng: `SECURITY_PLAN.md` §18.

| ID | Mức độ | Tóm tắt | Trạng thái |
|---|---|---|---|
| F-9 | **Cao** | Policy tin `app.user_id` → SQL injection mạo danh được user khác | ✅ đã sửa (`0006`, HMAC) |
| F-10 | **Cao** | `app_worker` đọc/ghi được dữ liệu **mọi** tenant | ✅ đã sửa (`0006`, worker context theo tenant) |
| F-11 | Trung bình | Hàm definer (`tenant_member_directory`, `my_workspaces`) dùng danh tính chưa xác minh; nhánh worker là code chết | ✅ đã sửa |
| F-12 | Trung bình | Thuộc tính role/membership chéo chưa ghim, không có test phát hiện | ✅ đã sửa + 10 test |
| F-13 | Thấp | Không phát hiện lệch khoá ký giữa API và database | ✅ đã sửa (guard + test đối chiếu) |
| F-14 | Thông tin (chấp nhận) | `0006` cần credential migration mạnh (superuser/`app_definer`) | ⚠️ chấp nhận, đã cô lập ở service `migrate` |

Kết quả chạy lại toàn bộ sau vòng 2:

| Hạng mục | Lệnh | Kết quả |
|---|---|---|
| Nhất quán tài liệu | `python3 tools/check_docs_consistency.py` | ✅ tất cả kiểm tra xanh |
| Lint / format / type | `ruff check backend tests`, `ruff format --check backend tests`, `python -m mypy` | ✅ 0 lỗi |
| Test | `python -m pytest` | ✅ **232 passed, 2 skipped** (sau vòng xác minh cuối) |

Xác minh bảo mật cuối (2026-12-18) — chi tiết và bảng PASS/FAIL: `SECURITY_VERIFICATION.md`.

| Hạng mục | Cách kiểm | Kết quả |
|---|---|---|
| 2 tenant × 2 user | `tests/isolation/test_final_verification.py` (31 test, credential thật của từng role) | ✅ PASS |
| Đọc/sửa/xoá xuyên tenant (SQL) | `SELECT/UPDATE/DELETE` với context ký của A, mục tiêu tenant B | ✅ 0 dòng; `INSERT` bị `WITH CHECK` chặn |
| API xuyên tenant | `PATCH/DELETE` member của B bằng token A; token `tid` = B | ✅ 404 / 403 `MEMBERSHIP_INACTIVE` |
| Worker scope | `app_worker` không context / ký A / ký A khai B / hết hạn | ✅ 0 dòng ở mọi trường hợp; dữ liệu B còn nguyên |
| Giả mạo chữ ký | 6 biến thể (thiếu, sai khoá, hết hạn, đổi tenant, đổi user, replay) | ✅ 0 dòng, không 500 |
| Xoay khoá | Đổi `app_rls_secret` rồi thử chữ ký cũ/mới | ✅ cũ 0 dòng, mới 1 dòng |
| Role & owner | thuộc tính role, `SET ROLE` 16 tổ hợp, `pg_auth_members`, chủ bảng, `BYPASSRLS` | ✅ không role ứng dụng nào có BYPASSRLS; 16/16 `SET ROLE` bị từ chối |
| Migration | DB trống `0001→0006`; DB có dữ liệu `0005→0006` | ✅ 20 bảng, 19 FORCE RLS, 25 policy; dữ liệu giữ nguyên |
| Secret | gitleaks `--log-opts=--all`, grep pattern, log container, `ls -a /app` | ✅ 13 commit no leaks; 0 hit; image không có `.env` |
| Build + CI | `docker compose build`, `/health/ready`, GitHub Actions run [50270963825](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50270963825) trên `4808c60` | ✅ 4/4 job xanh (`232 passed in 28.29s`), `migrations: 0006` |
| Test cách ly mới | `pytest tests/isolation` | ✅ 80 test (thêm 39 test vòng 2) |
| Migration | `alembic upgrade head` (DB trắng) + `downgrade 0005`/`upgrade head` (DB có dữ liệu) | ✅ `0001 → 0006`, dữ liệu giữ nguyên |
| Bandit / pip-audit / gitleaks | CI job Security + Secret scan | ✅ 0 phát hiện |
| CI | GitHub Actions run [50266303948](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50266303948) trên `812be83` | ✅ 4/4 job success: Backend `201 passed in 26.18s`, Docs consistency, Security, Secret scan |
| Fail-closed | Truy vấn với khoá ký sai | ✅ `verified_user=NULL`, 0 dòng, không 500 |

## 10. Vòng 3 — đóng R-3 + guard FORCE RLS (2026-12-18)

Yêu cầu: xử lý toàn bộ rủi ro còn lại trước khi merge. Chi tiết: `SECURITY_PLAN.md` §20, `SECURITY_VERIFICATION.md` §14.

| # | Việc | Trạng thái | Bằng chứng |
|---|---|---|---|
| 1 | `tenants_self_select/update` đòi membership (`0007`) | ✅ xong | 0 dòng khi context trỏ tenant B; luồng đăng ký/mời vẫn 200/201 |
| 2 | Guard khởi động chống mất FORCE RLS | ✅ xong | `test_startup_guard_refuses_table_without_force_rls` |
| 3 | Công cụ xoay khoá ký | ✅ xong | `tools/rotate_rls_key.py` chạy trên DB test |
| 4 | Chặn tạo object trong `public` bằng role phục vụ | ✅ xong | `test_app_roles_cannot_create_objects_in_public_schema` (3/3 denied) |
| 5 | 6 test mới (37 test trong file xác minh) | ✅ xong | 37/37 PASS |
| 6 | Toàn bộ suite | ✅ xong | **236 passed, 2 skipped** (238 test) |
| 7 | Migration trống + nâng cấp + downgrade | ✅ xong | `0001→0007`; `0006→0007→0006→0007` giữ dữ liệu |
| 8 | Stack thật + live verify | ✅ xong | `/health/ready` → `migrations: 0007`; live 12/12 PASS |
| 9 | CI trên commit vòng 3 | ✅ xong | run [50277127300](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50277127300) `2df7df4`: 4/4 job xanh, `238 passed` |

## 11. Sau merge PR #1 — 5 rủi ro cần theo dõi

PR #1 đã merge vào `main` bằng merge commit `374ffea` (giữ nguyên 4 commit đã review). CI trên `main`: run
[50297816924](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50297816924) — 4/4 xanh.
Staging (stack Docker) đã chạy `alembic upgrade head` qua service `migrate`: `0006 → 0007` OK, schema 20 bảng / 19 FORCE RLS / 25 policy.

Năm rủi ro dưới đây **không chặn merge** nhưng phải xử lý trước khi lên production:

| # | Rủi ro | Mức | Việc cần làm | Khi nào | Trạng thái |
|---|---|---|---|---|---|
| T2-R1 | Lộ `RLS_SIGNING_KEY` → ký được mọi danh tính | Trung bình | Dùng secret manager (không `.env`), xoay khoá bằng `tools/rotate_rls_key.py`, giới hạn quyền đọc secret cho service `migrate` | Trước production | ⬜ theo dõi |
| T2-R2 | `app_migrator` sở hữu 19 bảng nên có thể `NO FORCE RLS` | Trung bình | Guard khởi động đã fail-closed; production cấp credential migrate theo từng lần deploy, không lưu lâu dài | Trước production | ⬜ theo dõi |
| T2-R3 | `requirements.txt` dùng range, chưa có lock file → build không tái lập | Thấp | Thêm `uv.lock`/`pip-compile`, CI cài từ lock | Phase 2 | ⬜ theo dõi |
| T2-R4 | `docker-compose.yml` có mật khẩu dev mặc định (`${APP_DB_PASSWORD:-app_rw_dev_password}`) | Thấp | Production phải override toàn bộ biến, thêm kiểm tra fail-fast khi `APP_ENV=production` | Trước production | ⬜ theo dõi |
| T2-R5 | `alembic downgrade base` xoá bảng (bản chất migration tạo schema) | Thấp | Production chỉ rollback từng revision, có backup + diễn tập | Trước production | ⬜ theo dõi |

## 12. Vòng 4 — Frontend SPA + hardening runtime (2026-12-18)

### 12.1 Frontend (Phase 4) — đã dựng và kiểm chứng trên trình duyệt

React 18 + TypeScript + Vite 5 + Tailwind, giao diện tiếng Việt, dưới `frontend/`:

| Trang | Đường dẫn | Trạng thái |
|---|---|---|
| Đăng ký / Đăng nhập | `/register`, `/login` | ✅ chạy thật với API |
| Tổng quan (dashboard) | `/` | ✅ thống kê + cảnh báo mock |
| Video Analysis Studio | `/studio` | ✅ tạo phân tích, chế độ/dữ liệu, chọn agent |
| Chi tiết phân tích | `/analyses/:id` | ✅ tự cập nhật tiến trình, 10/10 agent, bằng chứng |
| Report Center + báo cáo | `/reports`, `/reports/:id` | ✅ render markdown, watermark MOCK, tải file |
| Lịch sử phân tích | `/history` | ✅ lọc theo trạng thái |
| Agent Center | `/agents` | ✅ danh mục 10 agent |

Kiểm chứng bằng trình duyệt thật (host `work-1-…all-hands.dev`): đăng ký → dashboard → tạo phân tích → chi tiết 10/10 agent → báo cáo 6.474 ký tự có watermark mock.
Lệnh dev: `VITE_ALLOWED_HOSTS=<host> npm run dev -- --host 0.0.0.0 --port 12000` (Vite 5.4 chặn host lạ; biến này thêm host được phép, mặc định chỉ localhost).

### 12.2 Lỗi runtime phát hiện khi chạy bằng Docker (không lộ ra trong test)

| # | Lỗi | Nguyên nhân | Cách sửa |
|---|---|---|---|
| B1 | Báo cáo trả `markdown` rỗng dù `status=ready` | `worker` ghi file vào `/app/var/storage` của container worker, `api` đọc filesystem của chính nó | Thêm volume `storage` dùng chung cho `api` + `worker`; `Dockerfile` tạo `/app/var/storage` thuộc `appuser` để volume mới có đúng quyền |
| B2 | Lỗi storage bị nuốt im lặng | `except StorageError: markdown = ""` | Trả `503 STORAGE_UNAVAILABLE` (mã lỗi mới, ghi ở `API_SPECIFICATION.md` §1.3 + §3.8b) |
| B3 | Job thử lại đâm `uq_agent_runs_analysis_step_attempt` | `_start_run` luôn đánh `attempt` từ 1 sau khi job lỗi | `attempt = max(attempt, max(attempt đã có) + 1)` → chạy lại nối tiếp, không trùng |
| B4 | Worker crash-loop, job kẹt `queued` | `mark_failed` chạy trên session đã hỏng (`PendingRollbackError`), claim bị rollback nên `attempts` không tăng | `process_tenant` tách 3 transaction (claim / xử lý / ghi lỗi), `mark_failed(db, job_id, …)` đọc lại job theo id; handler ghi `analysis.status=failed` và commit trước khi raise |

Bằng chứng: `/health` → `migrations: 0007`; phân tích mock qua API container: `10/10 agent`, `confidence 0.477`, báo cáo 6.474 ký tự, watermark `mock`; test mới `test_missing_report_file_returns_503_not_empty_markdown`, `test_rerun_after_failure_continues_attempt_numbering`, `test_handler_exception_keeps_worker_alive_and_job_retryable`.

### 12.3 Kiểm thử

- `pytest`: **285 test — 283 pass, 2 skip, 0 fail, 0 error**
- `mypy`: Success, 58 file nguồn
- `ruff`: sạch (`app` + `tests`)
- `tools/check_docs_consistency.py`: **2.125 kiểm tra, tất cả nhất quán**
- `tsc --noEmit` + `npm run build`: OK

### 12.4 Rủi ro mới cần theo dõi (bổ sung cho §11)

| # | Rủi ro | Mức | Việc cần làm | Khi nào | Trạng thái |
|---|---|---|---|---|---|
| T4-R1 | Storage local dùng volume chung: chạy nhiều bản API/worker trên nhiều máy sẽ không thấy file của nhau | Trung bình | Chuyển `STORAGE_BACKEND=s3` (MinIO/Backblaze free tier) trước khi scale ngang | Phase 5 | ⬜ theo dõi |
| T4-R2 | Báo cáo nằm ngoài DB nên backup DB không đủ để khôi phục | Trung bình | Backup volume storage cùng lịch DB, hoặc dùng S3 có versioning | Trước production | ⬜ theo dõi |
| T4-R3 | Job thử lại chạy lại toàn bộ pipeline, tốn token/quota nếu agent đã xong trước đó | Trung bình | Ghi checkpoint theo step và bỏ qua step đã `succeeded` khi resume | Phase 5 | ✅ xử lý ở §13.1 |
| T4-R4 | `analysis` chỉ chuyển `failed` khi handler bắt được exception; lỗi ở tầng process (OOM/kill) vẫn để trạng thái `running` | Thấp | Thêm sweeper dọn analysis `running` quá `ANALYSIS_STALE_MINUTES` | Phase 5 | ✅ xử lý ở §13.2 |
| T4-R5 | Dev server Vite phải khai báo `VITE_ALLOWED_HOSTS` mới truy cập được qua proxy; quên biến sẽ thấy trang "Blocked request" | Thấp | Ghi vào README frontend + script `npm run dev:host` | Ngay | ⬜ theo dõi |

## 13. Vòng 5 — T4-R3 checkpoint resume + T4-R4 sweeper (2026-12-18)

### 13.1 T4-R3 — dùng lại checkpoint khi job thử lại

Vấn đề: job `analysis.run` lỗi giữa đường thì lần thử lại chạy lại **toàn bộ** pipeline, gọi lại LLM cho
những agent đã xong (tốn token/quota, artifact có nguy cơ trùng).

Cách xử lý:

| Thành phần | Thay đổi |
|---|---|
| `agent_runs.resumed` (migration `0008`) | Cột `boolean NOT NULL DEFAULT false`; index `idx_agent_runs_step_status (analysis_id, step_no, status)` |
| `MasterDirector._reuse_completed_step` | Trước khi chạy một bước: tìm `agent_runs` của chính analysis đó đã `succeeded` + có `agent_artifacts`; nếu có thì tạo `agent_runs` mới với `resumed=true`, `tokens=0`, `duration_ms=0` và trả `StepResult` từ payload artifact — **không gọi gateway** |
| `MasterDirector._next_attempt` | Tách riêng để cả đường chạy mới và đường resume đều đánh số attempt nối tiếp (không vi phạm `uq_agent_runs_analysis_step_attempt`) |
| API `AgentRunOut` | Thêm `resumed`; UI hiển thị nhãn "Dùng lại checkpoint" |

Bằng chứng (test thật, DB thật, không mock kết quả): `tests/integration/test_director_resilience.py::test_rerun_resumes_succeeded_steps_without_calling_llm`
— lần chạy 1 lỗi ở `retention_analyst`; lần chạy 2: các agent đã thành công **không được tạo gateway**
(`key not in second_gateways`), `retention_analyst` gọi đúng 1 lần, `resumed` đúng bằng tập `agents_succeeded`
của lần 1, artifact vẫn đúng 10 và không trùng, trạng thái cuối `completed`, `partial=false`.

### 13.2 T4-R4 — sweeper dọn analysis/job kẹt

Vấn đề: worker chỉ biết tenant có job đến hạn (`worker_tenant_ids_with_jobs()`). Nếu process bị OOM/kill,
job ở `running` và analysis ở `running` → không còn job `queued` → **không bao giờ** được dọn, UI treo mãi.

Cách xử lý:

| Thành phần | Thay đổi |
|---|---|
| Migration `0008` | Hàm `worker_tenant_ids_with_stale_work(cutoff)` (`SECURITY DEFINER`, chủ `app_definer`, `EXECUTE` cho `app_worker`) trả tenant có analysis `planning/running/synthesizing` với `updated_at < cutoff` hoặc job `running` với `locked_at < cutoff` |
| Migration `0009` | `GRANT SELECT ON analyses TO app_definer` — phát hiện khi chạy thật: hàm lỗi `permission denied for table analyses` vì `app_definer` chưa có quyền bảng này. Hàm chỉ trả `tenant_id` |
| `services/analyses.sweep_stale_analyses` | Trong tenant context: analysis quá hạn → `failed` + `error_code=ANALYSIS_STALE` + `finished_at`; job `running` quá hạn → `failed` + `last_error` + nhả `locked_at` |
| `worker.run_once` | Hợp tenant có job đến hạn và tenant có việc kẹt; dọn trước rồi mới nhận job |
| `ANALYSIS_STALE_MINUTES` (mặc định 30, `0` = tắt) | Ngưỡng cấu hình, ghi ở `.env.example` + `SECURITY_PLAN.md` |

Bằng chứng (`tests/integration/test_stale_sweeper.py`, DB thật):
- `test_sweeper_fails_stale_analysis_and_orphan_job`: analysis + job bị đẩy về 3 giờ trước → `run_once()` dọn cả hai; API trả `status=failed`, `error_code=ANALYSIS_STALE`.
- `test_sweeper_leaves_fresh_running_analysis_alone`: việc đang chạy thật **không** bị đánh hỏng.
- `test_worker_sees_only_tenant_ids_from_definer_function`: worker đọc trực tiếp `analyses` được **0 hàng** (RLS), nhưng hàm definer vẫn trả `tenant_id`.

### 13.3 Kiểm thử và chất lượng (vòng 5)

- `pytest`: **289 test — 287 pass, 2 skip, 0 fail** (thêm 4 test: 1 resume + 3 sweeper)
- `mypy`: sạch · `ruff check` + `ruff format --check`: sạch · `bandit -ll`: 0 issue
- `tools/check_docs_consistency.py`: **2.156 kiểm tra, tất cả nhất quán**
- `tsc --noEmit` + `npm run build`: OK
- Staging: `/health/ready` → `migrations: 0008` trước `0009`; sau `0009` worker chạy bình thường

## 14. Vòng 6 — Phase 5: kho S3 thật, khoá phụ thuộc, phục hồi sau sự cố (2026-12-18)

### 14.1 Việc đã làm

| Hạng mục | Thay đổi | File |
|---|---|---|
| S3 backend thật | `boto3` client có credential riêng, retry 3, timeout cấu hình, `signature_version=s3v4` | `backend/app/services/storage.py` |
| Ranh giới tenant | `_check_key` từ chối key ngoài `tenants/` (kể cả `../`) | `backend/app/services/storage.py` |
| Mã hoá khi lưu | `STORAGE_S3_SSE` (mặc định `AES256`) gửi `ServerSideEncryption` mỗi lần `put_object` | `backend/app/services/storage.py` |
| Lỗi hạ tầng không giả làm "mất báo cáo" | `exists()` chỉ `False` khi 404; lỗi khác → `StorageError` → API `503 STORAGE_UNAVAILABLE` | `backend/app/services/storage.py`, router `GET /analyses/{id}/report` |
| `list()` cho backup | Thêm vào Protocol + local + S3 (paginator) | `backend/app/services/storage.py` |
| Backup/restore có kiểm toàn vẹn | `manifest.json` + SHA-256, restore từ chối backup thiếu/hỏng | `backend/app/services/storage_backup.py` |
| CLI vận hành | `tools/backup_storage.py`, `tools/restore_storage.py` | `tools/` |
| Khoá phụ thuộc | `requirements.lock`, `requirements-dev.lock` (uv, Python 3.12); Dockerfile + CI cài từ lock | `backend/*.lock`, `backend/Dockerfile`, `.github/workflows/ci.yml` |
| CI kiểm lock | Bước `Verify lock files are in sync` (compile lại + diff) | `.github/workflows/ci.yml` |
| S3 thật trong CI | Service `s3mock` + `TEST_S3_*` → 3 test S3 chạy thật, không skip | `.github/workflows/ci.yml` |
| Dev S3 | Service `s3mock` trong profile `s3` | `docker-compose.yml` |

### 14.2 Bằng chứng thực thi (chạy thật)

| Kịch bản | Kết quả |
|---|---|
| `pytest` (PostgreSQL 16 + S3 thật) | **297 test: 295 passed, 2 skipped** (2 test Redis cần Redis) |
| Phục hồi sau mất sạch storage | worker thật sinh báo cáo → backup → xoá file → API `503 STORAGE_UNAVAILABLE` → restore → API trả lại **đúng** Markdown gốc |
| S3 roundtrip + SSE | 3 test pass với S3 thật: save/read/list/delete, `head_object` trả `ServerSideEncryption=AES256` |
| Backup/restore qua S3 | 3 object → backup → xoá hết → `restored: 3, ok: true`, nội dung đọc lại đúng |
| Stack Docker + S3 | Đổi `STORAGE_BACKEND=s3` (endpoint `s3mock:9090`) → analysis `completed`, báo cáo đọc từ bucket: `tenants/<tenant>/reports/<analysis>.md`, `sse=AES256`; API **không** trả `storage_path` ra ngoài |
| Lỗi cấu hình được báo thật | Khi image cũ chưa có boto3: job `failed` với `StorageError: Cần cài boto3...`, retry 2 lần và **resume** các bước đã xong (`director.step_resumed`) — không âm thầm bỏ qua |
| Quay lại local backend | `STORAGE_BACKEND=local` → báo cáo 6.466 ký tự, file nằm ở `var/storage/tenants/...` |
| CLI trên volume Docker | `tools/backup_storage.py` đọc volume `byvia_storage` → 2 object `ok: true`; `tools/restore_storage.py` → `restored: 2` |
| Chặn "backup rỗng" | Trỏ sai `STORAGE_LOCAL_DIR` → CLI exit 2 + thông điệp chỉ biến cần kiểm tra (test `test_backup_refuses_empty_storage`) |
| CI | run [50354798827](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50354798827): **297 passed, 0 skipped** (S3 test chạy thật với service `s3mock`, Redis test chạy thật) — 4/4 job xanh |

### 14.3 Rủi ro còn lại

| ID | Rủi ro | Mức | Hành động |
|---|---|---|---|
| P5-R1 | ~~Backup kéo về đĩa local, chưa đẩy sang nơi khác~~ → **đã đóng ở vòng 7** (§15) | — | — |
| P5-R2 | Bucket chưa bật versioning/lifecycle | Trung bình | Bật khi tạo bucket thật (IaC) |
| P5-R3 | SSE-S3 (khoá do backend quản lý), chưa SSE-KMS/CMK | Thấp | Cân nhắc khi khách yêu cầu |
| P5-R4 | Backup chưa diễn tập định kỳ | Thấp | Đưa vào checklist vận hành tháng |
| P5-R5 | ~~`/health/ready` chưa kiểm tra bucket tồn tại~~ → **đã đóng ở vòng 7** (§15) | — | — |

## 15. Vòng 7 — Backup tự động ra đích ngoài + readiness kiểm storage (2026-12-18)

Đóng hai rủi ro P5-R1 và P5-R5 của vòng 6. Nguyên tắc giữ nguyên: **không mock** — mọi kiểm
chứng dùng PostgreSQL thật, S3 thật (S3Mock), socket SMTP thật, container thật.

### 15.1 Việc đã làm

| Hạng mục | Thay đổi | File |
|---|---|---|
| Đích ngoài máy chính | `file:///path` (ổ gắn ngoài, NFS) hoặc `s3://bucket/prefix` (tài khoản/bucket khác), có credential riêng + SSE | `backend/app/services/backup_destination.py` |
| Scheduler backup | Advisory lock Postgres (một lượt chạy tại một thời điểm), log `backup.ok`/`backup.failed`, ghi `last_status.json`, retention theo ngày, cảnh báo khi lỗi | `backend/app/services/backup_runner.py` |
| Entrypoint service | `python -m app.backup_worker` (chạy thường trực) hoặc `--once` (cron ngoài); `BACKUP_ENABLED=false` thì container ngồi im, không restart loop | `backend/app/backup_worker.py` |
| Service compose | `docker compose --profile backup up -d backup` — đọc chung volume `storage`, ghi volume `backups`, mount `./backups-offsite` vào `/backup` | `docker-compose.yml` |
| Quyền ghi thư mục backup | Image tạo `/app/var/backups` thuộc `appuser` để volume mới không bị root sở hữu | `backend/Dockerfile` |
| Cảnh báo thất bại | `SMTPSender` thật (starttls/ssl/none, timeout, `EmailMessage` UTF-8); `EMAIL_BACKEND=console` chỉ để dev; production **từ chối** `SMTP_SECURITY=none` | `backend/app/services/email.py`, `backend/app/core/config.py` |
| Readiness kiểm storage | `GET /health/ready` trả `storage` + `storage_detail`; probe `head_bucket` (S3) hoặc tạo/ghi thử thư mục (local), cache TTL `STORAGE_HEALTH_CACHE_SECONDS` | `backend/app/services/storage.py`, `backend/app/api/v1/health.py`, `backend/app/schemas/common.py` |
| Lỗi bucket rõ nghĩa | `NoSuchBucket` → "bucket … chưa tồn tại"; AccessDenied/403 → "không có quyền", không gộp thành "mất báo cáo" | `backend/app/services/storage.py`, `backend/app/services/backup_destination.py` |
| Sửa lỗi log bị câm | `fileConfig` của Alembic mặc định tắt mọi logger đã tạo trước đó (test/service migrate làm câm `app.*`) → `disable_existing_loggers=False` | `backend/migrations/env.py` |
| Cấu hình | `BACKUP_*`, `SMTP_*`, `STORAGE_HEALTH_CACHE_SECONDS` khai báo đầy đủ trong `.env.example` + bảng biến môi trường | `.env.example`, `SECURITY_PLAN.md` |

### 15.2 Bằng chứng thực thi (chạy thật)

| Kịch bản | Kết quả |
|---|---|
| `pytest` đầy đủ (PostgreSQL 16 + S3Mock) | **313 passed, 2 skipped** (2 test Redis cần Redis) — tăng 16 test so với vòng 6 |
| Readiness khi storage hỏng | Local dir bị chặn → `503` với `storage: error` + `storage_detail`; sửa xong → `200` |
| Readiness với bucket thiếu (S3 thật) | `storage_health` trả `False` + tên bucket + "chưa tồn tại"; tạo bucket → `True`; trong TTL vẫn dùng cache, `use_cache=False` thấy ngay |
| Backup ra thư mục ngoài (container thật) | `--once` với `BACKUP_DESTINATION=file:///backup` → `ok`, `manifest.json` + 2 object, 15.557 byte trên host |
| Restore từ bản ngoài | `tools/restore_storage.py --verify-only` → `ok: true`; restore vào thư mục mới → `restored: 2`, **SHA-256 khớp manifest** |
| Backup lên S3 thật | `s3://byvia-test/byvia-backups` → `ok`, object có `ServerSideEncryption=AES256` |
| Bucket backup không tồn tại | `failed` + `bucket backup 'byvia-missing-bucket' chưa tồn tại — tạo bucket hoặc kiểm tra BACKUP_DESTINATION` + email cảnh báo |
| Cảnh báo thất bại | Handler log `app.email` nhận `email.console`; test SMTP thật nhận đúng `From`/`To`/`Subject` (MIME decode) và nội dung UTF-8 |
| Retention | Tạo run 2025-01-01 trong đích → lượt backup kế tiếp **xoá** (`PRUNED`), giữ run trong hạn |
| Chống chạy chồng | Giữ advisory lock ở connection khác → lượt backup trả `skipped`, không tạo thư mục run |
| Scheduler thường trực | Container `backup` log `backup.scheduler_started` → chạy ngay lượt đầu → `backup.ok` |
| Disabled | `BACKUP_ENABLED=false` → log `backup.disabled`, container **không** thoát (tránh restart loop) |
| `bandit` (backend/app) + `pip-audit` | 0 issue; 0 lỗ hổng đã biết |
| `ruff`, `ruff format --check`, `mypy` | Sạch (62 file) |
| Tài liệu | `tools/check_docs_consistency.py`: **2.356 kiểm tra, 0 lỗi** |
| CI | run [50360422654](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50360422654) trên commit `0709aed`: **315 passed, 0 skipped** (S3 + Redis chạy thật) — 4/4 job xanh |

### 15.3 Rủi ro còn lại

| ID | Rủi ro | Mức | Hành động |
|---|---|---|---|
| P5-R2 | Bucket chưa bật versioning/lifecycle | Trung bình | Bật khi tạo bucket thật (IaC) |
| P5-R3 | SSE-S3 (khoá backend quản lý), chưa SSE-KMS/CMK | Thấp | Cân nhắc khi khách yêu cầu |
| P5-R4 | Chưa có lịch diễn tập restore định kỳ tự động | Thấp | Đưa `tools/restore_storage.py --verify-only` vào cron tháng |
| P5-R6 | Scheduler chạy trong process riêng, chưa có metric Prometheus cho tuổi bản backup | Thấp | Thêm metric + alert "backup cuối > 2×interval" khi có Prometheus |
| P5-R7 | Email cảnh báo phụ thuộc SMTP của khách; chưa có kênh thứ hai (webhook) | Thấp | Thêm webhook khi khách có Slack/Telegram |
| P5-R8 | Thư mục `./backups-offsite` phải do quản trị viên tạo và `chown 10001:10001` | Thấp | Ghi trong README + kiểm tra khi triển khai |
| R-8 | Chạy `pytest` đặt lại mật khẩu role DB dev | Thấp | `sudo python3 tools/repair_dev_credentials.py` sau khi chạy test (đã ghi trong README/AGENTS) |

### 15.4 Việc tiếp theo (chờ xác nhận)

1. Phase 7: quan sát (metrics, alert tuổi backup), IaC cho bucket (versioning + lifecycle).
2. Phase 6: hoàn thiện UI Report Center/Agent Center nếu còn thiếu so với đặc tả.
3. Mở bán: checklist vận hành gồm diễn tập restore, xoay khoá, kiểm tra readiness 3 tầng.

## 16. Kiểm thử vận hành (checklist trước Phase 7) — 2026-12-18

### 16.1 Phạm vi

| Nhóm | Hạng mục | Công cụ |
|---|---|---|
| Backup & Restore | BK-0…BK-5: seed dữ liệu, backup ra đích ngoài, SHA-256, restore DEV, retention, S3 + SSE | `tools/ops_drill.py` |
| Security | SEC-1…SEC-6: quyền `.env`, quét secret trong log, xoay `SECRET_KEY`, mật khẩu DB, `RLS_SIGNING_KEY`, khoá OAuth | `tools/ops_drill.py` + `tests/integration/test_key_rotation.py` |
| Readiness | RDY-1…RDY-4: 3 tầng khoẻ, DB dừng, bucket thiếu, storage không truy cập được | `tools/ops_drill.py` + `tests/integration/test_health.py` |
| Failure recovery | FR-1…FR-4: worker dừng/khởi động lại, storage lỗi khi đọc báo cáo, log + email cảnh báo (SMTP thật) | `tools/ops_drill.py` |

### 16.2 Kết quả

| Hạng mục | Trạng thái |
|---|---|
| 20/20 hạng mục của `ops_drill` | **PASS** |
| `tests/integration/test_key_rotation.py` (7 test) | PASS |
| `tests/integration/test_health.py` (6 test, có 2 test mới cho DB down) | PASS |
| Toàn bộ test suite (local, không có S3/Redis) | 314 passed, 10 skipped |
| Toàn bộ test suite trên CI (Postgres + Redis + S3Mock) | **326 passed**, 4/4 job xanh (run `50410554952`) |
| `ruff check backend tests` / `ruff format --check backend tests` / `mypy` | Sạch (62 file) |

Biên bản đầy đủ (bảng PASS/FAIL + bằng chứng từng mục): `OPERATIONS_CHECKLIST.md`.

### 16.3 Lỗi phát hiện và đã sửa

| # | Lỗi | Mức | Khắc phục |
|---|---|---|---|
| OPS-1 | `/health/ready` trả `500` khi DB dừng (phải `503`) | Cao | `health.py` bọc kiểm tra DB, trả `503 database=error` + `database_detail`; thêm test hồi quy |
| OPS-2 | Xoay `OAUTH_TOKEN_ENC_KEY` làm mất token đã lưu (chỉ 1 khoá) | Cao | Keyring `OAUTH_TOKEN_ENC_KEYS` + giải mã theo `oauth_connections.token_key_id`; 7 test với DB thật |
| OPS-3 | `ops_drill` treo khi `docker compose run` trong script | Trung bình | Thêm `-T --no-deps`, `stdin=DEVNULL` |
| OPS-4 | Container API phụ không lên với `docker run` trần | Trung bình | Dùng `docker compose run -d --no-deps` để kế thừa env |
| OPS-5 | Email cảnh báo không tới SMTP trên host | Trung bình | Dùng gateway của docker network thay `--add-host` |
| OPS-6 | Xoay khoá RLS chưa đồng bộ DB → API im lặng trả rỗng | Trung bình | Runbook §2.3 + test fail-closed; đề xuất cảnh báo bất thường ở Phase 7 |
| OPS-7 | Bước `Verify lock files are in sync` đỏ dù không sửa gì (PyPI ra boto3/starlette mới) | Cao | Thêm `LOCK_CUTOFF` + `--exclude-newer` + `--upgrade`, pin `uv==0.14.0`; regenerate lock |
| OPS-8 | Commit làm hỏng indent YAML → GitHub tạo run không có job nào | Cao | Sửa YAML + `tests/unit/test_ci_workflow.py` parse mọi workflow và kiểm tra bước verify lock |

### 16.4 Việc tiếp theo

1. Phase 7: metrics tuổi backup, cảnh báo đa kênh, IaC bucket (versioning + lifecycle).
2. Đưa `ops_drill.py` vào lịch chạy định kỳ trên staging.
3. Phase 6: rà soát UI Report Center/Agent Center so với đặc tả.

## 17. Vòng 8 — hardening trước Phase 7: metrics, cảnh báo, drill, bảo trì, xoay khoá (2026-12-19)

### 17.1 Việc đã làm

| Hạng mục | File chính |
|---|---|
| Metrics Prometheus (backup, drill, alert, request) | `backend/app/api/v1/routers/metrics.py`, `backend/app/services/ops_metrics.py` |
| Cảnh báo đa kênh (console/email/webhook/Slack) + cooldown trong DB | `backend/app/services/alerting.py`, bảng `alert_deliveries` |
| Diễn tập restore tự động | `backend/app/restore_drill_worker.py`, bảng `restore_drills` |
| Cửa sổ bảo trì + gate 503 | `backend/app/services/maintenance.py`, middleware trong `backend/app/main.py` |
| Ops admin API | `backend/app/api/v1/routers/ops.py` |
| Xoay `RLS_SIGNING_KEY` hai khoá | `backend/migrations/versions/0011_rls_dual_key.py`, `tools/rls_rotate.py` |
| Versioning + lifecycle bucket | `tools/storage_policy.py` |
| Sửa quyền bảng vận hành | `backend/migrations/versions/0012_ops_table_ownership.py` |

### 17.2 Bằng chứng thực thi (chạy thật, không mock)

| Kiểm chứng | Kết quả đo được |
|---|---|
| `tools/ops_drill.py` toàn bộ | **20 PASS / 0 FAIL** (BK-0…5, SEC-1…6, RDY-1…4, FR-1…4) |
| `tools/storage_policy.py apply` + `verify` trên S3Mock | 8 PASS / 0 FAIL, khôi phục phiên bản cũ theo `VersionId` |
| `tools/rls_rotate.py plan` / `verify` / `prepare` ngoài cửa sổ | fingerprint khớp; cả 2 khoá hợp lệ; `prepare` bị từ chối và **không** đổi khoá |
| Cổng bảo trì qua HTTP thật | bật cờ → `503 MAINTENANCE_MODE` + `Retry-After: 300`; `/health/ready` 503; `/metrics` 200; tắt → 200 |
| `/metrics` | `byvia_backup_runs_total{status="failed"} 3`, `byvia_backup_age_seconds 520.28`, `byvia_backup_stale 0`, `byvia_restore_drill_last_objects_verified 2` |
| Toàn bộ test suite với S3Mock thật | **400 passed, 2 skipped** (2 test cần Redis, không có trong compose local; CI có Redis) |
| `ruff check backend tests tools` / `ruff format --check` | Sạch (133 file) |
| `tools/check_docs_consistency.py` | 2736 kiểm tra PASS, có so catalog bảng với ORM |

### 17.3 Lỗi phát hiện và đã sửa

| # | Lỗi | Mức | Khắc phục |
|---|---|---|---|
| H-1 | Bảng vận hành của `0010` thuộc `postgres` (superuser) → test cấm `BYPASSRLS`/ownership đỏ | Cao | `0012_ops_table_ownership` + test hồi quy |
| H-2 | Cache cờ bảo trì nằm trong `main.py` (10 giây) nên bật cờ qua API vẫn cho request đi qua | Cao | Cache trong `services/maintenance.py` + `invalidate_cache()`; test "bật cờ chặn ngay" |
| H-3 | Header chữ ký webhook sai tên `X-BYYA-Signature-256` | Trung bình | `X-BYVIA-Signature-256` ở code, test, `.env.example`, `SECURITY_PLAN.md` |
| H-4 | Drill FR-4 FAIL vì cooldown chặn lượt cảnh báo thứ hai (FR-3 dùng cùng key) | Trung bình | Drill đặt `ALERT_COOLDOWN_MINUTES=0`; cooldown giữ kiểm chứng riêng |
| H-5 | `.env.example` thiếu 17 biến mới | Trung bình | Bổ sung + cập nhật bảng biến `SECURITY_PLAN.md` |
| H-6 | Tài liệu thiếu 4 bảng vận hành và 3 endpoint | Trung bình | `DATABASE_SCHEMA.md` 22 bảng, `API_SPECIFICATION.md` 51 endpoint, thêm kiểm tra catalog ↔ ORM |

### 17.4 Việc tiếp theo

1. Chạy `ops_drill.py` định kỳ trên staging (chưa có lịch tự động).
2. IaC cho bucket production thay vì chạy `tools/storage_policy.py` bằng tay.
3. Kiểm thử tải cho `/health/ready` và `/metrics`.

## 18. Phase 7 — Milestone 1: Observability (Prometheus + Alertmanager + Grafana) — 2026-12-19

### 18.1 Việc đã làm

| Hạng mục | File chính |
|---|---|
| Metric HTTP trong tiến trình (counter + histogram, chặn cardinality) | `backend/app/services/request_metrics.py`, middleware trong `backend/app/main.py` |
| Metric probe DB/storage, tổng luỹ kế backup/drill, tài nguyên tiến trình | `backend/app/services/metrics.py` |
| Stack Prometheus + Alertmanager + Grafana (profile `obs`, OSS) | `docker-compose.yml`, `infra/observability/` |
| 14 luật cảnh báo hạ tầng | `infra/observability/prometheus/rules/byvia.yml` |
| Dashboard 28 panel, provision tự động | `infra/observability/grafana/dashboards/byvia-overview.json` |
| Runbook giám sát | `OPERATIONS_CHECKLIST.md` §8, `infra/observability/README.md` |
| Test | `tests/unit/test_request_metrics.py` (7), `tests/integration/test_metrics_endpoint.py` (+4) |

### 18.2 Bằng chứng thực thi (stack thật, không mock)

| Kiểm chứng | Kết quả đo được |
|---|---|
| `docker compose --profile obs up -d` | `prometheus`, `alertmanager`, `grafana` Up; Prometheus `/-/ready` = "Prometheus Server is Ready." |
| Prometheus targets | `byvia-api up`, `prometheus up` |
| Luật cảnh báo nạp | 5 nhóm, **14 luật**, health `ok` toàn bộ |
| Grafana provisioning | datasource `Prometheus` uid `byvia-prometheus`; dashboard `BYVIA — Vận hành tổng quan` 28 panel (API `/api/dashboards/uid/byvia-overview`) |
| Metric mới trên `/metrics` | `byvia_db_up 1`, `byvia_storage_up 1`, `byvia_metrics_db_error 0`, `byvia_process_uptime_seconds`, `byvia_http_requests_total{method="GET",route="/health",status="200"}` |
| Đối chiếu dashboard ↔ metric | 21 metric dùng trong dashboard, tất cả có trong `/metrics` |
| **DB chết thật** (`docker stop byvia-db-1`) | `/metrics` vẫn **200** với `byvia_db_up 0`, `byvia_metrics_db_error 1`; không bịa `byvia_backup_age_seconds` |
| Cảnh báo bắn thật (DB tắt 2m50s) | Prometheus: `firing ByviaDatabaseDown critical` (activeAt `04:21:31Z`); Alertmanager `/api/v2/alerts`: `active ByviaDatabaseDown critical` (count 1) |
| Luật tỉ lệ lỗi ăn dữ liệu thật | `sum(rate(byvia_http_requests_total{status=~"5.."}[10m])) / total` = **0.0514** → `ByviaApiHighErrorRate` `pending` đúng như thiết kế |
| Hồi phục | `docker start byvia-db-1` + `tools/repair_dev_credentials.py` → `/health/ready` 200, `byvia_db_up 1`, `ByviaDatabaseDown` về `inactive` |
| Truy vấn qua Grafana (không chỉ Prometheus) | `POST /api/ds/query` với datasource `byvia-prometheus`, `byvia_db_up` → `1` |
| Cardinality histogram | 3 series `byvia_http_requests_total`, 24 series `byvia_http_request_duration_seconds_bucket` (8 bucket × 3 nhóm nhãn) |
| Test toàn bộ với S3 thật | **411 passed, 2 skipped** (2 test cần Redis), exit 0 |
| `mypy app` / `ruff check` / `ruff format --check` | 72 file mypy sạch; ruff sạch; 135 file format chuẩn |
| `tools/check_docs_consistency.py` | **2876 kiểm tra PASS** |
| CI GitHub Actions (run `50443698333`, `workflow_dispatch` trên nhánh `phase-7-operational-excellence`) | **4/4 job success**: Docs consistency, Security (bandit + pip-audit), Secret scan (gitleaks), Backend (lint + tests) |

### 18.3 Giới hạn đã biết (ghi rõ để không hiểu sai số liệu)

| Giới hạn | Ảnh hưởng | Cách xử lý |
|---|---|---|
| Counter/histogram HTTP nằm trong tiến trình API | Chỉ đúng khi API chạy 1 uvicorn worker (compose hiện tại) | Tăng worker thì chuyển `prometheus_client` multiprocess hoặc scrape từng worker |
| Prometheus giữ 15 ngày | Không có lịch sử dài hạn | Tăng `--storage.tsdb.retention.time` hoặc remote storage |
| Alertmanager receiver mặc định rỗng | Không gửi ra ngoài khi chưa cấu hình | Render từ `.env` bằng `tools/render_alertmanager_config.py` (đã kiểm chứng gửi thật, xem §19) |
| Cảnh báo DB down làm mất series backup/drill | Alert backup tự `inactive` khi DB chết | Đã có `ByviaDatabaseDown` làm cảnh báo gốc; cố ý không ghi 0 giả |
| Port Prometheus 9091 | 9090 trên host đã dùng cho `s3mock` | Đổi mapping nếu môi trường khác |
| Chạy test suite trên cluster dev đổi mật khẩu role DB | API/worker dev mất kết nối (`password authentication failed`) | Chạy `sudo .venv/bin/python tools/repair_dev_credentials.py` rồi `docker compose restart api worker`; đã có trong `OPERATIONS_CHECKLIST.md` §8.5 |

### 18.4 Việc tiếp theo (Milestone 2–4)

1. IaC cho bucket production (Terraform/OpenTofu) + drift check so với `tools/storage_policy.py`.
2. Lịch chạy `tools/ops_drill.py` tự động trên staging và lưu kết quả.
3. Kiểm thử tải `/health/ready`, `/metrics`; đo latency/throughput/tài nguyên; mô phỏng DB/storage sự cố.
4. Nối receiver thật cho Alertmanager (webhook/email) và kiểm chứng nhận được cảnh báo ngoài Prometheus.

## 19. Phase 7 — Milestone 1 vòng 2: hoàn thiện observability (2026-12-19)

Phạm vi: quản lý git an toàn, nối kênh nhận cảnh báo, kiểm chứng sự cố storage, chặn cấu hình
metric sai, kiểm tra retention, kiểm thử lại toàn bộ.

### 19.1 Kết quả phân loại

| Hạng mục | Kết quả | Bằng chứng |
|---|---|---|
| Trạng thái git của nhánh Phase 7 | **PASS** | `merge-base origin/main phase-7-operational-excellence` = `374ffea` (đúng đầu `main`); nhánh đi trước `main` 15 commit; 2 commit Phase 7 riêng (`433c7d7`, `edb8822`) |
| PR #2 giữ nguyên | **PASS** | `gh pr view 2`: `state=OPEN`, `head=phase-4-frontend-runtime-hardening`, `base=main`, `MERGEABLE`; không fast-forward, không rebase, không merge |
| Alertmanager có kênh nhận cấu hình được | **PASS** | `tools/render_alertmanager_config.py` render từ `.env`, file `0600` + gitignore; `amtool check-config` → `1 receivers` |
| Gửi cảnh báo thật tới kênh nhận | **PASS** | Sink cục bộ nhận webhook `firing` + `resolved` cho `ByviaBackupStale`, `firing` + `resolved` cho `ByviaStorageDown` |
| Cảnh báo khi DB sự cố | **PASS** | `ByviaDatabaseDown` `firing` (05:21:31Z), `/metrics` 200 với `byvia_db_up 0` |
| Cảnh báo khi storage sự cố | **PASS** | Dừng `s3mock` → `byvia_storage_up 0`, `/health/ready` 503, `ByviaStorageDown` `firing` (05:21:31Z), Alertmanager `active`; hồi phục → `inactive` + webhook `resolved` |
| Chặn cấu hình nhiều worker gây sai số | **PASS** | `WEB_CONCURRENCY>1` + `METRICS_HTTP_SERIES=true` → `validate_for_startup` raise; 3 test mới. Kiểm chứng trên image thật: `docker compose run -e WEB_CONCURRENCY=2 api` → `RuntimeError: Cấu hình không hợp lệ...` |
| Công tắc tắt series HTTP | **PASS** | Trong image thật: `METRICS_HTTP_SERIES=false, WEB_CONCURRENCY=2` → chỉ `byvia_http_metrics_enabled{workers="2"} 0`; bật lại → `{workers="1"} 1` và có series HTTP; 1 test mới; cảnh báo `ByviaHttpMetricsDisabled` |
| Kế hoạch multiprocess | **PASS** | `docs/adr/0001-prometheus-multiprocess.md` (8 bước, tiêu chí nghiệm thu, phương án đã loại) |
| Retention và dung lượng | **PASS** | `storage.tsdb.retention.time=15d`, `storage.tsdb.retention.size=2GiB` (đã xác nhận qua `/api/v1/status/flags`); 822 series, 1.6 MB đĩa sau ~1 giờ |
| Prometheus targets | **PASS** | `byvia-api=up`, `prometheus=up` |
| Dashboard Grafana | **PASS** | 28 panel nạp từ provisioning; truy vấn `byvia_db_up` qua datasource `byvia-prometheus` → `1` |
| 15 luật cảnh báo | **PASS** | `byvia-availability` 4, `byvia-backup` 3, `byvia-restore-drill` 2, `byvia-api` 5, `byvia-alerting` 1 |
| Kiểm thử toàn bộ | **PASS** | 424 test thu thập, 422 pass, 2 skip (cần Redis thật), exit 0 |
| CI GitHub Actions | **PASS** | 4/4 job success (Docs, Security bandit+pip-audit, gitleaks, Backend lint+test) — run `50449882046` tại commit `7a932ee` |
| Gửi email thật qua SMTP | **TODO** | Đã render + kiểm cấu hình; chưa có SMTP thật để gửi (không dùng credential giả) |
| Multiprocess thật (nhiều worker) | **TODO** | Mới có ADR + chặn cấu hình sai; chưa refactor sang `prometheus_client` |
| PR riêng cho Phase 7 | **PASS (chuẩn bị)** | Nhánh đủ điều kiện tạo PR vào `main` (main là tổ tiên, không xung đột); PR mở dạng **draft**, không merge |
| Production-ready | **FAIL (cố ý)** | Thiếu receiver thật, TLS/reverse proxy, IaC, lịch drill tự động — xem §19.3 |

### 19.2 Cấu hình mới trong vòng này

| Thành phần | Thay đổi |
|---|---|
| `tools/render_alertmanager_config.py` | Render `alertmanager.generated.yml` (0600, gitignore) từ `ALERTMANAGER_*` + `SMTP_*`; từ chối `http://` nếu không bật cờ |
| `tools/alert_sink.py` | Sink webhook cục bộ để kiểm chứng gửi thật, không cần credential |
| `docker-compose.yml` | Alertmanager dùng file sinh nếu có, chạy bằng `${OBS_UID}:${OBS_GID}`, dữ liệu ở `infra/observability/data/`; Prometheus thêm `--storage.tsdb.retention.size=2GB` |
| `backend/app/core/config.py` | `WEB_CONCURRENCY`, `METRICS_HTTP_SERIES` + 2 luật kiểm tra cấu hình |
| `backend/app/services/metrics.py` | `byvia_http_metrics_enabled{workers}`, tắt series HTTP khi cấu hình yêu cầu |
| `infra/observability/prometheus/rules/byvia.yml` | Thêm `ByviaHttpMetricsDisabled` (15 luật) |
| Tài liệu | `infra/observability/README.md` (§2, §3, §5, §7), `OPERATIONS_CHECKLIST.md` §8.6–8.7, `SECURITY_PLAN.md` 8 biến mới, `.env.example` |

### 19.3 Hạn chế chưa xử lý (không được tuyên bố production-ready)

1. **Kênh nhận thật chưa nối**: mặc định receiver rỗng; phải đặt `ALERTMANAGER_WEBHOOK_URL`/`ALERTMANAGER_EMAIL_TO` và render lại. Email chưa gửi thật lần nào.
2. **Một worker**: series HTTP chỉ đúng với `WEB_CONCURRENCY=1`; scale ngang cần ADR 0001.
3. **Không có HA**: Prometheus/Alertmanager/Grafana chạy single instance, không replica, không backup volume.
4. **Không có TLS/xác thực trước Prometheus**: chỉ bind loopback; production phải đặt sau reverse proxy có TLS + auth (hoặc `METRICS_TOKEN`).
5. **Silence/notification log** nằm trong `infra/observability/data/alertmanager` (bind mount, gitignore) — chưa backup.
6. **Chưa có IaC** cho bucket S3 production và chưa có lịch chạy `tools/ops_drill.py`.
7. **s3mock mất dữ liệu sau restart** (retain=false): sau `docker start byvia-s3mock-1` phải tạo lại bucket, nếu không `byvia_storage_up` = 0.
8. **R-7 vẫn còn**: chạy toàn bộ `pytest` sẽ đặt lại mật khẩu role cấp cluster; API đang chạy vẫn sống nhờ pool nhưng **tạo lại container sẽ lỗi `password authentication failed`**. Trước khi recreate: `sudo .venv/bin/python tools/repair_dev_credentials.py` rồi `docker compose restart api worker`. Đã gặp lại đúng lúc rebuild image trong vòng này và đã khắc phục.

### 19.4 Việc tiếp theo (Milestone 2)

1. Nối receiver thật (webhook nội bộ hoặc email) và bật thông báo cho người trực.
2. IaC bucket production + drift check.
3. Lịch chạy `tools/ops_drill.py` + lưu kết quả vào Report Center.
4. Kiểm thử tải `/metrics` và `/health/ready` (Locust/k6 OSS).

## 20. Phase 7 — Milestone 2: tách nhánh, TLS/auth, backup giám sát, IaC S3, lịch diễn tập (2026-12-19)

### 20.1 Tách Phase 7 thành PR độc lập: **KHÔNG khả thi** (có bằng chứng)

| Kiểm tra | Kết quả |
|---|---|
| `merge-base origin/main phase-7-operational-excellence` | `374ffea` (đúng đầu `main`) |
| Cherry-pick `e7fda74` (Phase 7 pre-work) lên `main` trong worktree tạm | **18 xung đột**: 11 `UU` (content) + 6 `DU` (modify/delete) + `OPERATIONS_CHECKLIST.md` |
| File Phase 7 sửa nhưng **không tồn tại** trên `main` | `backup_worker.py`, `services/backup_runner.py`, `services/backup_destination.py`, `tools/ops_drill.py`, `tools/repair_dev_credentials.py`, `OPERATIONS_CHECKLIST.md` |
| Cherry-pick `433c7d7` (observability) lên `main` | Xung đột `OPERATIONS_CHECKLIST.md`, `README.md`, `SECURITY_PLAN.md`, `TASK_TRACKER.md`, `backend/app/main.py`, `services/metrics.py` |
| `7a932ee` | Sửa `services/metrics.py`, `rules/byvia.yml`, `infra/observability/README.md` — đều do Phase 7 tạo nên phụ thuộc chuỗi |

**Kết luận**: Phase 7 phụ thuộc code Phase 4/5 (frontend, worker runtime, backup/storage, ops tooling).
Theo yêu cầu, **dừng thao tác tách nhánh**, không sửa code để vượt test, không tạo PR giả độc lập.
Worktree tạm và branch `phase-7-standalone` đã được xoá; `main` và PR #2 không bị chạm.

Đề xuất: giữ PR #3 là **PR xếp tầng** (stacked) trên PR #2; khi PR #2 merge, PR #3 tự thu hẹp còn
đúng phần Phase 7. Không merge PR nào khi chưa có phê duyệt.

### 20.2 R-7 — xử lý tận gốc

| Hạng mục | Nội dung |
|---|---|
| Nguyên nhân | Migration 0002/0004 ghi `ALTER ROLE ... PASSWORD` cho role **cấp cluster**; chạy test trên `byvia_test` vẫn đổi mật khẩu role mà stack dev dùng |
| Cách sửa | `tests/role_password_guard.py`: chụp `pg_authid.rolpassword` trước khi migrate, trả lại nguyên verifier trong `finally` của fixture session |
| Test | `tests/integration/test_role_password_restore.py` — tạo role tạm, đổi mật khẩu, restore, so verifier |
| Bằng chứng | Verifier `app_rw` trước/sau khi chạy **toàn bộ** pytest giống nhau (xem §20.4) |

### 20.3 Các hạng mục còn tồn đọng

| # | Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|---|
| 1 | Nghiên cứu HA monitoring | **Xong (tài liệu)** | `docs/adr/0002-monitoring-ha.md`: 4 phương án, chi phí, tiêu chí chuyển đổi; chọn "1 node + backup đã diễn tập", chưa triển khai HA thật vì chưa có máy thứ hai |
| 2 | Backup volume Prometheus + Alertmanager | **Xong, chạy thật** | `tools/backup_observability.py` + service `obs-backup`; snapshot `20261219T125241Z-...`, archive 38 KB + 476 B, `--verify` OK, `--restore` ra `/tmp/restore` |
| 3 | TLS + authentication cho Prometheus | **Xong, chạy thật** | `tools/render_prometheus_config.py`, `web.yml` mặc định; https không credential **401**, có credential **200**, http thường **400**, self-scrape **up**, Grafana datasource **OK** |
| 4 | IaC bucket S3 production | **Xong (chưa áp lên bucket thật)** | `tools/iac_s3.py` `plan/apply/verify` (versioning, SSE, block public, lifecycle, deny non-TLS); 5 test đơn vị; **không chạy `apply` lên bucket production** (theo yêu cầu an toàn) |
| 5 | Lịch chạy `ops_drill.py` trên staging | **Xong (workflow chưa chạy trên runner)** | `.github/workflows/ops-drill.yml` (02:00 UTC thứ Hai + dispatch), dựng stack, chờ ready, lưu report/log; script chuẩn bị `.env` đã kiểm `bash -n` và chạy thử |
| 6 | R-7 PostgreSQL credentials | **Xong** | `tests/role_password_guard.py` + test; verifier không đổi sau full suite |

### 20.4 Kết quả kiểm thử (2026-12-19)

| Kiểm tra | Kết quả |
|---|---|
| `pytest` toàn bộ | **433 passed, 11 skipped** (skip cần Redis/S3/tiến trình ngoài) |
| Verifier `app_rw` trước/sau full suite | **giống nhau** (R-7 đã hết) |
| `ruff check` / `ruff format --check` | sạch |
| `mypy` | sạch |
| `tools/check_docs_consistency.py` | **2930 kiểm tra PASS** |
| Prometheus targets | `byvia-api` up, `prometheus` up (qua TLS + basic auth) |
| Grafana datasource | health `OK`, query `byvia_db_up` = 1 |
| Alertmanager | `/‑/ready` 200 (xác thực qua webhook sink trước đó) |
| Backup/restore giám sát | verify OK, restore đủ `snapshots/` + `alertmanager/` |
| GitHub Actions | xem §20.5 (cập nhật sau khi push) |

### 20.5 Bằng chứng CI

| Lần chạy | Commit | Kết quả |
|---|---|---|
| PR #3, lần 1 | `3768c8f` | 3/4 xanh; **Secret scan (gitleaks) đỏ**: rule `curl-auth-user` bắt ví dụ `curl -u byvia:...` trong `infra/observability/README.md` |
| Sửa | `81eb54a` | Đổi ví dụ sang header `Authorization: Basic $TOKEN` (README §12, OPERATIONS_CHECKLIST §8.8); gitleaks quét lại lịch sử git: **no leaks found** |
| PR #3, lần 2 | `81eb54a` | **4/4 xanh**: Docs consistency, Security (bandit + pip-audit), Backend (lint + tests), Secret scan (gitleaks) |

Bài học: ví dụ tài liệu cũng bị quét secret — không viết `-u user:password` thật trong docs, dùng biến.

---

## 21. Phase 7 — Diễn tập thật trên staging (2026-12-20)

### 21.1 Bối cảnh

Chủ dự án xác nhận chạy drill trên staging trước khi làm tiếp. Trạng thái lúc bắt đầu: branch
`phase-7-operational-excellence` @ `d22c85f` sạch; PR #2 (`phase-4-frontend-runtime-hardening` @
`e7fda74`) và PR #3 (draft) không bị chạm; docker daemon tắt sau khi sandbox restart nên stack
phải dựng lại từ đầu (không có image/volume cũ).

### 21.2 Ràng buộc phát hiện: không thể `workflow_dispatch` từ nhánh feature

GitHub chỉ đăng ký workflow nằm trên **default branch**. `ops-drill.yml` chỉ có trên nhánh Phase 7:

| Kiểm tra | Kết quả |
|---|---|
| `GET /actions/workflows` | chỉ thấy `CI` (`.github/workflows/ci.yml`) |
| `GET /actions/workflows/ops-drill.yml/runs` | `total_count: null` (workflow không tồn tại với GitHub) |
| `POST /actions/workflows/ops-drill.yml/dispatches` (ref = nhánh Phase 7) | **404** |

⇒ Drill được chạy **trực tiếp trên staging cục bộ** bằng đúng chuỗi bước của workflow. Muốn chạy qua
GitHub phải merge vào `main` — việc chủ dự án chưa cho phép.

### 21.3 Kết quả drill: 20 PASS / 0 FAIL (108 giây)

Stack: `db` (postgres:16-alpine) + `migrate` (0012) + `api` + `worker`, image build tại chỗ, `/health/ready` = 200.

| Mã | Hạng mục | Bằng chứng thật |
|---|---|---|
| BK-0 | Tạo dữ liệu thật trước backup | analysis `19519846-876e-48ec-ae82-7deedff57445` completed |
| BK-1 | Backup một lượt ra đích ngoài | `byvia-20261220T040157Z`: 1 object, 7781 byte |
| BK-2 | Toàn vẹn SHA-256 vs manifest | 1 object khớp |
| BK-3 | Restore trên DEV + so SHA-256 | verify ok, restored 1 object khớp manifest |
| BK-4 | Retention xoá bản quá hạn | run `2025-01-01` bị xoá, run trong hạn giữ nguyên |
| BK-5 | Backup sang S3 có SSE | 2 object trên `byvia-ops-drill`, `SSE=AES256` |
| SEC-1 | Quyền và dấu vết `.env` | mode `0o600`, không tracked |
| SEC-2 | Không lộ secret trong log | quét 4 secret trên log api/worker/db: không lộ |
| SEC-3 | Xoay `SECRET_KEY` | token cũ → 401, đăng nhập lại → 200, khôi phục OK |
| SEC-4 | Xoay mật khẩu role DB | mật khẩu cũ bị từ chối, mật khẩu mới OK, API ready sau xoay |
| SEC-5 | Xoay `RLS_SIGNING_KEY` | chưa đồng bộ → fail closed; đồng bộ → thấy lại dữ liệu |
| SEC-6 | Xoay khoá mã hoá token OAuth | keyring v1 đọc token cũ, v2 mã hoá token mới |
| RDY-1 | Readiness 3 tầng khi khoẻ | 200, `migrations: 0012`, `storage: ok` |
| RDY-2 | Readiness khi DB dừng | 503 `database=error`, DB lên lại → 200 |
| RDY-3 | Readiness khi bucket không tồn tại | 503 `storage=error` (nêu tên bucket) |
| RDY-4 | Readiness khi S3 endpoint không tới được | 503 `storage=error` có detail |
| FR-1 | Worker dừng/khởi động lại | job chờ → hoàn tất 10/10 agent sau khi worker lên |
| FR-2 | Storage lỗi khi đọc báo cáo | 503 `STORAGE_UNAVAILABLE` (không phải 404) |
| FR-3 | Backup lỗi: log + cảnh báo | exit 1, log `backup.failed`, alert `email.console` |
| FR-4 | Backup lỗi: email SMTP thật | email thật qua SMTP drill, subject `[Binh YouTube Video Intelligence AI] Backup thất bại — byvia-20261220T040334Z` |

### 21.4 Khiếm khuyết thật do drill phát hiện: compose thiếu biến backup/restore

Chạy scheduler thật trong container (`restore_drill_worker --once`) → **fail**:

```
failed: StorageError: BACKUP_DESTINATION rỗng
```

Nguyên nhân: `docker-compose.yml` cố ý không dùng `env_file`, và `backup`/`restore-drill` **không khai
báo** `BACKUP_*`/`RESTORE_DRILL_*` trong `environment`, nên container không bao giờ thấy cấu hình từ
`.env` — backup định kỳ và drill tự động luôn fail dù `.env` đúng. Drill 20 hạng mục không bắt được vì
các check BK gọi runner in-process với env tường minh.

Đã sửa (tối thiểu, đúng least privilege):

| Service | Bổ sung |
|---|---|
| `backup` | `BACKUP_ENABLED`, `BACKUP_INTERVAL_HOURS`, `BACKUP_DESTINATION`, `BACKUP_RETENTION_DAYS`, `BACKUP_ALERT_EMAIL`, `BACKUP_MAX_AGE_HOURS`, `BACKUP_S3_{REGION,ENDPOINT,ACCESS_KEY,SECRET_KEY,SSE}` |
| `restore-drill` | `RESTORE_DRILL_{INTERVAL_HOURS,KEEP_DIRS,ALLOW_PRODUCTION}`, `BACKUP_DESTINATION`, `BACKUP_S3_*` |
| `api` | chỉ `BACKUP_MAX_AGE_HOURS` (metric `byvia_backup_stale`); **không** credential S3 |

Chống tái phát: `tests/unit/test_compose_backup_env.py` (3 test audit YAML compose).

### 21.5 Kiểm chứng backup/restore/toàn vẹn sau khi sửa (thật)

| Bước | Kết quả |
|---|---|
| `backup --once` trong container | `ok: /backup/byvia-20261220T040609Z` (3 object, 23 425 byte) |
| `restore-drill --once` trong container | `ok: backup byvia-20261220T040609Z: 3 object khớp SHA-256 trong 0.0s` |
| `backup_runs` | `byvia-20261220T040609Z ok file 3 23425` (2 bản `failed` trước đó giữ nguyên làm dấu vết) |
| `restore_drills` | `drill-20261220T040613Z ok file:///backup objects_verified=3 verified=t` |
| Hash bản backup vs `storage` volume | 3/3 **MATCH** (SHA-256) |
| Restore thủ công `tools/restore_storage.py` | `ok: true, restored: 3`; 3/3 file khớp manifest SHA-256 |
| Manifest 3 bản backup cũ hơn (`byvia-20261219*`) | 10/10 object khớp SHA-256 (kiểm bằng `hashlib`, độc lập code drill) |
| Metric | `byvia_backup_age_seconds 34.8`, `byvia_backup_runs_total{status="ok"} 4` |

Ghi chú: volume `byvia_restore-drills` rỗng sau drill là **đúng thiết kế** — `run_restore_drill` xoá bản
restore trong `finally`, bằng chứng toàn vẹn nằm ở `restore_drills` + manifest.

### 21.6 Tồn đọng sau Phase 7 Milestone 3

1. Workflow `ops-drill.yml` chưa từng chạy trên runner GitHub (chỉ chạy được sau khi vào `main`).
2. `.env.example` để `BACKUP_ENABLED=false`/`BACKUP_DESTINATION=` rỗng — người mới sẽ gặp đúng lỗi
   "BACKUP_DESTINATION rỗng"; đã ghi rõ trong README + checklist, chưa đổi default (tránh backup ngoài ý muốn).
3. `restore_drills` chỉ lưu kết quả, không lưu đường dẫn bản backup đã dùng để đối chiếu nhanh.
4. Chưa có cảnh báo khi `restore_drills` không có bản `ok` trong N ngày (mới có cảnh báo backup cũ).

---

## 22. Phase 7 Milestone 4 — Cảnh báo drill quá hạn, dấu vết backup nguồn, kiểm tra toàn vẹn sau restore (2026-12-20)

### 22.1 Phạm vi

| # | Yêu cầu | Cách làm |
|---|---|---|
| 1 | Cảnh báo khi restore drill quá hạn | `app/services/restore_monitor.py` + `RESTORE_DRILL_MAX_AGE_HOURS` (mặc định 240h) + metric `byvia_restore_drill_stale` + gọi trong scheduler drill và Prometheus rule |
| 2 | `source_backup` trong `restore_drills` | migration `0013`, cột `varchar(40)`, ghi cả lượt `ok` và `failed`, expose ở `/admin/ops/status` |
| 3 | Kiểm tra toàn vẹn dữ liệu sau restore | `storage_backup.verify_restored_tree`: hash từng object + kích thước + manifest tự nhất quán + không file thừa + tổng byte khớp |
| 4 | Test | 14 test mới/sửa (unit + integration, không mock storage/DB) |
| 5 | Chạy lại Workflow Drill trên staging | 20/20 PASS + backup/restore/scheduler thật |
| 6 | Báo cáo | mục này + log + CI |

### 22.2 Chi tiết kỹ thuật

**Cảnh báo quá hạn**

- Chỉ drill `status='ok'` **và** `verified=true` mới tính là "đã kiểm chứng"; `failed`/`skipped`/`verified=false`
  không làm mới tuổi (nếu không, một drill lỗi sẽ che mất việc chưa có lần thành công nào).
- Bảng trống ⇒ tuổi "không xác định" ⇒ vẫn cảnh báo (`restore.drill_overdue`, severity `warning`).
- Gọi ở 3 nơi: sau mỗi lượt trong `restore_drill_worker.main_loop`, qua metric `/metrics` (Prometheus),
  và `/admin/ops/status` trả `restore_drill` health để admin thấy ngay.
- Prometheus rule `ByviaRestoreDrillOverdue` đổi từ biểu thức hard-code "8 ngày" sang
  `byvia_restore_drill_stale == 1` — Prometheus và cảnh báo email/webhook dùng **cùng một nguồn**.

**`source_backup`**

- Migration `0013_restore_drill_source_backup.py`: `ADD COLUMN IF NOT EXISTS source_backup varchar(40)`
  + siết `OWNER TO app_migrator` như 0012. Quyền là mức bảng nên `app_worker` INSERT được ngay.
- `DrillOutcome.source_backup` được gán ngay sau khi chọn bản backup mới nhất, nên cả hàng `failed`
  cũng biết đã kiểm tra **bản nào**.

**Toàn vẹn sau restore**

`verify_restored_tree(root)` trả `{ok, object_count, declared_bytes, actual_bytes, missing, corrupted,
unexpected, manifest_consistent}`. Drill fail (kèm lý do) nếu: thiếu/hỏng object, có file thừa,
`object_count`/`total_bytes` trong manifest không khớp danh sách object, hoặc tổng byte trên đĩa lệch.
`manifest.json` không tự khai báo chính nó nên không tính vào tổng byte.

### 22.3 Kiểm thử (thực tế)

| Lệnh | Kết quả |
|---|---|
| `pytest` toàn bộ | **450 passed, 11 skipped** (142 s) — trước milestone: 436 passed |
| `tests/unit/test_restore_integrity.py` (mới) | 5 test: ok / thiếu file / hỏng hash / file thừa / manifest không nhất quán |
| `tests/integration/test_restore_monitor.py` (mới) | 6 test: chưa có drill, mới, cũ, `failed`/`verified=false`/`skipped` không reset tuổi, gửi + ghi `alert_deliveries`, không cảnh báo khi mới |
| `tests/integration/test_restore_drill.py` | thêm assert `source_backup` cho lượt `ok` và `failed`, assert detail có "byte khớp manifest" |
| `tests/integration/test_metrics_endpoint.py` | thêm 3 test: `byvia_restore_drill_stale` = 1 khi chưa có drill thành công, = 0 sau drill mới, vẫn = 1 khi chỉ có drill `failed` |
| `tests/unit/test_compose_backup_env.py` | thêm `RESTORE_DRILL_MAX_AGE_HOURS` cho `restore-drill` và `api` |
| `ruff` + `ruff format` + `mypy` | sạch (150 file, 73 source) |
| `check_docs_consistency` | **3045 kiểm tra, nhất quán** |

### 22.4 Bằng chứng trên staging (dựng lại image, migration 0013)

```
$ docker compose run --rm migrate
INFO  [alembic.runtime.migration] Running upgrade 0012 -> 0013, Thêm `restore_drills.source_backup` ...
$ psql -c "select version_num from alembic_version"      -> 0013
$ psql -c "\d restore_drills" | grep source_backup        -> source_backup | character varying(40)
```

```
$ docker compose --profile backup run --rm backup python -m app.backup_worker --once
ok: /backup/byvia-20261220T043134Z
$ docker compose --profile drill run --rm restore-drill python -m app.restore_drill_worker --once
{"logger": "app.storage_backup", "message": "storage.restore_verify"}
{"logger": "app.restore_drill", "message": "restore_drill.ok"}
ok: backup byvia-20261220T043134Z: 3 object khớp SHA-256, 23425 byte khớp manifest trong 0.0s
```

| Kiểm tra | Kết quả |
|---|---|
| `restore_drills` (lượt `--once`) | `drill-20261220T043138Z` · `source_backup=byvia-20261220T043134Z` · `ok` · `objects_verified=3` · `verified=t` |
| `restore_drills` (scheduler thật, `up -d restore-drill`) | `drill-20261220T043815Z` · `source_backup=byvia-20261220T043516Z` · `ok` · `objects_verified=4` · `verified=t`; log `restore_drill.scheduler_started` + `storage.restore_verify` |
| `/metrics` | `byvia_restore_drill_stale 0`, `byvia_restore_drill_last_success_age_seconds 7.3` |
| Cảnh báo quá hạn (mô phỏng `now = +30 ngày`, DB thật) | `HEALTH: {stale: True, last_success_backup: 'byvia-20261220T043134Z', max_age_hours: 240}` → `ALERT: {key: 'restore.drill_overdue', sent: True, channels: {console: {ok: True}}}`; hàng `alert_deliveries` ghi `restore.drill_overdue` / `console` / `warning` / `ok=t` (hàng mô phỏng có `created_at` tương lai nên đã xoá sau khi lấy bằng chứng) |
| Workflow drill đầy đủ (`tools/ops_drill.py`) | **20 PASS / 0 FAIL**, báo cáo `/tmp/ops-drill-report-2.json` |
| BK-3 với code mới | `verify ok + restored 4 object, SHA-256 khớp manifest` |
| Prometheus rule | `ByviaRestoreDrillOverdue` có expr `byvia_restore_drill_stale == 1` (parse YAML OK) |

### 22.5 Tồn đọng

1. `ops-drill.yml` vẫn chưa chạy được trên runner GitHub (workflow phải nằm trên default branch) — chờ quyết định merge.
2. `restore_drills` chưa lưu `manifest_created_at`/`object_count` gốc để đối chiếu độc lập với `backup_runs`.
3. Chưa có endpoint/CLI "drill ngay" cho admin (hiện phải `docker compose run ... --once`).
4. Cảnh báo `restore.drill_overdue` dùng cooldown chung `ALERT_COOLDOWN_MINUTES` (30 phút), phù hợp hiện tại nhưng nên tách ngưỡng nếu số kênh tăng.
