# AGENTS.md — bộ nhớ kỹ thuật của repository

Tài liệu này dành cho agent/người tiếp nhận phiên làm việc sau. Đọc trước khi sửa code.

## 1. Dự án là gì

SaaS multi-tenant phân tích video YouTube, Master Director điều phối 10 AI Agent. Stack: React + TS + Vite + Tailwind, FastAPI, PostgreSQL + SQLAlchemy + Alembic, FFmpeg, AI gateway (Gemini mặc định, thay thế được). Ngân sách 0 đồng, không cần GPU.

## 2. Trạng thái hiện tại

- **Phase 0 (tài liệu) và Phase 1 (nền tảng backend) hoàn thành (2026-12-18)**.
- Backend chạy thật: FastAPI + 18 bảng ORM + 3 migration (schema, RLS, least privilege) + auth + tenancy/RBAC + lời mời + quota + worker job.
- Có `docker-compose.yml` (db/migrate/api/worker), `backend/Dockerfile`, `.github/workflows/ci.yml`, **119 test** (117 + 2 test Redis).
- CI có 4 job: Backend (ruff + mypy + 119 test với PostgreSQL 16 + Redis 7), Docs consistency, Security (bandit + pip-audit), Secret scan (gitleaks).
- CI chạy trên `pull_request` và push vào `main`; PR #1 đã xanh thật (`67 passed`). Push lên nhánh tính năng
  KHÔNG tạo run — đừng kết luận CI từ việc không thấy run.
- **Chưa có frontend** (P4) và **chưa có 10 agent** (P3/5/6). Không tự ý triển khai agent khi chưa được xác nhận sang P2/P3.
- Google OAuth để kết nối kênh YouTube (phục vụ YouTube Analytics) vẫn nằm trong kế hoạch P1/P2 — **không được xoá**.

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

## 5b. Bài học kỹ thuật bắt buộc nhớ (Phase 1)

1. `SET LOCAL` (set_config với `is_local=true`) chỉ sống trong transaction. Sau khi transaction kết thúc, GUC trở thành
   chuỗi rỗng `''` chứ không phải `NULL` → mọi policy phải dùng `nullif(current_setting(..., true), '')::uuid`.
2. `INSERT ... RETURNING` chịu cả policy `SELECT`. Vì vậy không dùng ORM `RETURNING` cho `audit_logs` toàn cục
   (`tenant_id IS NULL`): service audit sinh `id`/`created_at` phía client.
3. Lỗi đăng nhập sai phải `await db.commit()` trước khi raise, nếu không bộ đếm sai mật khẩu/lockout bị rollback.
4. Refresh token được tra cứu bằng GUC `app.refresh_token`; trước khi UPDATE thu hồi family phải `apply_rls(... tenant_id, user_id)`
   vì `WITH CHECK` chỉ cho tenant hoặc user.
5. Worker claim job theo từng tenant (không dùng role `BYPASSRLS` có thể đăng nhập) và phải ký `app.worker_sig`
   cho đúng tenant đó (từ `0006`).
6. `email-validator` từ chối TLD đặc biệt (`.test`, `.local`) → test dùng `@example.com`.
7. `set_rls_context()` phải gọi TRƯỚC truy vấn đầu tiên của session; gọi sau `db.get(...)` thì context không có tác dụng
   (đã từng gây lỗi MEMBERSHIP_INACTIVE, nay có test RBAC bắt được).
8. Role `app_rw`/`app_auditor` là cấp cluster: migration downgrade cố ý KHÔNG drop role để không phá database khác.
9. `users`/`tenants` có RLS theo hàng (migration `0003`): `app_rw` chỉ thấy chính user (`app.user_id`) và tenant hiện tại
   (`app.tenant_id`). Muốn đọc toàn cục phải dùng hàm `SECURITY DEFINER` trong `app/db/functions.py` — đừng thêm
   `select(User)`/`select(Tenant)` mới vào service (sẽ trả 0 dòng chứ không báo lỗi, dễ gây bug âm thầm).
