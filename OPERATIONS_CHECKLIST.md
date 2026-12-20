# OPERATIONS_CHECKLIST — Kiểm thử vận hành BYVIA

Tài liệu này là **checklist vận hành có thể chạy lại** và là biên bản diễn tập thật trên stack
Docker (PostgreSQL 16, S3Mock, container API/worker/backup, SMTP server thật). Mọi hạng mục đều
có lệnh chạy và bằng chứng; không có hạng mục nào được đánh PASS bằng suy luận.

- Script: `tools/ops_drill.py` (20 hạng mục, in PASS/FAIL, ghi `ops-drill-report.json`, exit 1 nếu FAIL).
- Chạy toàn bộ: `sudo .venv/bin/python tools/ops_drill.py`
- Chạy một nhóm: `sudo .venv/bin/python tools/ops_drill.py --only BK` (nhóm: `BK`, `SEC`, `RDY`, `FR`)
- Test tự động tương ứng: `tests/integration/test_key_rotation.py`, `tests/integration/test_health.py`,
  `tests/integration/test_backup_scheduler.py`, `tests/integration/test_storage_readiness.py`.

## 0. Điều kiện tiên quyết

| Điều kiện | Cách kiểm tra |
|---|---|
| Docker daemon chạy | `docker info` |
| Stack dev đã lên | `docker compose up -d` (thêm `--profile s3` nếu cần S3Mock) |
| `.env` khớp credential role DB | `sudo .venv/bin/python tools/repair_dev_credentials.py` |
| `APP_ENV` khác `production` | script tự từ chối chạy nếu `APP_ENV=production` |
| Thư mục đích backup ngoài | `sudo mkdir -p backups-offsite && sudo chown 10001:10001 backups-offsite` |

`ops_drill.py` tự chạy bước chuẩn bị: `docker compose up -d db api worker` → đồng bộ credential →
recreate `api`/`worker` → chờ `/health/ready` = 200. Không có bước nào xoá dữ liệu.

## 1. Kết quả diễn tập (biên bản)

Lần chạy đầy đủ gần nhất: **20 PASS / 0 FAIL** (commit `3223fe9`, stack Docker thật).
Kiểm chứng tự động đi kèm: CI 4/4 job xanh, **326 test passed** (run `50410554952`).

| ID | Hạng mục | Kết quả | Bằng chứng |
|---|---|---|---|
| BK-0 | Tạo dữ liệu thật trước khi backup | PASS | analysis mock chạy hết 10 agent, `status=completed` |
| BK-1 | Backup tự động một lượt ra đích ngoài | PASS | `backup.ok`, run `byvia-20261218T…Z`, 2 object / 15.573 byte |
| BK-2 | Toàn vẹn bản backup (SHA-256 vs manifest) | PASS | 2/2 object khớp SHA-256 |
| BK-3 | Diễn tập restore trên DEV + so SHA-256 | PASS | `--verify-only` ok; restore 2 object vào thư mục mới, SHA-256 khớp manifest |
| BK-4 | Retention xoá bản quá hạn | PASS | run `2025-01-01` bị PRUNED, run trong hạn giữ nguyên |
| BK-5 | Backup sang S3 thật có SSE | PASS | 3 object trên `byvia-ops-drill`, `ServerSideEncryption=AES256` |
| SEC-1 | Quyền và dấu vết của `.env` | PASS | mode `0o600`, không bị `git ls-files` theo dõi, khớp `.gitignore` |
| SEC-2 | Không lộ secret trong log | PASS | quét 4 secret đang cấu hình trong log `api`/`worker`/`db`: không xuất hiện |
| SEC-3 | Xoay `SECRET_KEY` (JWT) | PASS | access token cũ → 401, đăng nhập lại → 200, khôi phục khoá cũ OK |
| SEC-4 | Xoay mật khẩu role DB | PASS | `ALTER ROLE app_rw` + cập nhật `.env` + restart: mật khẩu cũ bị từ chối, mật khẩu mới OK |
| SEC-5 | Xoay `RLS_SIGNING_KEY` | PASS | chưa đồng bộ DB → API không trả dữ liệu (fail closed); đồng bộ xong → thấy lại analysis |
| SEC-6 | Xoay khoá mã hoá token OAuth | PASS | keyring: token mã hoá bằng `v1` vẫn giải mã sau khi chuyển sang `v2` (chạy trong container) |
| RDY-1 | Readiness 3 tầng khi hệ thống khoẻ | PASS | `200 {"status":"ok","database":"ok","migrations":"0009","storage":"ok"}` |
| RDY-2 | Readiness khi Database dừng | PASS | `docker compose stop db` → `503 database=error`; DB lên lại → 200 |
| RDY-3 | Readiness khi bucket không tồn tại | PASS | `503 storage=error`, `storage_detail` nêu đúng tên bucket |
| RDY-4 | Readiness khi storage không truy cập được | PASS | endpoint S3 đóng → `503 storage=error` có detail |
| FR-1 | Worker dừng/khởi động lại: job không mất | PASS | job `queued` khi worker tắt → `completed` với 10/10 artifact sau khi worker lên |
| FR-2 | Storage lỗi khi đọc báo cáo | PASS | `503 STORAGE_UNAVAILABLE` (không phải 404) |
| FR-3 | Backup lỗi: log + cảnh báo | PASS | exit 1, log `backup.failed`, cảnh báo `email.console` |
| FR-4 | Backup lỗi: email cảnh báo qua SMTP thật | PASS | SMTP server thật nhận mail `[BINH YOUTUBE] Backup thất bại — byvia-…` |

