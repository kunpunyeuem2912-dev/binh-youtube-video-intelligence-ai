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
(Prometheus giữ 15 ngày: `--storage.tsdb.retention.time=15d`).

## 2. Số liệu API cung cấp

Nguồn: `backend/app/services/metrics.py` (tính từ DB thật khi scrape) và
`backend/app/services/request_metrics.py` (đếm trong tiến trình).

| Nhóm | Series | Ý nghĩa |
|---|---|---|
| Sẵn sàng | `byvia_db_up`, `byvia_storage_up`, `byvia_metrics_db_error` | Probe `SELECT 1` + probe storage (có cache) ngay tại lần scrape |
| Độ trễ phụ thuộc | `byvia_db_probe_duration_seconds`, `byvia_storage_probe_duration_seconds` | Thời gian probe |
| Backup | `byvia_backup_age_seconds`, `byvia_backup_stale`, `byvia_backup_runs_total{status}`, `byvia_backup_failures_total`, `byvia_backup_last_run_duration_seconds`, `byvia_backup_duration_total_seconds{status}`, `byvia_backup_bytes_total{status}`, `byvia_backup_objects_total{status}` | Tuổi backup, số lượt, khối lượng, thời lượng |
| Restore drill | `byvia_restore_drill_age_seconds`, `byvia_restore_drills_total{status}`, `byvia_restore_drill_last_duration_seconds{result}`, `byvia_restore_drill_duration_total_seconds{status}`, `byvia_restore_drill_last_objects_verified` | Diễn tập phục hồi và số object khớp SHA-256 |
| API | `byvia_http_requests_total{method,route,status}`, `byvia_http_request_duration_seconds{method,route}` (histogram), `byvia_http_in_flight`, `byvia_http_metrics_overflow_series` | Lưu lượng, độ trễ, bão hoà, trần cardinality |
| Cảnh báo | `byvia_alert_deliveries_total{channel,ok}`, `byvia_alert_failures_total`, `byvia_alert_last_delivery_age_seconds` | Kênh cảnh báo của ứng dụng có gửi được không |
| Tiến trình | `byvia_build_info{version,python,env}`, `byvia_process_start_time_seconds`, `byvia_process_uptime_seconds`, `byvia_process_resident_memory_bytes`, `byvia_process_cpu_seconds_total`, `byvia_process_open_fds` | Phiên bản và tài nguyên |

`byvia_backup_age_seconds` là `NaN` khi chưa có bản backup thành công nào — cố ý, để không
bịa "0 giây". Dùng `byvia_backup_stale` cho cảnh báo.

### Vì sao số liệu request nằm trong bộ nhớ

Counter/histogram phải cộng dồn theo thời gian, không tính lại từ DB được. Registry nằm trong
tiến trình API và chỉ đúng khi API chạy **một** worker (compose hiện tại chạy một uvicorn worker).
Nếu tăng `--workers`, mỗi worker có counter riêng và Prometheus chỉ đọc được worker được scrape —
khi đó cần chuyển sang `prometheus_client` multiprocess mode hoặc scrape từng worker.

## 3. Cảnh báo

`prometheus/rules/byvia.yml` có 14 luật, nhóm theo sẵn sàng, backup, restore drill, API, cảnh báo:

| Alert | Ngưỡng | Mức |
|---|---|---|
| `ByviaApiDown` | `up{job="byvia-api"} == 0` trong 1m | critical |
| `ByviaDatabaseDown` | `byvia_db_up == 0` trong 2m | critical |
| `ByviaStorageDown` | `byvia_storage_up == 0` trong 2m | critical |
| `ByviaMetricsCannotReadDatabase` | `byvia_metrics_db_error == 1` trong 5m | warning |
| `ByviaBackupStale` | `byvia_backup_stale == 1` trong 15m | critical |
| `ByviaBackupFailures` | có lượt `failed` trong 1h | warning |
| `ByviaBackupSlow` | lượt gần nhất > 30 phút | warning |
| `ByviaRestoreDrillOverdue` | tuổi drill > 8 ngày hoặc chưa từng chạy | warning |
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
Để nhận thông báo thật, sửa receiver (không commit URL/khoá bí mật — đặt trong `.env` và dùng biến):

```yaml
receivers:
  - name: default
    webhook_configs:
      - url: https://hooks.example.com/byvia-alerts
```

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
| Prometheus | Giữ 15 ngày trong volume; dung lượng ~1–2 GB với tần suất 15s. Tăng retention sẽ tốn đĩa |
| Grafana OSS | Miễn phí không giới hạn dashboard; không có tính năng enterprise (SSO/SAML, reporting) |
| Alertmanager | Miễn phí; chi phí thật nằm ở kênh nhận (email SMTP, Slack, webhook) |
| Hosting | Stack này chạy trên cùng máy dev/VM nhỏ (1 vCPU/1 GB đủ cho vài chục series) |

Không có dịch vụ trả phí nào được bật mặc định.
