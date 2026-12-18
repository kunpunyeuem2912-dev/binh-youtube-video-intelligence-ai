# Xác minh bảo mật cuối — PR #1

**Ngày:** 2026-12-18 · **Nhánh:** `phase-1-backend-foundation` · **Base:** `main` @ `f688264`
**Commit được xác minh:** `2df7df4` (vòng 3) — vòng 2: `4808c60`, vòng 1: `6be76d0`
**Phiên bản tài liệu:** v2 — thêm vòng 3 (đóng R-3, guard FORCE RLS, công cụ xoay khoá, migration `0007`)
**Môi trường:** PostgreSQL 16.16, Python 3.12.16 (image) / 3.13.15 (venv test), Docker Compose, Linux x86_64, không GPU
**Trạng thái PR #1:** **OPEN, chưa merge** (`mergedAt = null`). Phase 2 (frontend + 10 AI Agent) **chưa bắt đầu**.

Tài liệu này là bằng chứng chạy thật, không phải mô tả thiết kế. Mỗi hạng mục ghi rõ lệnh tái lập và kết quả đo được.
Chỗ nào chưa kiểm được vì thiếu credential/dịch vụ thì ghi rõ là **chưa kiểm**, không đánh PASS.

## 1. Bảng kết quả tổng hợp

| # | Hạng mục yêu cầu | Kết quả | Bằng chứng chính |
|---|---|---|---|
| 1 | Diff thực tế của toàn bộ thay đổi bảo mật trong PR #1 | **PASS** | 40 file bảo mật, `+5726/−2`; 6 migration, 10 hàm `app_*`, 25 policy; xem §2 |
| 2 | Kiểm thử thật trên PostgreSQL với ≥ 2 tenant và nhiều user | **PASS** | 2 tenant × 2 user (4 user); **37 test** trong `tests/isolation/test_final_verification.py` (37/37 PASS); toàn bộ **238 test → 236 passed, 2 skipped, 0 fail**; xem §3, §14 |
| 3 | User A không đọc/sửa/xoá dữ liệu user B | **PASS** | SQL: `SELECT/UPDATE/DELETE` xuyên tenant = 0 dòng, `INSERT` bị `WITH CHECK` chặn; API: 404/403; xem §4 |
| 4 | Worker không truy cập tenant ngoài phạm vi job | **PASS** | `app_worker` không context = 0 dòng; ký tenant A không thấy/không sửa B; xem §5 |
| 5 | Cơ chế `RLS_SIGNING_KEY`, chữ ký, thời hạn, chống giả mạo | **PASS** | 6 biến thể giả mạo → 0 dòng; hết hạn → 0 dòng; xoay khoá → chữ ký cũ chết; có `tools/rotate_rls_key.py`; xem §6, §14 |
| 6 | `app_migrator`, `app_worker`, owner và `BYPASSRLS` | **PASS** | Không role ứng dụng nào có `BYPASSRLS`; `app_migrator` (chủ 19 bảng) vẫn 0 dòng; xem §7 |
| 7 | Migration 0001–0007 trên DB trống + nâng cấp DB có dữ liệu | **PASS** | DB trống: **7 migration, rev 0007**, 20 bảng, 19 FORCE RLS, 25 policy; nâng cấp `0006→0007` và `0007→0006→0007`: 2 tenant/2 user/2 kênh giữ nguyên; xem §8, §14 |
| 8 | CI: test, lint, typecheck, build, security | **PASS** | ruff/mypy/bandit/pip-audit sạch, `docker compose build` OK, GitHub Actions 4/4 job xanh; xem §9 |
| 9 | Không có secret thật trong Git history, log, frontend, image | **PASS** | gitleaks 13 commit: no leaks; 0 hit pattern trong history; 0 hit trong log; image không chứa `.env`; xem §10 |
| 10 | Bảng PASS/FAIL kèm bằng chứng và commit hash | **PASS** | tài liệu này |
| 11 | Rủi ro Thấp/Trung bình đã xử lý hoặc có kiểm soát bù | **PASS** | R-3 **đã đóng** (`0007`); R-6 có **guard khởi động** fail-closed; R-1 có **công cụ xoay khoá**; xem §14 |

**Kết luận:** không còn lỗi **Critical/High** chưa xử lý trong phạm vi Phase 1 backend. Các rủi ro còn lại ở §11
đã ghi trong `SECURITY_PLAN.md` §18.3 và đều ở mức thấp hoặc cần điều kiện đặc biệt (lộ khoá ký, cần superuser).