10. Mọi hàm `SECURITY DEFINER` phải `SET search_path = public, pg_temp` và `REVOKE ALL ... FROM PUBLIC` rồi mới
   `GRANT EXECUTE TO app_rw`; test `test_db_privileges.py` kiểm tra điều này.
11. Đăng ký tài khoản phải sinh `id` phía client (uuid4) và `apply_rls(...)` TRƯỚC khi INSERT user/tenant vì policy
   `WITH CHECK` yêu cầu `id = app.user_id` / `id = app.tenant_id`.
12. Worker không được `SELECT id FROM tenants` (RLS chặn); dùng `worker_tenant_ids_with_jobs()`.
13. `get_principal` kiểm tra `users.status`/`locked_until` mỗi request → token còn hạn vẫn bị chặn khi tài khoản bị khoá.
14. Bandit B105 báo nhầm enum (`LLM_TOKEN_IN`) → dùng `# nosec B105` kèm lý do, không tắt cả rule.
15. `pip-audit` fail khi dependency có CVE: nâng version trong `requirements.txt` (đã nâng `cryptography` lên `>=50,<51`).
16. RLS **không tin** `app.tenant_id`: policy đòi `tenant_id IN (SELECT app_authorized_tenant_ids())` — membership thật của
    `app.user_id`. Thêm bảng tenant mới thì dùng đúng biểu thức `TENANT_MATCH` trong `0004_security_roles.py`.
17. `memberships` có 4 policy tách theo lệnh (select/insert/update/delete) để chặn tự thêm mình vào tenant khác; đừng gộp
    thành `FOR ALL`.
18. `password_hash` bị cô lập ở tầng cột: `app_rw` không `SELECT` được; chỉ `app_auth` EXECUTE
    `auth_credentials_by_email`/`auth_password_hash_by_id`. Endpoint xác thực phải dùng `get_auth_db`.
19. `app_worker` là role riêng: chỉ chạm bảng tenant **trong tenant đã ký** + `worker_tenant_ids_with_jobs()`, không đọc
    `users`/`tenants`, không EXECUTE `tenant_member_directory()`/`my_workspaces()`. Nhánh policy
    `current_user = 'app_worker'` (đọc mọi tenant) đã bị xoá ở `0006` — đừng thêm lại.
    Test `tests/isolation/test_role_privileges.py` chạy bằng đúng credential của từng role (không dùng superuser).
20. Worker trong Docker không được dùng healthcheck của image (kiểm tra cổng 8000) — compose override bằng kiểm tra
    `/proc/1/cmdline`.
21. Test đọc metadata schema (`information_schema`) phải dùng connection quản trị: `app_rw` chỉ thấy cột nó có quyền.
22. `ENABLE ROW LEVEL SECURITY` **không** chặn chủ bảng: phải `FORCE ROW LEVEL SECURITY` (migration `0005`). Trước `0005`,
    `app_migrator` (chủ 19 bảng) đọc được dữ liệu của mọi tenant. Thêm bảng tenant mới → thêm vào `TENANT_TABLES` của `0005`
    và bật `FORCE` ngay trong migration tạo bảng.
23. Vì bảng đã `FORCE RLS`, migration backfill dữ liệu bằng `app_migrator` sẽ bị policy lọc âm thầm. Cần đọc/ghi toàn bộ thì
    `ALTER TABLE ... NO FORCE ROW LEVEL SECURITY` đầu migration và bật lại ở cuối (role chủ bảng được phép).
24. Docker Compose **không** dùng `env_file: .env` cho `api`/`worker`: chỉ khai báo từng biến trong `environment`, để
    `MIGRATION_DATABASE_URL` (DSN owner) và mật khẩu role khác không vào runtime. `tests/unit/test_compose_secrets.py` chặn tái phát.
25. `backend/migrations/env.py` chỉ đọc `MIGRATION_DATABASE_URL` (fail-closed). Alembic không bao giờ chạy bằng `DATABASE_URL`
    của ứng dụng (`app_rw` không có quyền DDL).
26. `verify_runtime_role()` chạy lúc startup API/worker: role có `rolsuper`/`rolbypassrls`/`rolcreaterole` bị từ chối. Khi test
    cần superuser thì dùng `MIGRATION_DATABASE_URL` qua `create_async_engine` riêng, đừng đổi `DATABASE_URL`.
