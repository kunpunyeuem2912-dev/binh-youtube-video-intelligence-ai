# ADR 0001 — Metric HTTP nhiều worker: chặn sai số trước, multiprocess sau

- Trạng thái: **Đã chấp nhận** (áp dụng từ Phase 7, Milestone 1)
- Ngày: 2025-12-19
- Liên quan: `backend/app/services/request_metrics.py`, `backend/app/services/metrics.py`,
  `backend/app/core/config.py`, `infra/observability/`

## Bối cảnh

`/metrics` của API tự dựng định dạng Prometheus text từ registry trong bộ nhớ tiến trình
(`request_metrics.py`): counter theo `(method, route, status)` và histogram theo
`(method, route)`. Cách này không cần thêm dependency, không dùng `prometheus_client`, và
giữ cardinality có trần.

Hệ quả: mỗi tiến trình Python có registry riêng. Khi chạy nhiều worker (`WEB_CONCURRENCY > 1`),
Prometheus chỉ scrape được worker trả lời request scrape, nên:

- `rate(byvia_http_requests_total[...])` thấp hơn thực tế (mất phần của worker khác);
- histogram bị lệch;
- số liệu vẫn "trông hợp lệ" → **sai mà không ai biết**.

Ngoài ra, `byvia_db_up`, `byvia_storage_up`, tổng luỹ kế backup/drill được tính tại lúc scrape
từ DB/storage nên **không** bị ảnh hưởng bởi số worker.

## Quyết định

1. **Fail fast**: `Settings.validate_for_startup()` từ chối cấu hình
   `WEB_CONCURRENCY > 1` khi `METRICS_HTTP_SERIES=true`, kèm thông điệp chỉ đúng hai lựa chọn
   (tắt series HTTP hoặc chuyển sang multiprocess).
2. **Công tắc thoát hiểm**: `METRICS_HTTP_SERIES=false` tắt hẳn series HTTP, chỉ còn
   `byvia_http_metrics_enabled{workers="N"} = 0`. Dashboard/alert dùng series HTTP sẽ trống —
   đúng hơn là có số liệu sai. Các metric DB/storage/backup vẫn hoạt động.
3. **Multiprocess là thay đổi có kế hoạch**, không làm nửa vời: xem mục "Kế hoạch chuyển đổi".

## Phương án đã cân nhắc

| Phương án | Ưu | Nhược | Kết luận |
|---|---|---|---|
| Giữ registry trong tiến trình, không chặn gì | Không phải làm gì | Số liệu sai âm thầm khi scale | Loại |
| Gộp bằng Redis/DB mỗi lần scrape | Không cần `prometheus_client` | Thêm phụ thuộc runtime, tăng tải DB, dễ mất mẫu | Loại |
| `prometheus_client` + `PROMETHEUS_MULTIPROC_DIR` | Chuẩn của Prometheus, histogram/counter tổng hợp đúng | Phải viết lại registry, quản lý vòng đời thư mục, gunicorn hook | Chọn cho bước sau |
| Fail fast + công tắc tắt series | Rẻ, đúng đắn, có test | Chưa scale ngang được với metric HTTP | **Chọn ngay** |

## Kế hoạch chuyển đổi sang multiprocess (khi cần scale)

Điều kiện kích hoạt: cần > 1 worker cho API (tải CPU do xử lý JSON/bcrypt) hoặc cần zero-downtime
restart. Ước lượng: mỗi worker thêm ~60–90 MB RSS; hiện API dùng ~1 worker.

Các bước:

1. Thêm dependency `prometheus-client` (giấy phép Apache-2.0, miễn phí) vào `backend/pyproject.toml`.
2. Đặt `PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus` (tmpfs) trong image; **xoá thư mục khi container
   start** (`rm -rf "$PROMETHEUS_MULTIPROC_DIR"/*`) — nếu không, số liệu của lần chạy trước bị cộng dồn.
3. Khai báo metric bằng `prometheus_client`:
   - `Counter`, `Histogram` → dùng `multiprocess.MultiProcessCollector` trong `/metrics`;
   - `Gauge` phải chọn `multiprocess_mode`: `livesum` cho in-flight, `max`/`min` cho giá trị trạng thái,
     `all` khi cần thấy từng worker.
4. Giữ nguyên tên metric và nhãn (`byvia_http_requests_total`, `byvia_http_request_duration_seconds_*`)
   để dashboard/alert không phải sửa; thêm nhãn `worker` chỉ khi thật cần.
5. Bảo toàn trần cardinality: vẫn dùng route template, vẫn giới hạn số series (`MAX_SERIES`).
6. `/metrics` phải là endpoint **đồng bộ** hoặc chạy trong threadpool để `MultiProcessCollector` không
   chặn event loop.
7. Test: chạy 2 worker (`uvicorn --workers 2`), bắn N request, khẳng định tổng counter = N
   (sai số 0), và histogram `_count` = N.
8. Cập nhật `infra/observability/README.md` + dashboard (panel thêm `sum by (route)`), rồi mới bỏ
   ràng buộc trong `validate_for_startup()`.

Tiêu chí nghiệm thu: `WEB_CONCURRENCY=2`, 1000 request → `sum(byvia_http_requests_total)` = 1000,
`_count` histogram = 1000, không có series rác sau restart.

## Hệ quả

- Không thể vô tình chạy cấu hình cho số liệu sai: cấu hình sai làm API **không khởi động** kèm
  hướng dẫn.
- Alert `ByviaHttpMetricsMissing` (nếu bật) sẽ báo khi series HTTP không xuất hiện — dùng để phát hiện
  trường hợp `METRICS_HTTP_SERIES=false` bị bật nhầm ở môi trường cần số liệu.
- Chi phí hiện tại: 0 đồng, không GPU, không dịch vụ ngoài.