## 2. Diff thay đổi bảo mật (hạng mục 1)

```
$ git diff --stat origin/main...HEAD | tail -1
96 files changed, 10656 insertions(+), 84 deletions(-)      # toàn bộ PR

$ git diff --stat origin/main...HEAD -- backend/migrations backend/app/core backend/app/db \
    backend/app/worker.py docker-compose.yml .github/workflows/ci.yml .env.example \
    tests/isolation tests/unit/test_compose_secrets.py tests/integration/test_runtime_role_guard.py tools
40 files changed, 5726 insertions(+), 2 deletions(-)        # phần bảo mật
```

| Nhóm | File | +/− | Nội dung bảo mật |
|---|---|---|---|
| Migration | `0002_rls.py` | +143 | Bật RLS, 16 policy, role `app_rw`/`app_auditor` |
| Migration | `0003_least_privilege.py` | +180 | Tách quyền `users`/`tenants`, cột `password_hash` bị cô lập |
| Migration | `0004_security_roles.py` | +511 | `app_auth`/`app_worker`/`app_migrator`/`app_definer`, hàm definer, `public.hmac` |
| Migration | `0005_force_rls.py` | +91 | `FORCE RLS` 18/18 bảng, thu hồi `CREATE` ngoài schema |
| Migration | `0006_identity_signing.py` | +579 | Chữ ký HMAC identity context, bỏ nhánh worker đọc mọi tenant, `app_rls_secret`, ghim role |
| Runtime | `backend/app/core/identity.py` | +75 | Sinh context đã ký (`user_context`, `worker_context`) |
| Runtime | `backend/app/db/session.py` | +64 | Ký context mỗi transaction; `session_scope(worker_tenant=...)` |
| Runtime | `backend/app/core/config.py` | +14 | `RLS_SIGNING_KEY`, `RLS_CONTEXT_TTL_SECONDS`, guard production |
| Runtime | `backend/app/db/deps.py` | +6/−6 | Kiểm tra membership **trước** khi đọc tenant (mã lỗi chính xác) |
| Hạ tầng | `docker-compose.yml` | +137 | Mỗi service chỉ nhận biến của mình, `MIGRATION_DATABASE_URL` rỗng ở api/worker |
| CI | `.github/workflows/ci.yml` | +5 | Sinh `RLS_SIGNING_KEY` ngẫu nhiên mỗi lần chạy (không hardcode) |
| Test | `tests/isolation/*` (9 file) | +1741 | Cách ly tenant, giả mạo GUC/chữ ký, quyền role, worker scope, SQL injection |
| Test | `tests/isolation/test_final_verification.py` | +576 | Kịch bản xác minh cuối 2 tenant × 2 user (31 test) |

Hunk cốt lõi (rút gọn, đầy đủ trong `git diff`):

```python
# backend/app/core/identity.py — ký context, khoá không đi vào DB session
def user_context(user_id, tenant_id, *, settings, ttl_seconds=None, now=None):
    exp = (now if now is not None else int(time.time())) + (
        ttl_seconds if ttl_seconds is not None else settings.RLS_CONTEXT_TTL_SECONDS)
    user, tenant = _canonical(user_id), _canonical(tenant_id)
    return {
        "app.user_id": user, "app.tenant_id": tenant, "app.identity_exp": str(exp),
        "app.identity_sig": _digest(settings, f"user:{user}:{tenant}:{exp}"),
    }
```

```sql
-- 0006: policy không còn tin GUC; mọi thứ đi qua hàm xác minh chữ ký
TENANT_MATCH = "(tenant_id = app_current_tenant_id() AND tenant_id IN (SELECT app_authorized_tenant_ids()))"
WORKER_MATCH = "(tenant_id = app_identity_verified_worker_tenant())"
-- app_identity_verified_worker_tenant(): session_user phải là app_worker, chữ ký HMAC đúng,
-- exp > now, tenant là UUID; sai bất kỳ điều kiện nào → NULL → 0 dòng.
```

## 3. Kịch bản kiểm thử trên PostgreSQL thật (hạng mục 2)

`tests/isolation/test_final_verification.py` seed bằng quyền quản trị rồi kiểm chứng bằng **credential thật của từng role**:

| Tenant | User | Role |
|---|---|---|
| A (`a1111111…`) | `owner-a@example.com` | owner |
| A | `analyst-a@example.com` | analyst |
| B (`b2222222…`) | `owner-b@example.com` | owner |
| B | `analyst-b@example.com` | analyst |