## 2. Quy trình xoay khoá (đã kiểm chứng)

### 2.1 `SECRET_KEY` (ký JWT)

1. Sinh khoá mới: `python -c "import secrets;print(secrets.token_urlsafe(48))"`.
2. Cập nhật `SECRET_KEY` trong `.env` (giữ file mode `600`).
3. `docker compose up -d --force-recreate api worker` → chờ `/health/ready` = 200.
4. Hệ quả đã kiểm chứng: access token cũ trả `401`; refresh token (opaque, hash trong DB) vẫn dùng
   được nên người dùng không phải đăng nhập lại bằng mật khẩu; link đặt lại mật khẩu cũ hết hiệu lực.

### 2.2 Mật khẩu role database

1. `ALTER ROLE app_rw PASSWORD '<mật khẩu mới>'` (làm lần lượt `app_auth`, `app_worker`, `app_migrator`).
2. Cập nhật `APP_DB_PASSWORD` (và DSN liên quan) trong `.env`.
3. `docker compose up -d --force-recreate api worker`.
4. Kiểm chứng: mật khẩu cũ bị `InvalidPasswordError`, mật khẩu mới kết nối được, readiness 200.
5. Lặp lại cho `app_auth`, `app_worker`; sau cùng chạy `tools/repair_dev_credentials.py` để đồng bộ
   toàn bộ về `.env` (chỉ dùng cho môi trường dev).

### 2.3 `RLS_SIGNING_KEY` (ký identity context)

1. Sinh khoá mới ≥ 32 ký tự, cập nhật `.env`.
2. **Bắt buộc** đồng bộ xuống database trong cùng đợt:
   ```sql
   INSERT INTO app_rls_secret (id, secret) VALUES (1, convert_to('<khoá mới>', 'UTF8'))
   ON CONFLICT (id) DO UPDATE SET secret = EXCLUDED.secret, updated_at = now();
   ```
3. `docker compose up -d --force-recreate api worker`.
4. Hành vi đã kiểm chứng: nếu bỏ bước 2, API **không trả dữ liệu** (policy RLS trả 0 dòng) chứ không
   rò dữ liệu; sau bước 2 dữ liệu trở lại bình thường. Vì vậy xoay khoá là thao tác có downtime ngắn,
   phải thực hiện trong cửa sổ bảo trì và kiểm tra `/health/ready` + một truy vấn danh sách.

### 2.4 `OAUTH_TOKEN_ENC_KEY` (mã hoá token Google)

`OAUTH_TOKEN_ENC_KEYS` giữ **nhiều** khoá theo id; `OAUTH_TOKEN_ENC_KEY_ID` là khoá dùng để mã hoá mới.

1. Thêm khoá mới vào map, đổi id đang dùng:
   ```dotenv
   OAUTH_TOKEN_ENC_KEYS={"v1":"<base64 32 byte cũ>","v2":"<base64 32 byte mới>"}
   OAUTH_TOKEN_ENC_KEY_ID=v2
   ```
2. Restart API. Token cũ vẫn giải mã được vì `oauth_connections.token_key_id` chỉ ra khoá đã dùng.
3. Sau khi mọi bản ghi đã được mã hoá lại bằng `v2` (hoặc sau thời gian lưu trữ), xoá `v1` khỏi map.
4. Hành vi đã kiểm chứng: xoá khoá còn được tham chiếu → lỗi rõ ràng
   `không giải mã được token: đã thử khoá [...]`, không trả dữ liệu rác.
