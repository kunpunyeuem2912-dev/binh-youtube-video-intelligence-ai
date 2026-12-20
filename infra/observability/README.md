# Observability — Prometheus + Alertmanager + Grafana (OSS, 0 đồng)

Stack quan sát cho BYVIA: Prometheus scrape `/metrics` của API, Alertmanager gom cảnh báo,
Grafana hiển thị dashboard. Toàn bộ là phần mềm mã nguồn mở, không có dịch vụ trả phí và
không cần GPU.

## 1. Chạy

```bash
# API + DB + storage phải chạy trước (Prometheus scrape `api:8000`)
docker compose up -d
docker compose --profile obs up -d

# Kiểm tra
curl -s http://127.0.0.1:9091/-/ready          # Prometheus ready
curl -s http://127.0.0.1:8000/metrics | head   # API trả metrics
open http://127.0.0.1:3001                     # Grafana: admin / admin (dev)
```

| Dịch vụ | URL (chỉ loopback) | Ghi chú |
|---|---|---|
| Prometheus | http://127.0.0.1:9091 | 9090 trên host đã dùng cho `s3mock` |
| Alertmanager | http://127.0.0.1:9093 | receiver mặc định rỗng, xem §5 |
| Grafana | http://127.0.0.1:3001 | dashboard `BYVIA — Vận hành tổng quan` |

Dữ liệu nằm trong volume `prometheus-data`, `alertmanager-data`, `grafana-data`
(Prometheus giữ 15 ngày và tối đa 2 GiB: `--storage.tsdb.retention.time=15d`,
`--storage.tsdb.retention.size=2GB`).

## 2. Số liệu API cung cấp

Nguồn: `backend/app/services/metrics.py` (tính từ DB thật khi scrape) và
`backend/app/services/request_metrics.py` (đếm trong tiến trình).

| Nhóm | Series | Ý nghĩa |
|---|---|---|
| Sẵn sàng | `byvia_db_up`, `byvia_storage_up`, `byvia_metrics_db_error` | Probe `SELECT 1` + probe storage (có cache) ngay tại lần scrape |
| Độ trễ phụ thuộc | `byvia_db_probe_duration_seconds`, `byvia_storage_probe_duration_seconds` | Thời gian probe |
| Backup | `byvia_backup_age_seconds`, `byvia_backup_stale`, `byvia_backup_runs_total{status}`, `byvia_backup_failures_total`, `byvia_backup_last_run_duration_seconds`, `byvia_backup_duration_total_seconds{status}`, `byvia_backup_bytes_total{status}`, `byvia_backup_objects_total{status}` | Tuổi backup, số lượt, khối lượng, thời lượng |
| Restore drill | `byvia_restore_drill_age_seconds`, `byvia_restore_drill_last_success_age_seconds`, `byvia_restore_drill_stale`, `byvia_restore_drills_total{status}`, `byvia_restore_drill_failures_total`, `byvia_restore_drill_last_objects_verified` | Tuổi drill thành công (chỉ `ok` + `verified`), cờ quá hạn, số object đã xác minh |
| Restore drill | `byvia_restore_drill_age_seconds`, `byvia_restore_drills_total{status}`, `byvia_restore_drill_last_duration_seconds{result}`, `byvia_restore_drill_duration_total_seconds{status}`, `byvia_restore_drill_last_objects_verified` | Diễn tập phục hồi và số object khớp SHA-256 |
| API | `byvia_http_requests_total{method,route,status}`, `byvia_http_request_duration_seconds{method,route}` (histogram), `byvia_http_in_flight`, `byvia_http_metrics_overflow_series`, `byvia_http_metrics_enabled{workers}` | Lưu lượng, độ trễ, bão hoà, trần cardinality, chế độ metric |
| Cảnh báo | `byvia_alert_deliveries_total{channel,ok}`, `byvia_alert_failures_total`, `byvia_alert_last_delivery_age_seconds` | Kênh cảnh báo của ứng dụng có gửi được không |
| Tiến trình | `byvia_build_info{version,python,env}`, `byvia_process_start_time_seconds`, `byvia_process_uptime_seconds`, `byvia_process_resident_memory_bytes`, `byvia_process_cpu_seconds_total`, `byvia_process_open_fds` | Phiên bản và tài nguyên |