Dữ liệu mỗi tenant: 1 `channels`, 1 `background_jobs`.

```
$ .venv/bin/python -m pytest -q --junit-xml=/tmp/junit.xml
tests=232 failures=0 errors=0 skipped=2 time=60.95s
final_verification tests: 31
```

2 test skip là test Redis (cần `TEST_REDIS_URL`, CI có service Redis nên chạy đủ 201+).

## 4. User A không đọc/sửa/xoá dữ liệu của B (hạng mục 3)

| Kiểm chứng | Lệnh / test | Kết quả đo |
|---|---|---|
| Đọc xuyên tenant (SQL, `app_rw` + context ký của A) | `SELECT count(*) FROM channels WHERE tenant_id = B` | **0** (A: 1) |
| Sửa xuyên tenant | `UPDATE channels SET tenant_id = tenant_id WHERE tenant_id = B RETURNING 1` | **NULL** (0 dòng) |
| Xoá xuyên tenant | `DELETE FROM background_jobs WHERE tenant_id = B RETURNING 1` | **NULL** (0 dòng) |
| Ghi vào tenant B | `INSERT INTO channels (tenant_id, …) VALUES (B, …)` | `InsufficientPrivilegeError: new row violates row-level security policy` |
| Dữ liệu B còn nguyên sau các thao tác trên | `SELECT title FROM channels WHERE id = CHANNEL_B` bằng quyền quản trị | `Kênh của B` |
| Đọc dòng `users` của người khác | `SELECT count(*) FROM users WHERE id = USER_B1` (context A) | **0**; chính mình = 1 |
| Đọc `password_hash` | `SELECT password_hash FROM users` với `app_rw`, `app_auth`, `app_worker` | `permission denied for table users` (cả 3 role) |
| API: danh sách member | `GET /tenants/current/members` bằng token A | chỉ `owner-a@…`, `analyst-a@…` |
| API: sửa member của B | `PATCH /tenants/current/members/<id của B>` | **404** `MEMBER_NOT_FOUND` |
| API: xoá member của B | `DELETE /tenants/current/members/<id của B>` | **404** |
| API: token đúng chữ ký nhưng `tid` = tenant B | `GET /tenants/current` | **403** `MEMBERSHIP_INACTIVE` (không 5xx, không lộ dữ liệu) |
| Trong cùng tenant: analyst không quản trị | `PATCH /tenants/current`, `POST /tenants/current/invitations` bằng token analyst | **403** |

Chạy trực tiếp trên stack Docker (không phải môi trường test), 2 tenant + 4 user thật qua HTTP:

```
$ .venv/bin/python /tmp/live_verify.py
PASS  2 tenant khác nhau  1d2782c7 vs 3d068d63
PASS  user A2 vào tenant A  analyst
PASS  A chỉ thấy member tenant A  ['analyst-a-…', 'owner-a-…']
PASS  B chỉ thấy member tenant B  ['analyst-b-…', 'owner-b-…']
PASS  A không thấy member tenant B
PASS  A sửa member B → 404  404 MEMBER_NOT_FOUND
PASS  A xoá member B → 404  404
PASS  analyst A2 đổi tên workspace → 403  403
PASS  owner A đổi tên workspace A → 200  Live A renamed
PASS  /auth/me không lộ password/hash  200
PASS  A2 thấy tenant A trong danh sách workspace  ['ba0cb472', 'df2075fe']
PASS  A2 không thấy tenant B
KẾT QUẢ: PASS
```

**Ghi chú trung thực:** trong **cùng một tenant**, dữ liệu workspace (kênh, video, phân tích) được chia sẻ cho mọi
thành viên — đó là thiết kế sản phẩm, không phải lỗi. Cái bị chặn là: dữ liệu tenant khác, dòng `users` của người
khác, `password_hash`, và mọi hành động quản trị khi role không đủ.

## 5. Worker chỉ trong tenant của job (hạng mục 4)