5. Production: `OAUTH_TOKEN_ENC_KEY_ID` phải nằm trong `OAUTH_TOKEN_ENC_KEYS`, nếu không API từ chối
   khởi động (`validate_for_startup`).

## 3. Runbook sự cố

| Sự cố | Dấu hiệu | Hành động |
|---|---|---|
| DB không sẵn sàng | `/health/ready` → `503`, `database=error`, `database_detail` | Kiểm tra container `db`, dung lượng đĩa, `pg_stat_activity`; API tự phục hồi khi DB lên lại |
| Storage lỗi | `503`, `storage=error` + `storage_detail` | Tạo bucket/khôi phục quyền; xoá cache bằng restart API nếu cần đo lại ngay |
| Worker chết | Analysis kẹt `queued`/`running` | `docker compose up -d worker`; job còn trong DB nên được nhận lại; quá `ANALYSIS_STALE_MINUTES` thì sweeper đánh dấu lại |
| Backup thất bại | log `backup.failed`, email/webhook cảnh báo, `last_status.json`, `byvia_backup_runs_total{status="failed"}` | Sửa đích (bucket/quyền/đĩa), chạy lại `python -m app.backup_worker --once` |
| Backup quá cũ | `byvia_backup_stale 1`, cảnh báo `backup.stale` | Xem `GET /api/v1/admin/ops/status`, kiểm tra scheduler `BACKUP_ENABLED`, chạy backup tay |
| Cần nâng cấp schema | cần chặn ghi trong lúc migrate | `POST /api/v1/admin/ops/maintenance {"enabled": true, "minutes": 15, "reason": "..."}`; route nghiệp vụ trả `503 MAINTENANCE_MODE`, health/metrics vẫn 200 |
| Nghi lộ khoá | log bất thường, cảnh báo CI secret-scan | Xoay theo §2, thu hồi refresh token (`refresh_tokens`), kiểm tra `audit_logs` |
| Mất storage | báo cáo 503 | Restore theo §4 rồi mở lại traffic |

## 4. Diễn tập restore (định kỳ)

```bash
# 1. Chọn bản backup mới nhất ở đích ngoài
ls -1 backups-offsite | tail -1

# 2. Kiểm tra toàn vẹn trước khi restore
.venv/bin/python tools/restore_storage.py --src backups-offsite/<run> --verify-only

# 3. Restore vào thư mục tạm để đối chiếu (không ghi đè dữ liệu đang phục vụ)
STORAGE_LOCAL_DIR=/tmp/restore-drill .venv/bin/python tools/restore_storage.py --src backups-offsite/<run>

# 4. So SHA-256 với manifest (BK-3 trong ops_drill làm tự động bước này)
```

Khuyến nghị: chạy `--verify-only` hàng tuần, restore thật vào thư mục tạm hàng tháng, và ghi lại
thời gian hoàn thành để biết RTO thực tế.

### 4.1 Diễn tập tự động (`app.restore_drill_worker`)

Đặt `RESTORE_DRILL_ENABLED=true` để worker chạy drill theo `RESTORE_DRILL_INTERVAL_HOURS` (mặc định 168h):
tải bản backup mới nhất từ đích ngoài, so SHA-256 từng object với manifest, ghi `restore_drills`, gửi
cảnh báo khi lệch, và giữ `RESTORE_DRILL_KEEP_DIRS` thư mục tạm. Production bị chặn trừ khi đặt
`RESTORE_DRILL_ALLOW_PRODUCTION=true` (tránh tải dữ liệu thật về máy không được phép).

```bash
docker compose run --rm --no-deps worker python -m app.restore_drill_worker --once
```

Kết quả xem ở `GET /api/v1/admin/ops/status` (mục `restore_drill`) hoặc metrics
`byvia_restore_drill_last_objects_verified`.

## 5. Lỗi phát hiện trong diễn tập và cách khắc phục