`byvia_backup_age_seconds` là `NaN` khi chưa có bản backup thành công nào — cố ý, để không
bịa "0 giây". Dùng `byvia_backup_stale` cho cảnh báo.

### Vì sao số liệu request nằm trong bộ nhớ

Counter/histogram phải cộng dồn theo thời gian, không tính lại từ DB được. Registry nằm trong
tiến trình API và chỉ đúng khi API chạy **một** worker (compose hiện tại chạy một uvicorn worker).

Cấu hình sai được **chặn từ đầu**: `WEB_CONCURRENCY > 1` cùng `METRICS_HTTP_SERIES=true` làm API
không khởi động, kèm hướng dẫn. Hai lựa chọn hợp lệ:

- `METRICS_HTTP_SERIES=false`: tắt series HTTP, giữ metric DB/storage/backup;
  `byvia_http_metrics_enabled{workers="N"}` = 0 và cảnh báo `ByviaHttpMetricsDisabled` (info) nhắc lại.
- Chuyển sang `prometheus_client` multiprocess: xem `docs/adr/0001-prometheus-multiprocess.md`
  (kế hoạch 8 bước + tiêu chí nghiệm thu).

`byvia_db_up`, `byvia_storage_up`, tổng luỹ kế backup/drill tính tại lúc scrape từ DB/storage nên
**không** phụ thuộc số worker.

## 3. Cảnh báo

`prometheus/rules/byvia.yml` có 15 luật trong 5 nhóm: sẵn sàng, backup, restore drill, API, cảnh báo:

| Alert | Ngưỡng | Mức |
|---|---|---|
| `ByviaApiDown` | `up{job="byvia-api"} == 0` trong 1m | critical |
| `ByviaDatabaseDown` | `byvia_db_up == 0` trong 2m | critical |
| `ByviaStorageDown` | `byvia_storage_up == 0` trong 2m | critical |
| `ByviaMetricsCannotReadDatabase` | `byvia_metrics_db_error == 1` trong 5m | warning |
| `ByviaBackupStale` | `byvia_backup_stale == 1` trong 15m | critical |
| `ByviaBackupFailures` | có lượt `failed` trong 1h | warning |
| `ByviaBackupSlow` | lượt gần nhất > 30 phút | warning |
| `ByviaRestoreDrillOverdue` | `byvia_restore_drill_stale == 1`: chưa có drill **thành công** trong `RESTORE_DRILL_MAX_AGE_HOURS` (mặc định 240h) hoặc chưa từng chạy | warning |
| `ByviaRestoreDrillFailed` | có drill `failed` trong 24h | critical |
| `ByviaApiHighErrorRate` | tỉ lệ 5xx > 5% trong 10m | warning |
| `ByviaApiSlowP95` | p95 > 1.5s trong 10m | warning |
| `ByviaApiInFlightSaturation` | in-flight > 50 trong 5m | warning |
| `ByviaMetricsCardinalityOverflow` | có series bị gộp trong 1h | info |
| `ByviaAlertDeliveryFailures` | có lần gửi cảnh báo thất bại trong 1h | warning |

Xem trạng thái:

```bash
curl -s http://127.0.0.1:9091/api/v1/rules   | python3 -m json.tool | head -40
curl -s http://127.0.0.1:9091/api/v1/alerts  | python3 -m json.tool
curl -s http://127.0.0.1:9093/api/v2/alerts  | python3 -m json.tool
```

## 4. Dashboard

`grafana/dashboards/byvia-overview.json` (28 panel) được provision tự động vào folder `BYVIA`:

- Tổng quan: API scrape, DB, storage, tuổi backup, backup quá hạn, tuổi drill, uptime.
- Backup & Restore: lượt theo trạng thái, tuổi, thời lượng, object xác minh SHA-256.
- API: request theo mã trạng thái, p95/p99, in-flight, route chậm nhất, tỉ lệ 5xx.
- Tài nguyên & phụ thuộc: thời gian probe DB/storage, RSS, CPU, file descriptor.
- Cảnh báo: lượt gửi theo kênh, số lần gửi thất bại.

Sửa dashboard trên UI rồi export JSON đè vào file nếu muốn giữ thay đổi (provisioning cập nhật mỗi 30s).

## 5. Nối kênh nhận cảnh báo