27. Test cách ly phải **có dữ liệu thật** trong bảng được assert. `test_app_migrator_is_still_subject_to_rls` từng xanh giả vì
    assert `channels == 0` trên bảng rỗng (xem `SECURITY_PLAN.md` §17 F-3).
28. Role `app_*` là **cấp cluster** và migration ghi `ALTER ROLE ... PASSWORD`. Từ Phase 7, `tests/role_password_guard.py`
    chụp `pg_authid.rolpassword` trước khi migrate và trả lại nguyên verifier sau khi chạy xong (kể cả khi test fail),
    nên `pytest` **không còn** làm `api`/`worker` mất kết nối. Nếu vẫn gặp `password authentication failed` (ví dụ do
    chạy `alembic upgrade` tay hoặc công cụ khác đổi mật khẩu), khôi phục bằng
    `tools/align_db_role_passwords.sh` hoặc `tools/repair_dev_credentials.py` rồi restart `api`/`worker`.
29. Hàm policy gọi không schema-qualified vẫn an toàn (PostgreSQL lưu policy theo OID), nhưng role ứng dụng **không** được có
    `CREATE` trên `public`/database — đó là hàng rào thật chống shadowing (`0005` + test).
30. **Danh tính RLS phải có chữ ký** (`0006`): `set_rls_context()`/`apply_rls()` tự ký `app.identity_sig` bằng
    `RLS_SIGNING_KEY`. Không bao giờ `SET app.user_id` bằng tay trong code ứng dụng — GUC trần bị policy bỏ qua (0 dòng).
    Test muốn mô phỏng request hợp lệ phải dùng `tests/isolation/rls_context.py::set_user_context`.
31. Trong hàm `SECURITY DEFINER`, `current_user` là **chủ hàm**, không phải caller. Cần biết role gọi thì dùng
    `session_user` (hàm xác minh worker dựa vào đây). Nhánh `current_user = 'app_worker'` bên trong hàm definer là code chết.
32. `hmac()` của pgcrypto trong schema `public` chỉ có bản `(bytea, bytea, text)` — phải `convert_to(msg, 'UTF8')`, nếu không
    PostgreSQL báo `function public.hmac(text, bytea, unknown) does not exist`.
33. `app_rls_secret` thuộc `app_definer`, bật `FORCE RLS` + **0 policy** và không grant cho role ứng dụng. `app_migrator`
    cũng không đọc được (permission denied) — đừng thêm grant để "tiện debug".
34. `0006` phải `CREATE OR REPLACE` hàm thuộc `app_definer` nên credential migration cần superuser (hoặc thành viên
    `app_definer`); migration kiểm tra trước và báo lỗi rõ. Credential này chỉ ở service `migrate`.
35. Lệch khoá ký giữa API và DB gây 0 dòng **âm thầm**: `test_signing_key_matches_database_secret` so khoá tiến trình với
    `app_rls_secret`; khi đổi `RLS_SIGNING_KEY` phải chạy migration cập nhật khoá rồi mới deploy code.
36. **`tenants_self_select` chỉ so `id = app_current_tenant_id()`** (không đòi membership) vì lúc đăng ký phải
    `INSERT … RETURNING` tenant trước khi membership tồn tại. Siết policy này theo membership sẽ làm đỏ toàn bộ luồng
    đăng ký (`new row violates row-level security policy for table "tenants"`). Đã thử và revert; xem R-3 ở
    `SECURITY_PLAN.md` §18.3.
37. **R-7 đã được xử lý tận gốc** bằng snapshot/restore verifier trong `tests/conftest.py` + `tests/role_password_guard.py`.
    Test `tests/integration/test_role_password_restore.py` khoá hành vi này. Đừng bỏ guard để "chạy nhanh" — mất guard là
    stack dev chết sau mỗi lần chạy test. Nếu cần khôi phục thủ công: `tools/align_db_role_passwords.sh` rồi restart.