| # | Lỗi | Mức | Khắc phục |
|---|---|---|---|
| 1 | `/health/ready` trả `500 INTERNAL_ERROR` khi DB dừng (đúng ra phải `503`) | Cao | `health.py`: bọc kiểm tra DB trong `try/except`, trả `503 database=error` + `database_detail`; thêm test hồi quy |
| 2 | Xoay `OAUTH_TOKEN_ENC_KEY` làm mất toàn bộ token đã lưu (chỉ hỗ trợ một khoá) | Cao | Thêm keyring `OAUTH_TOKEN_ENC_KEYS` + giải mã theo `token_key_id`; test với PostgreSQL thật |
| 3 | `ops_drill` treo khi chạy `docker compose run` trong script (thiếu `-T`) | Trung bình | Thêm `-T --no-deps` và `stdin=DEVNULL` |
| 4 | Container API phụ không lên khi dùng `docker run` trần (thiếu env) | Trung bình | Dùng `docker compose run -d --no-deps` để kế thừa env của service `api` |
| 5 | Không gửi được email cảnh báo từ container tới SMTP trên host | Trung bình | Dùng gateway của docker network (`docker network inspect … .Gateway`) thay cho `--add-host` |
| 6 | Khoá RLS xoay mà chưa đồng bộ DB → API trả danh sách rỗng (im lặng) | Trung bình | Ghi rõ trong runbook §2.3 + kiểm thử fail-closed; đề xuất Phase 7 thêm cảnh báo khi số dòng bất thường |
| 7 | Test cũ kỳ vọng `InvalidTag` từ `decrypt_secret` | Thấp | Cập nhật test: lỗi giải mã là `ValueError` có thông điệp nêu khoá đã thử |
| 8 | Bước CI `Verify lock files are in sync` đỏ dù không ai sửa gì (PyPI ra `boto3 1.45.4`, `starlette 1.11.1`) | Cao | CI dùng `LOCK_CUTOFF=2026-12-15` + `--exclude-newer` + `--upgrade` + `uv==0.14.0`; regenerate lock |
| 9 | Commit sửa CI làm hỏng indent YAML → run không có job nào (đỏ im lặng) | Cao | Sửa YAML; thêm `tests/unit/test_ci_workflow.py` parse workflow và bắt buộc cấu hình lock tất định |

Không có lỗi nào bị bỏ qua: cả 7 lỗi đều đã sửa hoặc đã ghi thành rủi ro có hành động.

## 6. Việc chưa làm (chuyển Phase 7)

- Kiểm thử tải/độ trễ readiness dưới tải cao.
- Đưa `ops_drill.py` vào lịch chạy định kỳ trên staging (hiện chạy tay trước mỗi lần phát hành).
- IaC cho bucket production (Terraform/OpenTofu) thay vì chạy `tools/storage_policy.py` bằng tay.
- Dashboard Grafana dựng sẵn (hiện chỉ có endpoint `/metrics`).

## 7. Vòng hardening trước Phase 7 — đã làm và kiểm chứng (2026-12-19)

| Hạng mục | Công cụ / endpoint | Bằng chứng chạy thật |
|---|---|---|
| Metrics Prometheus | `GET /metrics` (`METRICS_ENABLED`, `METRICS_TOKEN`) | `byvia_backup_runs_total{status="failed"} 3`, `byvia_backup_age_seconds 520.28`, `byvia_backup_stale 0`, `byvia_restore_drill_last_objects_verified 2` |
| Cảnh báo đa kênh | `app/services/alerting.py`, `alert_deliveries` | Email SMTP thật nhận được (drill FR-4); webhook ký `X-BYVIA-Signature-256` kiểm bằng test tích hợp; cooldown đọc từ DB |
| Diễn tập restore tự động | `app/restore_drill_worker.py` | Drill thật: "2 object khớp SHA-256 trong 0.0s" |
| Cửa sổ bảo trì | `POST /api/v1/admin/ops/maintenance` + middleware | Bật cờ → request kế tiếp trả `503 MAINTENANCE_MODE` + `Retry-After: 300`; `/health/ready` 503; `/metrics` 200; tắt cờ → 200 ngay |
| Trạng thái vận hành | `GET /api/v1/admin/ops/status` | Trả backup gần nhất, drill, storage, cảnh báo, cờ bảo trì; chỉ platform admin |
| Xoay `RLS_SIGNING_KEY` 2 khoá | `tools/rls_rotate.py` | `plan` khớp fingerprint; `verify` chấp nhận cả 2 khoá; `prepare` ngoài cửa sổ bị từ chối và không đổi khoá |
| Versioning + lifecycle bucket | `tools/storage_policy.py` | `apply` + `verify` trên S3Mock: 8 PASS / 0 FAIL, khôi phục đúng phiên bản cũ theo `VersionId` |
| Diễn tập vận hành đầy đủ | `tools/ops_drill.py` | **20 PASS / 0 FAIL** (BK-0…5, SEC-1…6, RDY-1…4, FR-1…4) |
| Chống lệch tài liệu | `tools/check_docs_consistency.py` | 2736 kiểm tra, gồm so catalog bảng với `Base.metadata` của ORM |