| Kiểm chứng | Kết quả |
|---|---|
| `app_worker` không có context | `SELECT count(*) FROM channels` → **0** |
| Worker ký context tenant A | thấy 1 kênh A, **0** kênh B, **0** job B |
| Worker ký A, `UPDATE channels … WHERE tenant_id = B` | **0 dòng** (title B vẫn `Kênh của B`) |
| Worker ký A, `DELETE background_jobs WHERE tenant_id = B` | **0 dòng** (job B còn) |
| Chữ ký worker của A nhưng khai tenant B | **0 dòng** |
| Chữ ký worker hết hạn | **0 dòng** |
| `app_rw` dùng context worker / `app_worker` dùng context user | **0 dòng** cả hai chiều |
| Worker đọc `users`, `tenants`, `tenant_member_directory()`, `my_workspaces()` | `permission denied` |
| Worker gọi `app_authorized_tenant_ids()` | chạy được nhưng **rỗng** (không liệt kê được tenant) |
| Policy có còn nhánh `current_user = 'app_worker'`? | **Không**: 15 policy `tenant_isolation` + 4 policy `memberships` đều dùng `app_identity_verified_worker_tenant()` |

## 6. `RLS_SIGNING_KEY`, chữ ký, thời hạn, chống giả mạo (hạng mục 5)

Cơ chế: `app.identity_sig = HMAC-SHA256(key, "user:<user>:<tenant>:<exp>")`; DB xác minh bằng
`app_identity_verified_context()` (`SECURITY DEFINER`, chủ `app_definer`, `search_path = public, pg_temp`).
Khoá nằm ở env runtime **và** bảng `app_rls_secret` (`FORCE RLS`, **0 policy**, chủ `app_definer`).

| Biến thể tấn công | Kết quả |
|---|---|
| Không có `app.identity_sig` | 0 dòng, `app_identity_verified_user()` = `NULL` |
| Chữ ký bằng khoá khác | 0 dòng |
| Chữ ký của user A1 nhưng khai user A2 (replay) | 0 dòng |
| Chữ ký hợp lệ của A1 nhưng đổi `app.tenant_id` sang B | 0 dòng (channels/jobs) |
| Chữ ký đúng nhưng `exp` đã qua | 0 dòng |
| `exp` không phải số / user không phải UUID | 0 dòng (không 500) |
| Chữ ký đúng, trong hạn | thấy đúng dữ liệu của mình (1 kênh) |
| Xoay khoá trong `app_rls_secret` | chữ ký cũ → **0 dòng**, chữ ký bằng khoá mới → 1 dòng (chứng minh xoay khoá hoạt động) |
| Lệch khoá giữa tiến trình và DB | fail-closed: 0 dòng, **không** 500; có test `test_signing_key_matches_database_secret` chặn lệch |
| TTL | `RLS_CONTEXT_TTL_SECONDS=900`; context mới mỗi transaction (`db/session.py`) |

## 7. `app_migrator`, `app_worker`, owner và `BYPASSRLS` (hạng mục 6)

```
$ docker compose exec db psql -U postgres -d byvia -c "select rolname, rolsuper, rolbypassrls, rolcreaterole, rolcanlogin ..."
   rolname    | super | bypass | createrole | login
 app_auditor  | f     | t      | f          | f      <- NOLOGIN, dùng cho kiểm toán nội bộ (SYS-04)
 app_auth     | f     | f      | f          | t
 app_definer  | f     | t      | f          | f      <- NOLOGIN, chủ hàm definer (bắt buộc BYPASSRLS)
 app_migrator | f     | f      | f          | t
 app_rw       | f     | f      | f          | t
 app_worker   | f     | f      | f          | t
```

| Kiểm chứng | Kết quả |
|---|---|
| `pg_auth_members` giữa các role `app_*` | **0** (chỉ có 3 membership mặc định của `pg_monitor`) |
| Chủ bảng | `app_migrator`: 19 bảng; `app_definer`: `app_rls_secret` |
| `app_migrator` (chủ bảng) đọc `channels`/`users`/`tenants` | **0 / 0 / 0** (FORCE RLS có hiệu lực với chủ bảng) |
| `app_rw` tắt FORCE RLS | `ERROR: must be owner of table channels` |
| `app_worker` đọc `users` | `ERROR: permission denied for table users` |
| `app_rw`/`app_auth`/`app_worker`/`app_migrator` đọc `app_rls_secret` | `permission denied for table app_rls_secret` (cả 4) |
| `SET ROLE` sang role khác (16 tổ hợp) | `permission denied to set role` (16/16) |
| `postgres` (superuser, chủ database) đọc mọi thứ | **đọc được** — ranh giới tin cậy đã ghi ở `SECURITY_PLAN.md` §5.1; đây là lý do credential `postgres` chỉ có ở service `migrate` |

## 8. Migration 0001–0006 (hạng mục 7)

