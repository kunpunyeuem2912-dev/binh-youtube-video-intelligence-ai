# ADR 0002 — HA cho lớp giám sát (Prometheus, Alertmanager, Grafana)

- **Trạng thái**: Đề xuất, chưa triển khai
- **Ngày**: 2025-12-19
- **Bối cảnh**: Phase 7, ngân sách 0 đồng, không GPU, ưu tiên OSS
- **Liên quan**: `infra/observability/`, `docs/adr/0001-prometheus-multiprocess.md`,
  `tools/backup_observability.py`

## 1. Vấn đề

Stack giám sát hiện chạy **một instance** cho mỗi thành phần (Prometheus, Alertmanager, Grafana)
trên cùng máy với API. Nếu máy đó chết, ta mất cả hệ thống lẫn khả năng quan sát hệ thống — đúng
lúc cần nhất. Câu hỏi: có thể làm HA với 0 đồng không, và nếu chưa làm ngay thì làm gì trước?

## 2. Ràng buộc

| Ràng buộc | Hệ quả |
|---|---|
| 0 đồng, không dịch vụ trả phí | Không dùng Prometheus/Grafana Cloud bản trả phí, không managed TSDB |
| Không GPU | Không ảnh hưởng: giám sát không cần GPU |
| Ưu tiên OSS | Thanos, Mimir, VictoriaMetrics, Alertmanager clustering đều OSS |
| Một máy dev/staging hiện tại | HA thật cần ≥ 2 máy hoặc ≥ 2 vùng; chưa có |
| Dữ liệu metric là "best effort" | Mất vài giờ metric không mất dữ liệu khách hàng (khác DB) |

## 3. Phương án đã cân nhắc

### A. Một node + phục hồi nhanh từ backup (đang dùng)

- Prometheus + Alertmanager + Grafana một instance, dữ liệu trên volume.
- `tools/backup_observability.py` snapshot TSDB + dữ liệu Alertmanager hằng ngày, có SHA-256.
- **Ưu**: đơn giản, 0 đồng, đã chạy và đã diễn tập restore.
- **Nhược**: có downtime khi máy chết; RPO = 24h (chu kỳ backup), RTO ≈ thời gian dựng lại.
- **Chi phí**: 0 đồng ngoài máy đang có.

### B. Hai Prometheus + Alertmanager cluster (HA "cổ điển")

- 2 Prometheus scrape cùng target, không chia sẻ storage; Alertmanager 2 node `--cluster.peer`
  để silence/notification không trùng.
- Grafana đọc cả hai datasource (hoặc dùng một Prometheus "tổng hợp").
- **Ưu**: chịu được chết 1 node, không cần object storage, toàn OSS.
- **Nhược**: dữ liệu không hợp nhất (query phải chọn datasource), tốn 2× RAM/đĩa,
  cần 2 máy hoặc 2 process cùng máy (cùng máy thì không cứu được lỗi máy).
- **Chi phí**: 0 đồng nếu có máy thứ hai; nếu thuê VPS thêm thì **phát sinh chi phí**.

### C. Thanos (hoặc Mimir/VictoriaMetrics) + object storage

- Prometheus sidecar đẩy block lên S3; Thanos Query/Store hợp nhất nhiều Prometheus;
  Grafana chỉ cần một datasource.
- **Ưu**: HA thật, giữ dữ liệu dài hạn, chuẩn mực.
- **Nhược**: thêm 3–5 thành phần; object storage production **có thể phát sinh chi phí**
  (tuỳ hạn mức free tier của nhà cung cấp); vận hành phức tạp hơn nhiều.
- **Chi phí**: 0 đồng chỉ khi nằm trong free tier; cần kiểm tra hạn mức trước khi cam kết.

### D. Free tier của nhà cung cấp (Grafana Cloud, v.v.)

- **Ưu**: nhanh, có HA sẵn.
- **Nhược**: giới hạn series/retention, phụ thuộc nhà cung cấp, có thể vượt hạn mức
  → **phát sinh chi phí**. Trái nguyên tắc "không tự ý dùng dịch vụ trả phí".

## 4. Quyết định

1. **Giữ phương án A** cho dev/staging hiện tại, nhưng nâng chất lượng phục hồi:
   backup hằng ngày + verify SHA-256 + diễn tập restore theo lịch (đã có).
2. **Chuẩn bị phương án B** (tài liệu + cấu hình mẫu) để bật ngay khi có máy thứ hai.
3. **Chỉ cân nhắc C** khi có yêu cầu giữ metric > 15 ngày hoặc nhiều vùng; phải xác nhận
   hạn mức free tier bằng văn bản trước khi dùng object storage.
4. **Không dùng D** trừ khi người quyết định chấp thuận chi phí.

## 5. Tiêu chí chuyển sang HA thật

Chuyển sang phương án B khi **một trong các điều kiện** đúng:

- Có ≥ 2 máy (hoặc 2 vùng) chạy được stack giám sát.
- Có cam kết SLA "không mất cảnh báo quá 15 phút" cho khách hàng.
- Số series > 200k hoặc retention cần > 30 ngày.

## 6. Việc đã làm trong Phase 7 (thay cho HA ngay)

| Hạng mục | Trạng thái |
|---|---|
| Backup TSDB + Alertmanager có manifest SHA-256 | Đã có (`tools/backup_observability.py`) |
| Verify + restore vào thư mục tách biệt | Đã có, đã chạy thật |
| Retention 15 ngày / 2 GiB | Đã cấu hình |
| Diễn tập định kỳ trên staging | Workflow `Ops drill (staging)` |
| TLS + basic auth cho Prometheus | Đã có (`tools/render_prometheus_config.py`) |

## 7. Rủi ro còn lại

- RTO khi máy chết vẫn phụ thuộc thời gian dựng lại máy (chưa đo tự động).
- Backup nằm cùng máy với dữ liệu → hỏng ổ là mất cả hai. **Cần đẩy bản backup ra đích ngoài**
  (S3 tương thích) trước khi lên production.
- Chưa có cảnh báo "backup giám sát quá cũ" (mới có `ByviaBackupStale` cho backup dữ liệu).