### 7.1 Lỗi phát hiện trong vòng này

| # | Lỗi | Mức | Khắc phục |
|---|---|---|---|
| 10 | Bảng vận hành của migration `0010` thuộc `postgres` (superuser) thay vì `app_migrator` → test RLS đỏ | Cao | Migration `0012_ops_table_ownership` + test hồi quy trong `tests/integration/test_migrations.py` |
| 11 | Cache cờ bảo trì 10 giây nằm trong `main.py` nên bật cờ qua API vẫn cho request đi qua | Cao | Cache chuyển vào `app/services/maintenance.py` + `invalidate_cache()`; test "bật cờ → chặn ngay" |
| 12 | Header chữ ký webhook viết sai `X-BYYA-Signature-256` | Trung bình | Đổi thành `X-BYVIA-Signature-256` (code, test, `.env.example`, `SECURITY_PLAN.md`) |
| 13 | FR-3 và FR-4 dùng chung alert key nên lượt thứ hai bị cooldown, drill báo FAIL sai | Trung bình | Drill đặt `ALERT_COOLDOWN_MINUTES=0`; cooldown vẫn được kiểm chứng riêng bằng test tích hợp |
| 14 | `.env.example` thiếu 17 biến mới (alert/metrics/maintenance/restore drill) | Trung bình | Bổ sung vào `.env.example` + bảng biến trong `SECURITY_PLAN.md` |
| 15 | Tài liệu chưa có 4 bảng vận hành và 3 endpoint mới | Trung bình | Cập nhật `DATABASE_SCHEMA.md` (22 bảng), `API_SPECIFICATION.md` (51 endpoint); thêm kiểm tra catalog ↔ ORM |

## 8. Runbook giám sát (Prometheus + Alertmanager + Grafana) — Phase 7

### 8.1 Kiểm tra nhanh (mỗi ca trực)

```bash
docker compose --profile obs ps                        # 3 container obs phải Up
curl -s http://127.0.0.1:9091/-/ready                  # Prometheus ready
curl -s http://127.0.0.1:9091/api/v1/targets \
  | python3 -c "import json,sys;[print(t['labels']['job'],t['health']) for t in json.load(sys.stdin)['data']['activeTargets']]"
curl -s http://127.0.0.1:9091/api/v1/alerts | python3 -m json.tool   # cảnh báo đang chờ/bắn
curl -s http://127.0.0.1:9093/api/v2/alerts | python3 -m json.tool   # Alertmanager đã nhận
```

Nếu `byvia-api` không `up`: kiểm tra container `api`, `GET /metrics` trực tiếp, rồi xem log.

### 8.2 Ý nghĩa cảnh báo và bước đầu tiên

| Alert | Nghĩa | Bước đầu tiên |
|---|---|---|
| `ByviaApiDown` | Prometheus không scrape được API | `docker compose ps api`; `curl -s localhost:8000/metrics`; xem log `api` |
| `ByviaDatabaseDown` | `SELECT 1` lỗi | `docker compose ps db`; `pg_isready`; kiểm tra đĩa `df -h` |
| `ByviaStorageDown` | bucket/thư mục không dùng được | `GET /health/ready` xem `storage_detail`; kiểm tra `STORAGE_*`, quyền, dung lượng |
| `ByviaMetricsCannotReadDatabase` | `/metrics` không đọc được bảng vận hành | Thường đi kèm DB down; xem log `metrics.db_collect_failed` |
| `ByviaBackupStale` | backup quá cũ hoặc chưa có bản nào | `docker compose --profile backup run --rm backup python -m app.backup_worker --once` |
| `ByviaBackupFailures` | có lượt backup lỗi trong 1h | Đọc `backup_runs.error`, log `backup.failed`; sửa nguyên nhân rồi chạy lại |
| `ByviaBackupSlow` | lượt gần nhất > 30 phút | Kiểm tra dung lượng và băng thông tới đích ngoài |
| `ByviaRestoreDrillOverdue` | `byvia_restore_drill_stale == 1` (chưa có drill thành công trong `RESTORE_DRILL_MAX_AGE_HOURS`, mặc định 240h) | Bật `RESTORE_DRILL_ENABLED=true`, kiểm tra đích backup rồi chạy drill tay |
| `ByviaRestoreDrillFailed` | drill thất bại trong 24h | **Coi là sự cố dữ liệu**: kiểm tra bản backup, chạy `tools/restore_storage.py --verify-only` |
| `ByviaApiHighErrorRate` | >5% request 5xx trong 10 phút | Xem log `http.request` theo `status`/`route`, log exception |
| `ByviaApiSlowP95` | p95 > 1.5s | So `byvia_db_probe_duration_seconds`, storage probe, AI gateway |
| `ByviaApiInFlightSaturation` | >50 request đồng thời | Kiểm tra job nặng/backlog; cân nhắc scale |
| `ByviaMetricsCardinalityOverflow` | chạm trần series HTTP | Xem route mới, nâng `MAX_SERIES` nếu cần |
| `ByviaAlertDeliveryFailures` | kênh cảnh báo của app lỗi | Kiểm tra SMTP/webhook/Slack — mất kênh này là mất người trực |