**DB trống** (`byvia_fresh_check`):

```
Running upgrade  -> 0001 … 0005 -> 0006, Identity context có chữ ký HMAC + worker chỉ trong tenant của job.
version_num = 0006 · tables = 20 · forced_rls = 19 · policies = 25 · hàm app_* = 10
```

**Nâng cấp DB đang có dữ liệu:** `downgrade 0005` → seed 2 tenant / 2 user / 2 kênh / 2 membership → `upgrade head`:

```
rev = 0006 · users = 2 · tenants = 2 · channels = 2 · app_rls_secret = 1
policy của channels = tenant_isolation (dùng app_current_tenant_id + app_identity_verified_worker_tenant)
```

**Downgrade/upgrade trên DB dev có dữ liệu thật** (đã làm ở vòng trước, ghi ở `SECURITY_PLAN.md` §18.2 mục 6):
dữ liệu giữ nguyên, policy/hàm được khôi phục đúng.

## 9. CI và build (hạng mục 8)

| Cổng | Lệnh | Kết quả |
|---|---|---|
| Test | `.venv/bin/python -m pytest -q` | **232 passed, 0 failed, 2 skipped** (60,95s) |
| Lint | `ruff check backend tests` | All checks passed |
| Format | `ruff format --check backend tests` | 74 files already formatted |
| Typecheck | `python -m mypy` | Success: no issues found in 41 source files |
| Security | `bandit -q -r backend/app -ll` | 0 issue |
| Dependency | `pip-audit -r backend/requirements.txt` | No known vulnerabilities found |
| Docs | `python tools/check_docs_consistency.py` | 1932 kiểm tra, nhất quán |
| Build | `docker compose build` | `byvia-api`, `byvia-worker`, `byvia-migrate` built |
| Runtime | `docker compose up -d` + `/health/ready` | `{"status":"ok","database":"ok","migrations":"0006"}` |
| CI | GitHub Actions (4 job: Backend, Docs, Security, Secret scan) | 4/4 success — xem bảng dưới |

| Run | Commit | Kết quả |
|---|---|---|
| [50266631281](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50266631281) | `6be76d0` | 4/4 job success |
| [50270963825](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50270963825) | `4808c60` | 4/4 job success — Backend `232 passed in 28.29s`, Docs consistency, Security (bandit + pip-audit), Secret scan (gitleaks) |

**Sự cố thật gặp trong vòng này:** chạy `pytest` đặt lại mật khẩu role cấp cluster (`F-8`), làm `api`/`worker` mất
kết nối (`password authentication failed for user "app_rw"`). Khắc phục bằng `sudo bash tools/align_db_role_passwords.sh`
rồi restart. Đây là vấn đề môi trường dev, đã ghi ở `SECURITY_PLAN.md` §17 và `AGENTS.md` #36.

## 10. Secret (hạng mục 9)

| Kiểm chứng | Lệnh | Kết quả |
|---|---|---|
| Quét toàn bộ lịch sử Git | `docker run --rm -v $PWD:/repo zricethezav/gitleaks:latest detect --source=/repo --log-opts="--all"` | `13 commits scanned`, **no leaks found** |
| Pattern thủ công (Google/OpenAI/GitHub/Slack/AWS/private key) | `git log -p --all \| grep -E "AIza…\|sk-…\|ghp_…\|xox[baprs]-…\|BEGIN … PRIVATE KEY\|AKIA…"` | **0 hit** |
| File `.env` có bị commit? | `git ls-files \| grep .env` | chỉ `.env.example`; `.env` bị `.gitignore:153` chặn |
| Secret trong log container | `docker compose logs api\|worker` grep giá trị `SECRET_KEY`, `RLS_SIGNING_KEY`, DSN có mật khẩu | **0 hit** cho cả hai service |
| Secret trong image | `docker compose exec api ls -a /app` | `alembic.ini app migrations requirements.txt` — **không có `.env`** |
| Secret trong env container | `docker compose exec api env` | Chỉ biến của service đó; `MIGRATION_DATABASE_URL` **rỗng**; `GEMINI_API_KEY`/`YOUTUBE_API_KEY`/`GOOGLE_OAUTH_CLIENT_SECRET` **rỗng** (chưa cấu hình) |
| Frontend | `frontend/` chỉ có `README.md` (Phase 0) | Không có mã nguồn, không có key; quy tắc "chỉ `VITE_*`, không token trong localStorage" đã ghi trong `frontend/README.md` |