38. **`tenants_self_select/update` đòi membership từ `0007`** với hai ngoại lệ có kiểm soát: tenant rỗng
    (`app_tenant_has_no_members`) cho luồng đăng ký và lời mời đang chờ (`app_invitation_allows_membership`).
    Thêm luồng mới đọc tenant trước khi membership tồn tại → phải mở rộng policy **và** thêm test, nếu không
    sẽ gặp `new row violates row-level security policy for table "tenants"`.
39. **Guard khởi động đòi FORCE RLS** trên mọi bảng có cột `tenant_id` (`verify_runtime_role`). Bảng tenant mới
    mà quên `ENABLE`+`FORCE ROW LEVEL SECURITY` sẽ làm api/worker **không khởi động** — đây là chủ đích
    (fail-closed), không phải lỗi.
40. **Không hardcode khoá trong workflow**: gitleaks bắt mọi literal giống API key (`generic-api-key`). CI sinh khoá
    bằng `secrets.token_urlsafe(48)` ghi vào `$GITHUB_ENV` ở bước "Generate RLS signing key"; nếu vô tình commit literal
    thì phải rewrite commit (amend + force-with-lease), vì gitleaks quét cả lịch sử của nhánh.

## 6. Môi trường phát triển hiện tại

| Công cụ | Trạng thái |
|---|---|
| Python | 3.13.15 (`/usr/local/bin/python3`) |
| Node / npm | 24.22.3 / 12.2.2 |
| Docker | 29.10.2 (daemon có sẵn) |
| ffmpeg / ffprobe | **chưa cài** — phải thêm vào Dockerfile ở Phase 2 |
| psql client | **chưa cài** — dùng `docker exec` vào container db |
| PostgreSQL | 16.16 trong container Docker (cổng 5432), role `app_rw` + `postgres` |
| Python venv | `.venv` ở gốc repo (fastapi, sqlalchemy, alembic, pytest, ruff) |
| Git | shallow clone (`git rev-parse --is-shallow-repository` = true) |

Ghi chú: `.gitignore` có `var/`, nên thư mục runtime `var/storage` không được commit; ứng dụng tự tạo khi chạy.

## 7. Lệnh thường dùng

```bash
# Tài liệu
python3 tools/check_docs_consistency.py

# Chất lượng mã
.venv/bin/ruff check backend tests
.venv/bin/ruff format --check backend tests

# Test (cần PostgreSQL; tạo DB byvia_test rồi migrate tự động)
.venv/bin/python -m pytest
TEST_DB_HOST=127.0.0.1 TEST_DB_ADMIN_PASSWORD=byvia .venv/bin/python -m pytest tests/isolation -q

# Migration
cd backend && MIGRATION_DATABASE_URL=postgresql+asyncpg://postgres:byvia@127.0.0.1:5432/byvia_dev \
  APP_DB_PASSWORD=app_rw_dev_password ../.venv/bin/alembic -c alembic.ini upgrade head

# Chạy app / worker
cd backend && ../.venv/bin/uvicorn app.main:app --reload
cd backend && ../.venv/bin/python -m app.worker --once

# Toàn bộ stack
docker compose up -d --build
```

## 8. Agent key chính thức (không đổi tên)

`master_director`, `video_intelligence`, `hook_analyst`, `retention_analyst`, `viral_title`, `seo_specialist`, `thumbnail_expert`, `cta_engagement`, `analytics_detective`, `competitor_intelligence`, `content_strategist`.

Phân bổ: Phase 3 = 4 agent đầu (trừ retention/analytics/competitor/thumbnail/cta/strategist), Phase 5 = `thumbnail_expert`, `cta_engagement`, `content_strategist`, Phase 6 = `retention_analyst`, `analytics_detective`, `competitor_intelligence`.

## 8b. Storage, khoá phụ thuộc và backup (Phase 5)

- `StorageBackend` có 2 adapter thật: `LocalStorageBackend`, `S3StorageBackend` (boto3, SSE `AES256`, retry 3).
  Object luôn nằm dưới `tenants/<tenant_id>/`; `_check_key` từ chối key ngoài tiền tố này.