### 8.3 Sau sự cố

1. Xác nhận `byvia_db_up`, `byvia_storage_up` về 1 và `up{job="byvia-api"}` = 1.
2. Xác nhận cảnh báo chuyển `inactive` (`/api/v1/alerts`).
3. Nếu sự cố liên quan dữ liệu: chạy `tools/ops_drill.py` và drill restore trước khi mở lại dịch vụ.
4. Ghi lại thời điểm, alert name, hành động vào log sự cố của tổ chức.

### 8.4 Giới hạn đã biết

- Prometheus giữ dữ liệu 15 ngày (`--storage.tsdb.retention.time=15d`); cần lịch sử dài hơn thì tăng retention hoặc đẩy sang remote storage.
- Metric request nằm trong tiến trình API: chỉ chính xác khi chạy **một** uvicorn worker.
- Alertmanager mặc định không gửi đi đâu (receiver rỗng) — phải nối webhook/email của bạn.

### 8.5 Sự cố hay gặp: API mất kết nối DB sau khi chạy test suite

Test tích hợp dùng chung cluster Postgres dev và **đặt lại mật khẩu role** (`app_rw`, `app_auth`,
`app_worker`, `app_migrator`). Sau khi chạy `pytest`, API/worker đang chạy bằng `.env` sẽ báo
`password authentication failed`. Khắc phục:

```bash
sudo .venv/bin/python tools/repair_dev_credentials.py   # đồng bộ mật khẩu role + khoá RLS theo .env
docker compose restart api worker
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/health/ready   # 200
```

Triệu chứng trên monitoring: `byvia_db_up 0`, `ByviaDatabaseDown` firing, trong khi container `db`
vẫn `healthy`. Đây là lỗi môi trường dev, **không** phải sự cố dữ liệu production.

### 8.6 Diễn tập: kiểm chứng Alertmanager gửi cảnh báo thật (không cần credential)

Mục tiêu: chứng minh chuỗi Prometheus → Alertmanager → kênh nhận hoạt động, không dùng webhook giả.

```bash
# 1. Sink cục bộ trong cùng mạng docker (chỉ để kiểm thử)
docker run -d --rm --name byvia-alert-sink --network byvia_default \
    -v "$PWD/tools:/tools:ro" python:3.12-slim python /tools/alert_sink.py --port 9099

# 2. Render cấu hình trỏ vào sink (http nội bộ nên phải bật cờ cho phép)
ALERTMANAGER_WEBHOOK_URL=http://byvia-alert-sink:9099/hook \
ALERTMANAGER_ALLOW_INSECURE_HTTP=true \
    python3 tools/render_alertmanager_config.py
docker compose --profile obs up -d --force-recreate alertmanager

# 3. Kiểm cấu hình rồi chờ một cảnh báo thật (hoặc bắn tay)
docker compose --profile obs run --rm --entrypoint amtool alertmanager \
    check-config /etc/alertmanager/alertmanager.generated.yml
docker exec byvia-alertmanager-1 amtool --alertmanager.url=http://localhost:9093 \
    alert add byvia_manual_check severity=warning note="diễn tập"

# 4. Đọc payload nhận được
docker logs byvia-alert-sink | tail -3
```

Kết quả đã đạt (2025-12-19): sink nhận `firing` + `resolved` cho `ByviaBackupStale`,
`firing` + `resolved` cho `ByviaStorageDown`.

Dọn dẹp: `docker stop byvia-alert-sink`, xoá `infra/observability/alertmanager/alertmanager.generated.yml`,
rồi `docker compose --profile obs up -d --force-recreate alertmanager` (quay về receiver rỗng).

### 8.7 Diễn tập: cảnh báo khi storage mất kết nối