Giá trị trong `.env` local: `SECRET_KEY`, `RLS_SIGNING_KEY`, `OAUTH_TOKEN_ENC_KEY` là chuỗi ngẫu nhiên sinh tại máy,
**không** nằm trong Git và không có trong image.

## 11. Rủi ro còn lại (không phải Critical/High)

| ID | Rủi ro | Mức | Giảm thiểu |
|---|---|---|---|
| R-1 | Lộ `RLS_SIGNING_KEY` → ký được mọi danh tính | Trung bình (cần lộ secret) | Secret runtime, không vào Git/image; `tools/rotate_rls_key.py` (kiểm tra quyền, cập nhật `app_rls_secret` trong transaction); gitleaks CI |
| R-2 | Replay context trong TTL 900s | Thấp | Context mới mỗi transaction; có thể giảm TTL |
| R-3 | ~~Với chữ ký hợp lệ cho tenant X, đọc được hàng `tenants` của X dù không phải thành viên~~ | **Đã đóng ở vòng 3** | Migration `0007` đòi membership, chỉ mở ngoại lệ cho tenant rỗng (đăng ký) và lời mời đang chờ. Đo lại: 0 dòng; xem §14 |
| R-4 | Chi phí xác minh chữ ký mỗi policy | Thấp | Đo ~0,05 ms/lần trên máy dev; có thể cache theo transaction |
| R-5 | `0006` cần credential mạnh để `CREATE OR REPLACE` hàm của `app_definer` | Thấp | Credential chỉ ở service `migrate`; migration kiểm tra quyền trước |
| R-6 | `app_migrator` là chủ bảng nên có thể `NO FORCE RLS` | Trung bình (cần credential) | Cô lập credential (F-1); **guard khởi động** từ chối phục vụ nếu có bảng `tenant_id` mất FORCE RLS (đã chứng minh bằng test) |
| R-7 | `pytest` đặt lại mật khẩu role cấp cluster (chỉ dev) | Thấp | `tools/align_db_role_passwords.sh` + `TEST_*_DB_PASSWORD` trùng `.env` |

## 12. Chưa kiểm được (và vì sao)

| Hạng mục | Lý do |
|---|---|
| Google OAuth + YouTube Analytics API | Chưa có `GOOGLE_OAUTH_CLIENT_ID/SECRET` thật; không tự ý dùng dịch vụ/credential ngoài phạm vi |
| Gemini thật | `GEMINI_API_KEY` rỗng; Phase 1 chưa gọi AI (AI gateway thuộc Phase 3) |
| Frontend | Phase 2 chưa bắt đầu (đúng yêu cầu); `frontend/` chỉ có README |
| 10 AI Agent | Chưa triển khai (Phase 2–5) |
| Tải/benchmark | Không có môi trường tải; chỉ đo chi phí hàm xác minh ở mức đơn lẻ |
| Hosting thật (Railway/Fly/… ) | Không triển khai ngoài máy local theo yêu cầu ngân sách 0 đồng |

## 13. Cách tái lập

```bash
# 1. Stack + migration
docker compose up -d --build
curl -s localhost:8000/api/v1/health/ready     # {"status":"ok",...,"migrations":"0006"}

# 2. Toàn bộ test (PostgreSQL thật, 2 tenant × 2 user trong test_final_verification)
python -m pytest -q                            # 232 passed, 2 skipped
python -m pytest tests/isolation/test_final_verification.py -v

# 3. Cổng chất lượng
ruff check backend tests && ruff format --check backend tests
python -m mypy && bandit -q -r backend/app -ll && pip-audit -r backend/requirements.txt
python tools/check_docs_consistency.py

# 4. Secret
docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:latest detect --source=/repo --log-opts="--all"

# 5. Migration trên DB trống
createdb byvia_fresh_check
MIGRATION_DATABASE_URL=postgresql+asyncpg://postgres:byvia@127.0.0.1:5432/byvia_fresh_check \
RLS_SIGNING_KEY=... APP_ENV=test python -m alembic upgrade head

# 6. Sau khi chạy pytest (đặt lại mật khẩu role), căn lại cho stack dev
sudo bash tools/align_db_role_passwords.sh && docker compose restart api worker
```

## 14. Vòng 3 — đóng R-3, guard FORCE RLS, xoay khoá (2026-12-18)

### 14.1 Thay đổi