`alertmanager/alertmanager.yml` mặc định dùng receiver rỗng để stack chạy không cần credential.
Không sửa file đó bằng tay: cấu hình có credential được **render từ `.env`** ra file cục bộ
`alertmanager.generated.yml` (quyền `0600`, đã gitignore). Container tự dùng file này nếu tồn tại.

```bash
# 1. Đặt kênh nhận trong .env (không commit .env)
#    ALERTMANAGER_WEBHOOK_URL=https://hooks.example.com/byvia-alerts
#    ALERTMANAGER_EMAIL_TO=ops@example.com  (+ SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/EMAIL_FROM)
# 2. Render + kiểm cấu hình
python3 tools/render_alertmanager_config.py
docker compose --profile obs run --rm --entrypoint amtool alertmanager \
    check-config /etc/alertmanager/alertmanager.generated.yml
# 3. Áp dụng
docker compose --profile obs up -d alertmanager
```

Chi tiết đáng biết:

- `http://` bị từ chối trừ khi đặt `ALERTMANAGER_ALLOW_INSECURE_HTTP=true` (chỉ dùng trong mạng nội bộ).
- Thiếu `SMTP_HOST`/`EMAIL_FROM` thì kênh email bị bỏ qua kèm cảnh báo, không làm sập stack.
- Container Alertmanager chạy bằng `${OBS_UID}:${OBS_GID}` (mặc định `1000:1000`) để đọc được file
  `0600`; image gốc chạy `nobody` nên sẽ không đọc được. Đặt `OBS_UID=$(id -u)` nếu UID của bạn khác.
- `send_resolved: true`: khi sự cố hết, webhook/email nhận thông báo `resolved`.
- Kiểm chứng gửi thật không cần credential: xem `OPERATIONS_CHECKLIST.md` §8.6 (sink cục bộ
  `tools/alert_sink.py` + `amtool`).

Ứng dụng đã tự gửi email/webhook/Slack cho sự cố backup/storage/restore
(`ALERT_CHANNELS`, xem `OPERATIONS_CHECKLIST.md`); Alertmanager bổ sung tầng hạ tầng.

Grafana có thể gửi email cảnh báo qua SMTP của bạn: đặt `GRAFANA_SMTP_ENABLED=true` và
`SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD` trong `.env`.

## 6. Bảo mật

- Cả ba dịch vụ chỉ bind `127.0.0.1`; production đặt sau reverse proxy có TLS và xác thực.
- Grafana tắt đăng ký tự do (`GF_USERS_ALLOW_SIGN_UP=false`), mật khẩu admin lấy từ
  `GRAFANA_ADMIN_PASSWORD` (mặc định `admin` chỉ cho dev — production bắt buộc đổi).
- Không có secret nào trong repo: `infra/observability` chỉ chứa cấu hình không bí mật.
- Nếu đặt `METRICS_TOKEN`, cấu hình Prometheus dùng `authorization.credentials_file`
  (xem comment trong `prometheus/prometheus.yml`); không nhúng token vào file YAML.
- `/metrics` không chứa dữ liệu tenant: chỉ số đếm, thời lượng và trạng thái hạ tầng.

## 7. Giới hạn miễn phí cần biết

| Thành phần | Giới hạn thực tế |
|---|---|
| Prometheus | Giữ 15 ngày **và** tối đa 2 GiB (cái nào tới trước). Đo thực tế trên stack dev: 822 series, 1.6 MB đĩa sau ~1 giờ, tức ~2–4 MB/ngày với tần suất 15s → 15 ngày ≈ 30–60 MB. Trần 2 GiB chỉ chạm khi thêm rất nhiều target |
| Grafana OSS | Miễn phí không giới hạn dashboard; không có tính năng enterprise (SSO/SAML, reporting) |
| Alertmanager | Miễn phí; chi phí thật nằm ở kênh nhận (email SMTP, Slack, webhook) |
| Hosting | Stack này chạy trên cùng máy dev/VM nhỏ (1 vCPU/1 GB đủ cho vài chục series) |

Không có dịch vụ trả phí nào được bật mặc định.

## 12. Xác thực và TLS cho Prometheus (Phase 7)

Prometheus mặc định chạy **không xác thực** với `web.yml`, chỉ chấp nhận được khi port bind
`127.0.0.1`. Để mở cho staging/production, sinh cấu hình từ `.env`:

```bash
# 1. Tạo hash bcrypt (không cần cài gì thêm)
docker run --rm httpd:2.4-alpine htpasswd -nbB byvia '<mật-khẩu-≥16-ký-tự>'
# → byvia:$2y$05$...

# 2. Sinh cấu hình (file 0640, đã gitignore)
PROMETHEUS_BASIC_AUTH_USER=byvia \
PROMETHEUS_BASIC_AUTH_PASSWORD='<mật-khẩu-≥16-ký-tự>' \
PROMETHEUS_BASIC_AUTH_PASSWORD_HASH='$2y$05$...' \
PROMETHEUS_TLS_CERT_FILE=/etc/prometheus/tls/fullchain.pem \
PROMETHEUS_TLS_KEY_FILE=/etc/prometheus/tls/privkey.pem \
PROMETHEUS_TLS_CERT_HOST_FILE=infra/observability/prometheus/tls/fullchain.pem \
PROMETHEUS_TLS_KEY_HOST_FILE=infra/observability/prometheus/tls/privkey.pem \
python3 tools/render_prometheus_config.py

# 3. Bật trong .env rồi khởi động lại
#   PROMETHEUS_CONFIG_FILE=prometheus.generated.yml
#   PROMETHEUS_WEB_CONFIG_FILE=web.generated.yml
#   PROMETHEUS_BASIC_AUTH_ENABLED=true
#   PROMETHEUS_DATASOURCE_URL=https://prometheus:9090
docker compose --profile obs up -d --force-recreate prometheus grafana
```

Renderer sinh 3 file: `web.generated.yml` (basic auth + TLS), `prometheus.generated.yml`
(thêm `basic_auth` + `scheme: https` + `tls_config` cho job tự scrape), `scrape_password`
(mật khẩu Prometheus dùng để tự scrape chính nó).

Đã kiểm chứng trên stack thật:

| Kiểm tra | Kết quả |
|---|---|
| `curl https://127.0.0.1:9091/-/ready` không credential | **401** |
| `curl -H "Authorization: Basic $TOKEN" https://127.0.0.1:9091/-/ready` (TOKEN = base64 `user:password`) | **200** |
| `curl http://127.0.0.1:9091/-/ready` (không TLS) | **400** |
| Target `prometheus` (tự scrape qua TLS + basic auth) | **up** |
| Grafana datasource `byvia-prometheus` (health + query) | **OK**, trả `byvia_db_up 1` |

Ghi chú: `PROMETHEUS_TLS_SKIP_VERIFY=true` chỉ dùng cho chứng chỉ tự ký trong dev; production
phải dùng CA thật và để `false`. Prometheus chạy `--web.enable-admin-api` để phục vụ snapshot
backup — API này cho phép xoá series, nên chỉ mở khi đã bật xác thực/TLS.

## 13. Backup dữ liệu giám sát

```bash
docker compose --profile obs --profile obs-backup up -d obs-backup   # chạy mỗi 24h
# hoặc chạy một lần:
docker compose --profile obs --profile obs-backup run --rm --no-deps obs-backup
```

`tools/backup_observability.py` gọi `POST /api/v1/admin/tsdb/snapshot`, nén snapshot + dữ liệu
Alertmanager, ghi `manifest-<ts>.json` có SHA-256, giữ `OBS_BACKUP_KEEP` bản (mặc định 7).

| Lệnh | Việc |
|---|---|
| `--verify <manifest>` | Kiểm SHA-256 từng archive, exit 1 nếu hỏng |
| `--restore <manifest> --dest <dir>` | Kiểm rồi giải nén vào thư mục tách biệt (không đụng dữ liệu đang chạy) |

Đã chạy thật: snapshot `20261219T125241Z-...` → `obs-prom-*.tar.gz` (38 KB) +
`obs-am-*.tar.gz` (476 B) → `--verify` OK → `--restore` ra `/tmp/restore` có
`snapshots/<name>/...` và `alertmanager/{nflog,silences}`.

## 14. HA

Xem `docs/adr/0002-monitoring-ha.md`: hiện dùng một node + backup/restore đã diễn tập;
phương án HA 2 node và Thanos được phân tích kèm chi phí và tiêu chí chuyển đổi.