```bash
# Chuẩn bị: API dùng S3 trỏ vào s3mock
docker compose --profile s3 up -d s3mock
STORAGE_BACKEND=s3 STORAGE_S3_BUCKET=byvia-dev STORAGE_S3_ENDPOINT=http://s3mock:9090 \
STORAGE_S3_ACCESS_KEY=test STORAGE_S3_SECRET_KEY=test \
    docker compose up -d --force-recreate api
curl -s -X PUT http://127.0.0.1:9090/byvia-dev      # tạo bucket nếu chưa có
curl -s http://127.0.0.1:8000/metrics | grep '^byvia_storage_up '   # = 1

# Gây sự cố
docker stop byvia-s3mock-1
sleep 30; curl -s http://127.0.0.1:8000/metrics | grep '^byvia_storage_up '  # = 0
curl -s http://127.0.0.1:8000/health/ready          # 503 (storage: error)
sleep 150; curl -s http://127.0.0.1:9093/api/v2/alerts   # ByviaStorageDown active

# Hồi phục
docker start byvia-s3mock-1
curl -s -X PUT http://127.0.0.1:9090/byvia-dev      # s3mock mất dữ liệu sau restart
sleep 60; curl -s http://127.0.0.1:8000/metrics | grep '^byvia_storage_up '  # = 1
docker compose up -d --force-recreate api           # trả API về STORAGE_BACKEND=local trong .env
```

Lưu ý: `byvia_storage_up` có cache `STORAGE_HEALTH_CACHE_SECONDS` (mặc định 15s) nên số liệu đổi
sau tối đa 15 giây; luật `ByviaStorageDown` cần 2 phút ở trạng thái lỗi mới chuyển `firing`.

## 8.8 Prometheus có xác thực + TLS

Mục tiêu: không ai query/xoá được dữ liệu giám sát khi chưa xác thực; giao thông trên dây được mã hoá.

1. Sinh cấu hình (xem `infra/observability/README.md` §12):
   `python3 tools/render_prometheus_config.py` với `PROMETHEUS_BASIC_AUTH_USER`,
   `PROMETHEUS_BASIC_AUTH_PASSWORD`, `PROMETHEUS_BASIC_AUTH_PASSWORD_HASH`,
   `PROMETHEUS_TLS_CERT_FILE`, `PROMETHEUS_TLS_KEY_FILE`.
2. Trong `.env`: `PROMETHEUS_CONFIG_FILE=prometheus.generated.yml`,
   `PROMETHEUS_WEB_CONFIG_FILE=web.generated.yml`, `PROMETHEUS_BASIC_AUTH_ENABLED=true`,
   `PROMETHEUS_DATASOURCE_URL=https://prometheus:9090`.
3. `docker compose --profile obs up -d --force-recreate prometheus grafana`.
4. Kiểm tra:

```bash
TOKEN=$(printf '%s' "$PROM_USER:$PROM_PASSWORD" | base64 -w0)
curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1:9091/-/ready                      # 401
curl -sk -o /dev/null -w '%{http_code}\n' -H "Authorization: Basic $TOKEN" \
  https://127.0.0.1:9091/-/ready                                                              # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9091/-/ready                         # 400
curl -sk -H "Authorization: Basic $TOKEN" https://127.0.0.1:9091/api/v1/targets \
  | jq -r '.data.activeTargets[] | "\(.labels.job) \(.health)"'
```

5. Kỳ vọng: 401 / 200 / 400; cả `byvia-api` và `prometheus` đều `up`; Grafana datasource health `OK`.

Lưu ý: bật `--web.enable-admin-api` là điều kiện để snapshot backup hoạt động; không mở Prometheus
ra ngoài khi chưa bật xác thực. Chứng chỉ tự ký chỉ dùng trong dev (`PROMETHEUS_TLS_SKIP_VERIFY=true`).

## 8.9 Backup và phục hồi dữ liệu giám sát

Mục tiêu: mất máy vẫn dựng lại được lịch sử metric và silence.

1. Chạy backup: `docker compose --profile obs --profile obs-backup run --rm --no-deps obs-backup`.
2. Kiểm toàn vẹn: `python3 tools/backup_observability.py --verify /backups/manifest-<ts>.json`.
3. Phục hồi thử vào thư mục tách biệt:
   `python3 tools/backup_observability.py --restore /backups/manifest-<ts>.json --dest /tmp/restore`.
4. Kỳ vọng: `/tmp/restore/snapshots/<snapshot>/...` và `/tmp/restore/alertmanager/{nflog,silences}`.
5. Phục hồi thật (Prometheus): dừng service → chép thư mục snapshot vào `/prometheus/snapshots/`
   → khởi động lại với `--storage.tsdb.path=/prometheus` (hoặc dùng `promtool tsdb` để tạo block).