| # | Thay đổi | File |
|---|---|---|
| 1 | `tenants_self_select/update` đòi membership; ngoại lệ: tenant rỗng (đăng ký), lời mời đang chờ | `backend/migrations/versions/0007_harden_tenants_visibility.py` |
| 2 | Guard khởi động: từ chối chạy nếu bảng `tenant_id` mất `FORCE ROW LEVEL SECURITY` | `backend/app/db/session.py` |
| 3 | Công cụ xoay khoá ký (kiểm tra superuser/`app_definer` trước khi ghi) | `tools/rotate_rls_key.py` |
| 4 | 6 test mới (tổng 37 test trong file xác minh) | `tests/isolation/test_final_verification.py` |

### 14.2 Kết quả đo

| Kiểm chứng | Lệnh / test | Kết quả |
|---|---|---|
| 37 test xác minh | `pytest tests/isolation/test_final_verification.py -q` | **37 passed, 0 failed, 0 skipped** |
| Toàn bộ suite | `pytest -q --junit-xml` | **238 test: 236 passed, 0 failed, 2 skipped** |
| R-3: đọc hàng `tenants` của B | context ký của A, `SELECT count(*) FROM tenants` | **0 dòng** (trước vòng 3: 1) |
| R-3: ghi hàng `tenants` của B | `UPDATE tenants SET name='hijacked' WHERE id=B` | **0 dòng**; tên B vẫn `Tenant B` |
| Đối chứng: tenant của chính mình | context A, `SELECT … WHERE id = A` | **1 dòng** (không chặn nhầm) |
| Định nghĩa policy | `pg_policies` của `tenants` | SELECT chứa `app_authorized_tenant_ids` + `app_tenant_has_no_members` + `app_invitation_allows_membership`; UPDATE chứa `app_authorized_tenant_ids` ở cả `qual` và `with_check` |
| Luồng thật không bị phá | API: register → invite → register → accept → login → members | 201/201/200/200/200, member đúng 2 |
| Guard FORCE RLS | bảng `zz_guard_probe(tenant_id)` không RLS → `verify_runtime_role()` | `RuntimeError` nêu tên bảng; bật FORCE RLS → trả `app_rw` |
| Không tạo object trong `public` | `CREATE TABLE` bằng `app_rw`/`app_auth`/`app_worker` | `permission denied` (3/3) |
| Xoay khoá | `python tools/rotate_rls_key.py` (DB test) | cập nhật `app_rls_secret` OK; chữ ký cũ/mới đúng hành vi |
| Migration DB trống | `alembic upgrade head` (DB mới `byvia_fresh2`) | **7 upgrade**, `rev=0007`, 20 bảng, 19 FORCE RLS, 25 policy, 10 hàm |
| Migration DB có dữ liệu | `0006→0007`, rồi `0007→0006→0007` | dữ liệu 2 user/2 tenant/2 kênh giữ nguyên, `app_rls_secret`=1; downgrade trả policy cũ |
| Stack thật | `docker compose restart` + `/health/ready` | `{"status":"ok","database":"ok","migrations":"0007"}` |
| Live API (2 tenant, 4 user) | script HTTP trên stack Docker | **12/12 PASS** |
| Lint / type / security | ruff, mypy, bandit, pip-audit | 0 lỗi |
| CI GitHub Actions | run [50277127300](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50277127300) trên `2df7df4` | **4/4 success** — Backend `238 passed in 84.27s`, Docs consistency, Security (bandit + pip-audit), Secret scan (gitleaks) |

### 14.3 Kết luận vòng 3

- **Critical/High: 0.**
- **R-3 đã đóng** — không còn đường đọc/ghi hàng `tenants` ngoài membership.
- **R-6 (Trung bình)** vẫn tồn tại về bản chất (role chủ bảng có thể tắt FORCE RLS) nhưng có kiểm soát bù đã
  chứng minh: api/worker **từ chối khởi động** khi phát hiện bảng mất FORCE RLS, nên không rò dữ liệu âm thầm.
- **R-1 (Trung bình)** là rủi ro "lộ secret" — không triệt tiêu bằng code; đã có công cụ + quy trình xoay khoá.

## 15. Final review trước merge (2026-12-18)

Rà soát toàn bộ PR #1 (`main...phase-1-backend-foundation`, 100 file, +12 040/−84) trước khi merge.

### 15.1 Kết quả rà soát