- `exists()` chỉ trả `False` khi S3 trả 404. Lỗi quyền/mạng phải ném `StorageError` → API `503 STORAGE_UNAVAILABLE`,
  không được giả làm "chưa có báo cáo" (`404`).
- Backup/restore: `app/services/storage_backup.py` + `tools/backup_storage.py`, `tools/restore_storage.py`.
  Backup 0 object mặc định là **lỗi** (exit 2) vì đó thường là trỏ nhầm `STORAGE_LOCAL_DIR`.
- Docker: volume `byvia_storage` mount `/app/var/storage` cho **cả** api và worker (báo cáo worker ghi phải đọc được từ API).
  Backup volume từ host: `sudo STORAGE_LOCAL_DIR=/var/lib/docker/volumes/byvia_storage/_data python3 tools/backup_storage.py --dest ...`.
- Phụ thuộc: `backend/requirements*.lock` là nguồn cài đặt (Dockerfile + CI). Regenerate **phải có `--no-header`**,
  nếu không header chứa chính lệnh compile làm `diff` trong CI luôn lệch:
  `uv pip compile backend/requirements.txt --python-version 3.12 --no-header --upgrade --exclude-newer 2026-12-15 -o backend/requirements.lock`
  (và bản `-dev`). `--upgrade --exclude-newer` là bắt buộc: thiếu `--upgrade` thì uv giữ pin cũ trong file,
  thiếu `--exclude-newer` thì CI đỏ mỗi khi PyPI ra bản vá mới.
- S3 thật khi test: `docker compose --profile s3 up -d s3mock` rồi đặt `TEST_S3_ENDPOINT=http://127.0.0.1:9090`.
  CI chạy sẵn service này nên test S3 không bị skip.
- Chạy `pytest` xong thì role DB bị đặt lại mật khẩu test: phải chạy `sudo .venv/bin/python tools/repair_dev_credentials.py`
  rồi `docker compose restart api worker` trước khi kiểm tra stack.

## 8c. Backup tự động, cảnh báo và readiness (Phase 5 — vòng 7)

- `python -m app.backup_worker` (thường trực, `BACKUP_INTERVAL_HOURS`) hoặc `--once` (cron ngoài).
  `BACKUP_ENABLED=false` → log `backup.disabled` và **chờ**, không thoát (tránh restart loop của compose).
- Đích ngoài: `BACKUP_DESTINATION=file:///backup` hoặc `s3://bucket/prefix` (credential riêng `BACKUP_S3_*`, SSE `BACKUP_S3_SSE`).
  Retention `BACKUP_RETENTION_DAYS`; advisory lock Postgres `BACKUP_LOCK_ID` chống chạy chồng.
- Bind mount `./backups-offsite` phải `chown 10001:10001` vì container chạy uid 10001; image đã tạo `/app/var/backups`
  thuộc `appuser` để named volume mới không bị root sở hữu.
- Cảnh báo lỗi: `BACKUP_ALERT_EMAIL` + `EMAIL_BACKEND=smtp` (`SMTP_*`, `SMTP_SECURITY=starttls|ssl`; `none` bị chặn ở production).
- `GET /health/ready` trả `storage` + `storage_detail`, probe thật (`head_bucket`/ghi thử), cache `STORAGE_HEALTH_CACHE_SECONDS`.
  `NoSuchBucket` → "chưa tồn tại"; AccessDenied → "không có quyền".
- **Bẫy đã gặp**: `fileConfig` của Alembic mặc định `disable_existing_loggers=True` → chạy migration trong cùng process
  (pytest, service `migrate`) làm câm mọi logger `app.*`. `backend/migrations/env.py` đã đặt `disable_existing_loggers=False`;
  đừng bỏ khi sửa env.py. Test hồi quy: `test_migrations_do_not_disable_app_loggers`.
- Test mới: `tests/integration/test_backup_scheduler.py`, `test_storage_readiness.py`, `test_smtp_email.py`
  (SMTP server thật trong thread, parse MIME bằng `message_from_bytes`). Log capture phải gắn handler trực tiếp vào
  logger `app.*` (`capture_logs`) vì `configure_logging` thay handler root nên `caplog` không bắt được.

## 9. Việc cần làm tiếp