6. Phục hồi thật (Alertmanager): dừng service → giải nén `alertmanager/` vào `/alertmanager` → khởi động lại.
7. Ghi kết quả (thời điểm, kích thước, thời gian phục hồi) vào biên bản diễn tập.

## 8.10 IaC bucket S3 production (kiểm drift)

Mục tiêu: cấu hình bucket không bị lệch âm thầm.

```bash
export S3_BUCKET=<bucket-prod> S3_REGION=<region>
python3 tools/iac_s3.py plan     # xem lệch
python3 tools/iac_s3.py apply    # áp dụng phần lệch (không xoá object)
python3 tools/iac_s3.py verify   # exit 1 nếu còn drift → dùng trong cron/CI
```

Kiểm soát bắt buộc: versioning bật, mã hoá mặc định (SSE-S3 hoặc SSE-KMS), block public access
đủ 4 cờ, lifecycle `abort-incomplete-multipart` 7 ngày và `expire-noncurrent-versions` 30 ngày,
bucket policy `DenyInsecureTransport`. Công cụ **không** xoá object, không đổi tên bucket,
không tắt versioning.

## 8.11 Diễn tập định kỳ trên staging

- Workflow `.github/workflows/ops-drill.yml` chạy 02:00 UTC thứ Hai hằng tuần (và `workflow_dispatch`):
  dựng stack bằng docker compose, chờ `/health/ready` = 200, chạy `tools/ops_drill.py`,
  lưu `ops-drill-report.json` (30 ngày) và log stack khi lỗi.
- Máy staging tự quản: dùng cron/systemd timer gọi `python3 tools/ops_drill.py --report <path>`
  với cùng điều kiện (stack đang chạy, `.env` đã có).
- Không chạy diễn tập trên production. Diễn tập xong phải xoá dữ liệu tạm (`--only BK` tạo file trong `backups/`).

### 8.11.1 Chạy drill ngay trên staging (không cần GitHub Actions)

GitHub chỉ đăng ký workflow từ **default branch**, nên khi `ops-drill.yml` còn ở nhánh feature thì
`workflow_dispatch` trả 404 và `schedule` không chạy. Chạy trực tiếp trên máy staging bằng đúng các bước:

```bash
docker compose up -d db && docker compose up -d migrate
docker compose up -d api worker
until [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health/ready)" = "200" ]; do sleep 2; done
python3 tools/ops_drill.py --report ops-drill-report.json     # 20 hạng mục BK/SEC/RDY/FR
python3 tools/ops_drill.py --only BK,RDY                      # chạy nhanh một nhóm
```

Kết quả thật ngày 2026-12-20 (stack dựng từ image build tại chỗ, 108 giây): **20 PASS / 0 FAIL**
— xem `TASK_TRACKER.md` §21.

### 8.11.2 Diễn tập restore tự động (scheduler thật trong container)

```bash
# .env phải có BACKUP_ENABLED=true và BACKUP_DESTINATION=file:///backup (hoặc s3://bucket/prefix)
docker compose --profile backup run --rm backup python -m app.backup_worker --once
docker compose --profile drill  run --rm restore-drill python -m app.restore_drill_worker --once
```

Kỳ vọng: `ok: /backup/byvia-<ts>` và `ok: backup byvia-<ts>: N object khớp SHA-256`. Kiểm tra dấu vết:

```bash
docker compose exec -T db psql -U postgres -d byvia -c \
  "select run_id,status,destination_kind,object_count,total_bytes,error from backup_runs order by started_at desc limit 3;"
docker compose exec -T db psql -U postgres -d byvia -c \
  "select run_id,status,source,objects_verified,verified from restore_drills order by started_at desc limit 3;"
```

Drill tự xoá bản restore sau khi verify (`shutil.rmtree` trong `finally`) — volume `byvia_restore-drills`
rỗng là **bình thường**; bằng chứng toàn vẹn nằm ở `restore_drills.verified` và manifest của bản backup.

Restore thủ công phải trỏ đích trống, vì `tools/restore_storage.py` ghi vào `STORAGE_LOCAL_DIR`:

```bash
STORAGE_LOCAL_DIR=/tmp/restore-check python3 tools/restore_storage.py --src backups-offsite/<run_id>
STORAGE_LOCAL_DIR=/tmp/restore-check python3 tools/restore_storage.py --src backups-offsite/<run_id> --verify-only
```