| # | Hạng mục | Cách kiểm | Kết quả |
|---|---|---|---|
| 1 | Toàn bộ diff | `git diff --stat/--name-status origin/main...HEAD`; quét pattern nguy hiểm trên dòng `+` (`eval`, `shell=True`, `verify=False`, `allow_origins=["*"]`, `pickle`, `md5`, key cứng, `BEGIN ... PRIVATE KEY`) | 100 file đều thuộc Phase 1; **0** pattern nguy hiểm (các hit còn lại là lệnh sinh khoá trong README, `print()` CLI của worker, mật khẩu test) |
| 2 | Migration 0001–0007 + rollback | `downgrade base` rồi `upgrade head` trên DB riêng | 7 migration đều có `downgrade`; rollback đủ chuỗi `0007→0001→base`: còn **1 bảng** (`alembic_version`), 0 policy, 0 hàm; upgrade lại: `rev=0007`, 20 bảng, 19 FORCE RLS, 25 policy, 10 hàm, 1 secret. Role `app_*` **không** bị drop (chủ đích, không mất dữ liệu người dùng khác) |
| 3 | RLS / tenant isolation / worker / migrator | Inventory `pg_policies` + thuộc tính role + test | 25 policy: **0** policy `USING (true)`, mọi `ALL`/`UPDATE` có cả `qual` và `with_check`, `INSERT` chỉ có `with_check`. 4 role login đều **không** superuser/BYPASSRLS/CREATEROLE; 0 membership chéo; 19 bảng thuộc `app_migrator`, `app_rls_secret` thuộc `app_definer` |
| 4 | CI + test bị bỏ qua | `gh run view` + grep `skip/xfail/only/continue-on-error` + `pyproject` addopts | run [50277595081](https://github.com/kunpunyeuem2912-dev/binh-youtube-video-intelligence-ai/actions/runs/50277595081) (head `e182849`) **4/4 success**, `238 passed` **0 skipped**. Không có `pytest.mark.skip/skipif/xfail`, không `.only`, không `continue-on-error`, `addopts` không lọc test. 2 skip ở local là test Redis có điều kiện (`TEST_REDIS_URL`) và **chạy đủ trên CI** |
| 5 | Thay đổi không liên quan / mã thừa / cấu hình | xem 10 file sửa, `git status`, file lớn, `docker compose config -q`, Dockerfile | Không có file lạ, không binary > 200KB, working tree sạch. `tools/check_docs_consistency.py` chỉ thêm tiền tố `RLS_` (không nới lỏng kiểm tra). `docker compose config` hợp lệ; image chạy `USER appuser` + `HEALTHCHECK`; `db` chỉ bind `127.0.0.1:5432`; `MIGRATION_DATABASE_URL` chỉ có ở service `migrate`, api/worker để rỗng |
| 6 | Secret / credential | gitleaks `--all` (17 commit), quét image, quét log, kiểm env runtime | **no leaks**; 3 image không có `.env`, không có key hardcode (chỉ `GPG_KEY` công khai của base image); log container **0** hit; `GEMINI_API_KEY`/`YOUTUBE_API_KEY`/`GOOGLE_OAUTH_CLIENT_SECRET`/`MIGRATION_DATABASE_URL` trong api đều **rỗng**; `.env` không bị track (`.gitignore`), đã `chmod 600` |

### 15.2 Phân loại

**Có thể merge:** toàn bộ 100 file; migration 0001–0007 (có rollback, round-trip sạch); RLS/worker/migrator; CI 4/4 xanh không skip; không secret.

**Cần sửa trước khi merge:** không có.

**Rủi ro theo dõi sau merge:**
1. **R-1** (TB) — lộ `RLS_SIGNING_KEY`: đã có `tools/rotate_rls_key.py`; khi lên production phải dùng secret manager, không dùng `.env` 644.
2. **R-6** (TB) — `app_migrator` sở hữu 19 bảng, có thể `NO FORCE RLS`: đã có guard khởi động fail-closed; production nên cấp credential migrate theo từng lần deploy.
3. **Khoá phụ thuộc** — `requirements.txt` dùng range (`>=x,<y`), chưa có lock file: nên thêm `pip-compile`/`uv.lock` ở Phase 2 để build tái lập.
4. **Compose có mật khẩu dev mặc định** (`${APP_DB_PASSWORD:-app_rw_dev_password}`): production phải override toàn bộ, không dựa vào default.
5. **Downgrade phá huỷ** — `downgrade base` xoá bảng (đúng bản chất migration tạo schema): production chỉ nên rollback từng revision có kế hoạch backup.