Xem `TASK_TRACKER.md` §7. Phase 1 đã xong; việc kế tiếp là chờ xác nhận sang **Phase 2** (integrations YouTube Data API,
Google OAuth, AI gateway, video engine). Việc kỹ thuật còn nợ: bật mypy trong CI; rate limit đã có Redis
(`REDIS_URL`), chỉ cần đặt biến khi chạy nhiều instance.

## 9. Vận hành & diễn tập (Phase 5 vòng 8)

- `tools/ops_drill.py`: 20 hạng mục PASS/FAIL trên stack thật, ghi `ops-drill-report.json` (đã gitignore).
  Chạy: `sudo .venv/bin/python tools/ops_drill.py [--only BK|SEC|RDY|FR]`. Script tự đồng bộ credential
  dev và chờ readiness trước khi kiểm tra.
- Bài học khi viết script gọi Docker: `docker compose run` trong script **phải** có `-T` (nếu không sẽ
  treo chờ TTY) và nên thêm `--no-deps`; muốn container phụ có đủ env thì dùng `docker compose run -d`
  thay `docker run`; container → SMTP trên host phải dùng gateway của network
  (`docker network inspect byvia_default -f '{{(index .IPAM.Config 0).Gateway}}'`) vì `compose run`
  không nhận `--add-host`.
- Readiness không được để exception DB thoát ra ngoài: phải bắt và trả `503 database=error`
  (+`database_detail`), nếu không LB coi là lỗi ứng dụng.
- Khoá OAuth: `OAUTH_TOKEN_ENC_KEYS` (JSON map) + `oauth_connections.token_key_id`. Khi xoay, thêm khoá
  mới và đổi `OAUTH_TOKEN_ENC_KEY_ID`, **giữ** khoá cũ trong map đến khi không còn bản ghi tham chiếu.
- Workflow YAML hỏng không báo lỗi rõ: GitHub tạo run nhưng **0 job**, kết luận `failure`. Kiểm tra
  `GET /actions/runs/<id>/jobs` (total_count = 0 là dấu hiệu) và chạy `tests/unit/test_ci_workflow.py`.
- Bước `Verify lock files are in sync` phải tất định: `LOCK_CUTOFF` + `--exclude-newer` + `--upgrade`
  + `uv==0.14.0`, nếu không PyPI ra bản vá là CI đỏ dù không ai sửa code.
- Sau khi chạy `pytest`, mật khẩu role DB dev bị đặt lại → chạy
  `sudo .venv/bin/python tools/repair_dev_credentials.py` rồi restart api/worker.

## 10. Vận hành & hardening trước Phase 7 (vòng 8)

- `GET /metrics` (Prometheus text) và `GET /api/v1/admin/ops/status` + `POST /api/v1/admin/ops/maintenance`
  là bộ ba quan sát/điều khiển vận hành. Cờ bảo trì nằm ở bảng `ops_flags`; cache đọc trong
  `app/services/maintenance.py` **phải** bị xoá bằng `invalidate_cache()` sau khi admin đổi cờ, nếu không
  request vẫn đi qua trong vài giây (đã từng là lỗi H-2).
- Bốn bảng vận hành (`backup_runs`, `restore_drills`, `alert_deliveries`, `ops_flags`) **không** có
  `tenant_id` và không bật RLS. Nếu migration tạo chúng bằng superuser thì phải `ALTER TABLE ... OWNER TO
  app_migrator` (xem `0012_ops_table_ownership`) nếu không test cấm `BYPASSRLS`/ownership sẽ đỏ.
- Cảnh báo: `ALERT_CHANNELS` chọn kênh, cooldown theo `alert_deliveries` (cùng `alert.key` trong
  `ALERT_COOLDOWN_MINUTES` sẽ bị bỏ qua). Webhook ký HMAC body, header đúng là `X-BYVIA-Signature-256`.
  Khi viết drill/test dùng lại cùng alert key, đặt `ALERT_COOLDOWN_MINUTES=0`, đừng nới cooldown trong code.
