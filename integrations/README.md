# integrations/

Tích hợp dịch vụ ngoài: Google OAuth 2.0, YouTube Data API v3, YouTube Analytics API.

## Trạng thái

**Phase 0: chưa có mã nguồn.** Triển khai ở Phase 2 (`TASK_TRACKER.md` T2-01 → T2-03).

## Thành phần dự kiến

```
integrations/
├── google_oauth.py       # state ký, đổi code, mã hoá AES-256-GCM, refresh, revoke
├── youtube_data.py       # videos.list, channels.list (batch 50), cache
├── youtube_analytics.py  # metrics cho kênh sở hữu (cần scope)
├── quota.py              # đếm units, ngưỡng YOUTUBE_QUOTA_SAFETY_RATIO
└── http.py               # httpx client dùng chung: timeout, retry, không log token
```

## Bất biến

- **Không** có hàm `search.list` (100 units/lần) trong đường chạy chính.
- **Không** scrape HTML, không proxy, không tải video.
- Mọi phản hồi dùng làm bằng chứng phải lưu `api_method`, `api_params`, `retrieved_at`, `checksum` vào `evidence_items`.
- Token OAuth chỉ giải mã trong module này, không trả ra ngoài.