- `tools/rls_rotate.py` xoay `RLS_SIGNING_KEY` theo 2 khoá; `prepare` từ chối ngoài `RLS_MAINTENANCE_WINDOW`
  (UTC) trừ khi `--force`. `tools/storage_policy.py` bật versioning + lifecycle và `verify` khôi phục thật
  theo `VersionId`.
- `tools/check_docs_consistency.py` so catalog bảng trong `DATABASE_SCHEMA.md` với `Base.metadata` của ORM
  (job `docs` phải `pip install -r backend/requirements.txt`). Thêm bảng/endpoint mà không cập nhật tài liệu
  sẽ làm CI đỏ — đây là chủ ý.
- CI lint phủ cả `tools/` (`ruff check backend tests tools`); viết script vận hành cũng phải qua ruff.
- Test suite local chạy đủ đường S3 bằng S3Mock:
  `TEST_S3_ENDPOINT=http://127.0.0.1:9090 TEST_S3_ACCESS_KEY=s3mock TEST_S3_SECRET_KEY=s3mock pytest`.
  Hai test rate-limit cần `TEST_REDIS_URL` (compose local không có Redis; CI có).

39. **Prometheus có hai chế độ cấu hình**: `web.yml` (không xác thực, chỉ bind `127.0.0.1`) và `web.generated.yml`
    (basic auth + TLS, sinh bằng `tools/render_prometheus_config.py`). File sinh ra nằm trong `.gitignore`; đừng commit
    hash/mật khẩu. Prometheus tự scrape chính nó nên phải có **mật khẩu gốc** (hash bcrypt không dùng lại được).
40. **Backup giám sát** dùng `tools/backup_observability.py` (snapshot API + tar + manifest SHA-256). Chạy trong service
    `obs-backup` vì cần mount `prometheus-data` và `infra/observability/data/alertmanager`. Luôn `--verify` trước khi
    `--restore`; `--restore` chỉ giải nén ra thư mục đích, không ghi vào volume đang chạy.
41. **`tools/iac_s3.py` không bao giờ xoá object** và không tắt versioning; `apply` chỉ sửa phần drift. Trước khi chạy
    `apply` lên bucket thật phải có phê duyệt của chủ dự án — mặc định chỉ chạy `plan`/`verify`.
42. **Workflow `Ops drill (staging)`** chạy theo lịch (02:00 UTC thứ Hai) trên runner GitHub, dựng stack bằng
    `docker compose` và chạy `tools/ops_drill.py`. Đừng thêm bước gọi dịch vụ trả phí vào workflow này.

### Compose không dùng `env_file` ⇒ biến phải khai báo tường minh (R-12)

`docker-compose.yml` cố ý không dùng `env_file: .env` để tránh đẩy secret vào mọi container. Hệ quả:
biến nào không nằm trong `environment` của service thì container **không thấy**, dù `.env` có giá trị.
Lỗi thật đã gặp: `backup`/`restore-drill` thiếu `BACKUP_DESTINATION` ⇒ scheduler fail mỗi lượt với
"BACKUP_DESTINATION rỗng", trong khi `tools/ops_drill.py` vẫn PASS vì gọi runner in-process với env
tường minh. Khi thêm tính năng đọc settings mới, phải thêm cả key vào service tương ứng và cập nhật
`tests/unit/test_compose_backup_env.py` (hoặc test audit compose tương tự).

### Restore drill: chỉ `ok` + `verified` mới là bằng chứng (R-13)

`restore_drills` là nguồn sự thật duy nhất cho "backup phục hồi được". Ba bất biến cần giữ:
(1) chỉ drill `status='ok'` và `verified=true` mới làm mới tuổi/cảnh báo (`restore_monitor`,
`byvia_restore_drill_stale`) — `failed`/`skipped` không được reset; (2) mỗi hàng phải có
`source_backup` (migration `0013`) để đối chiếu `backup_runs.run_id`; (3) drill chỉ thành công khi
`verify_restored_tree` xác nhận hash + kích thước + manifest nhất quán + không file thừa. Đổi một
trong ba phải sửa cả `tests/integration/test_restore_drill.py`, `test_restore_monitor.py` và
`test_metrics_endpoint.py`.
