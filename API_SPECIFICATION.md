# API SPECIFICATION — BÌNH YOUTUBE VIDEO INTELLIGENCE AI

> Phiên bản: `0.1.0-phase0` · Base URL: `/api/v1` · Định dạng: JSON (UTF-8) · OpenAPI 3.1 (sinh tự động từ FastAPI)
> Bảng tham chiếu: `DATABASE_SCHEMA.md`. Mọi endpoint ghi rõ bảng dữ liệu chạm tới để kiểm tra tính nhất quán.

## 1. Quy ước chung

### 1.1 Xác thực

| Giá trị cột `Auth` | Ý nghĩa |
|---|---|
| `public` | Không cần token |
| `access` | Bearer access token (JWT, TTL 15 phút) |
| `refresh_cookie` | Cookie `refresh_token` httpOnly + CSRF header `X-CSRF-Token` (double-submit với cookie `csrf_token` không httpOnly) |
| `owner_admin` | Access token + role `owner` hoặc `admin` trong tenant hiện tại |
| `admin` | Access token + cờ hệ thống `is_platform_admin` (không thuộc tenant) |

### 1.2 Tenant context

- `tenant_id` của tài nguyên **không bao giờ** nhận từ client body/query. Luôn lấy từ claim `tid` trong access token.
- Client chỉ được **chọn** tenant trong danh sách membership của mình, thực hiện một lần ở `POST /auth/login` hoặc `POST /auth/refresh` (body `tenant_id`); server verify membership rồi phát hành access token mang `tid` tương ứng. Không có header nào ghi đè `tid`.
- Truy cập chéo tenant → `404` (không phải `403`) để không lộ sự tồn tại của tài nguyên.

### 1.3 Định dạng lỗi

```json
{
  "error": {
    "code": "QUOTA_EXCEEDED",
    "message": "Đã dùng hết quota YouTube API hôm nay. Vui lòng thử lại sau 00:00 giờ Thái Bình Dương.",
    "request_id": "req_01J8Z...",
    "details": {"used_units": 9980, "limit_units": 10000}
  }
}
```

Mã lỗi cấp cao: `VALIDATION_ERROR`, `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`, `RATE_LIMITED`, `QUOTA_EXCEEDED`, `UPSTREAM_UNAVAILABLE`, `STORAGE_UNAVAILABLE`, `FEATURE_DISABLED`, `MAINTENANCE_MODE`, `INTERNAL_ERROR`.

`503 STORAGE_UNAVAILABLE`: bản ghi báo cáo tồn tại nhưng nội dung không đọc được từ kho lưu trữ (file bị xoá, volume chưa gắn). API **không** trả `markdown` rỗng vì như vậy là báo cáo giả hoàn chỉnh.

Mã lỗi nghiệp vụ dùng trong `details.code` của từng endpoint: `EMAIL_ALREADY_EXISTS`, `INVALID_CREDENTIALS`, `ACCOUNT_LOCKED`, `LAST_OWNER`, `INVITATION_NOT_FOUND`, `INVITATION_EMAIL_MISMATCH`, `INVITATION_EXPIRED`, `OAUTH_CONNECTION_REQUIRED`, `OAUTH_STATE_INVALID`, `INVALID_YOUTUBE_URL`, `VIDEO_NOT_FOUND_OR_PRIVATE`, `UPLOAD_TOO_LARGE`, `UNSUPPORTED_TRANSCRIPT_FORMAT`, `ANALYSIS_RUNNING`, `ANALYSIS_STALE`, `ACCOUNT_DISABLED`, `TENANT_SUSPENDED`, `TOKEN_STALE`, `MEMBERSHIP_INACTIVE`, `ROLE_NOT_INVITABLE`, `INVITATION_NOT_PENDING`, `REFRESH_TOKEN_REUSE`, `REFRESH_TOKEN_EXPIRED`.

### 1.4 Header phản hồi

| Header | Giá trị | Ghi chú |
|---|---|---|
| `X-Request-Id` | `req_...` | Truy vết log |
| `X-Data-Mode` | `live` hoặc `mock` | Chỉ trên endpoint trả kết quả phân tích |
| `X-RateLimit-Remaining` | số | |
| `X-Quota-Units-Remaining` | số | Quota YouTube còn lại trong ngày |

### 1.5 Phân trang

`?limit=20&cursor=<opaque>` → `{"items": [...], "next_cursor": "...", "total": 123}`. `limit` tối đa 100.

### 1.6 Quy ước tham số đường dẫn

`{video_id}`, `{channel_id}`, `{analysis_id}`, `{report_id}`, `{membership_id}`, `{invitation_id}` là **UUID nội bộ** của hệ thống, trả về từ endpoint tạo/liệt kê tương ứng — **không phải** ID YouTube. `{agent_key}` là một trong 11 giá trị enum `agent_key`.

### 1.7 Rate limit mặc định

| Nhóm | Giới hạn |
|---|---|
| Auth (login/register/forgot) | 10 request/phút/IP |
| Đọc dữ liệu | 120 request/phút/tenant |
| Tạo analysis | 5 request/phút/tenant, 60/ngày/tenant |
| Export report | 10/giờ/tenant |

## 2. Danh sách endpoint

| ID | Method | Path | Auth | Tenant scope | Tables | Mô tả |
|---|---|---|---|---|---|---|
| SYS-01 | GET | `/health` | public | none | - | Liveness, không chạm DB |
| SYS-02 | GET | `/health/ready` | public | none | - | Readiness 3 tầng: DB + migration head + storage thật (S3 `head_bucket` / thư mục local); lỗi nào cũng trả `503` |
| SYS-03 | GET | `/meta/limits` | access | current | `usage_ledger` | Giới hạn free tier và quota còn lại |
| SYS-04 | GET | `/admin/audit-logs` | admin | all (đọc) | `audit_logs` | Nhật ký kiểm toán, chỉ platform admin |
| SYS-05 | GET | `/metrics` | public | none | `backup_runs`, `restore_drills` | Prometheus text: backup tuổi/số lượt, restore drill, alert, request. `METRICS_TOKEN` đặt thì bắt buộc Bearer |
| SYS-06 | GET | `/admin/ops/status` | admin | all (đọc) | `backup_runs`, `restore_drills`, `alert_deliveries`, `ops_flags` | Trạng thái vận hành: backup gần nhất, drill, storage, cảnh báo, cửa sổ bảo trì |
| SYS-07 | POST | `/admin/ops/maintenance` | admin | all (ghi) | `ops_flags` | Mở/đóng cửa sổ bảo trì có hạn; gate trả `503 MAINTENANCE_MODE` cho route nghiệp vụ |
| AUTH-01 | POST | `/auth/register` | public | none → tạo mới | `users`, `tenants`, `memberships`, `refresh_tokens`, `audit_logs` | Đăng ký, tạo tenant + membership owner |
| AUTH-02 | POST | `/auth/login` | public | none | `users`, `refresh_tokens`, `audit_logs` | Đăng nhập email/mật khẩu |
| AUTH-03 | POST | `/auth/refresh` | refresh_cookie | chọn tenant | `users`, `memberships`, `refresh_tokens` | Xoay access token, kiểm tra membership |
| AUTH-04 | POST | `/auth/logout` | access | current | `refresh_tokens` | Thu hồi refresh token |
| AUTH-05 | GET | `/auth/me` | access | current | `users`, `memberships`, `tenants` | Hồ sơ + tenant + role |
| AUTH-06 | POST | `/auth/password/forgot` | public | none | `users`, `audit_logs` | Gửi link đặt lại (luôn trả 202) |
| AUTH-07 | POST | `/auth/password/reset` | public | none | `users`, `refresh_tokens`, `audit_logs` | Đặt lại bằng token một lần |
| AUTH-08 | GET | `/auth/google/start` | access | current | - | Tạo state (JWT ký), redirect Google OAuth |
| AUTH-09 | GET | `/auth/google/callback` | public | current (từ state) | `oauth_connections`, `audit_logs` | Đổi code → token, mã hoá, lưu |
| AUTH-10 | POST | `/auth/invitations/accept` | access | current (từ token lời mời) | `invitations`, `memberships`, `audit_logs` | Chấp nhận lời mời, email phải khớp |
| AUTH-11 | DELETE | `/auth/google/connection` | access | current | `oauth_connections`, `channels`, `audit_logs` | Ngắt kết nối Google, revoke token, bỏ liên kết kênh |
| TEN-01 | GET | `/tenants/current` | access | current | `tenants`, `memberships` | Thông tin workspace hiện tại |
| TEN-02 | PATCH | `/tenants/current` | owner_admin | current | `tenants`, `audit_logs` | Đổi tên/cài đặt workspace |
| TEN-03 | GET | `/tenants/current/members` | access | current | `memberships`, `users` | Danh sách thành viên |
| TEN-04 | PATCH | `/tenants/current/members/{membership_id}` | owner_admin | current | `memberships`, `audit_logs` | Đổi role (không hạ owner cuối cùng) |
| TEN-05 | POST | `/tenants/current/invitations` | owner_admin | current | `invitations`, `audit_logs` | Mời thành viên, không cho role owner |
| TEN-06 | DELETE | `/tenants/current/invitations/{invitation_id}` | owner_admin | current | `invitations` | Thu hồi lời mời |
| TEN-07 | DELETE | `/tenants/current/members/{membership_id}` | owner_admin | current | `memberships`, `audit_logs` | Xoá thành viên khỏi workspace |
| VID-01 | POST | `/videos/resolve` | access | current | `videos` | Parse URL YouTube → video_id, lấy metadata công khai |
| VID-02 | GET | `/videos/{video_id}` | access | current | `videos`, `video_metrics_snapshots` | Chi tiết video đã cache + snapshot mới nhất |
| VID-03 | POST | `/videos/{video_id}/transcript` | access | current | `transcripts`, `videos` | Upload transcript (SRT/VTT/plain) do người dùng có |
| VID-04 | GET | `/videos/{video_id}/transcript` | access | current | `transcripts` | Tải transcript đã upload |
| CHN-01 | GET | `/channels` | access | current | `channels` | Danh sách kênh theo dõi |
| CHN-02 | POST | `/channels` | access | current | `channels`, `oauth_connections` | Thêm kênh đối thủ hoặc liên kết kênh sở hữu |
| CHN-03 | DELETE | `/channels/{channel_id}` | access | current | `channels` | Bỏ theo dõi kênh |
| CHN-04 | GET | `/channels/{channel_id}/snapshots` | access | current | `video_metrics_snapshots`, `videos` | Chuỗi snapshot metrics công khai |
| CHN-05 | POST | `/channels/{channel_id}/sync` | access | current | `channels`, `videos`, `video_metrics_snapshots`, `background_jobs` | Đồng bộ video mới (tôn trọng quota) |
| CMP-01 | POST | `/competitors/compare` | access | current | `channels`, `analyses` | Tạo analysis mode `competitor` từ dữ liệu công khai |
| ANL-01 | POST | `/analyses` | access | current | `analyses`, `videos`, `channels`, `background_jobs` | Tạo analysis (video_public/channel_owned/competitor) |
| ANL-02 | GET | `/analyses` | access | current | `analyses` | Lịch sử phân tích, filter mode/status |
| ANL-03 | GET | `/analyses/{analysis_id}` | access | current | `analyses` | Chi tiết + summary |
| ANL-04 | GET | `/analyses/{analysis_id}/events` | access | current | `analyses`, `agent_runs` | SSE tiến trình realtime |
| ANL-05 | POST | `/analyses/{analysis_id}/cancel` | access | current | `analyses`, `background_jobs` | Huỷ analysis đang chạy |
| ANL-06 | POST | `/analyses/{analysis_id}/retry` | access | current | `analyses`, `background_jobs` | Chạy lại analysis thất bại |
| ANL-07 | GET | `/analyses/{analysis_id}/runs` | access | current | `agent_runs` | Timeline 11 agent, tokens, lỗi |
| ANL-08 | GET | `/analyses/{analysis_id}/artifacts` | access | current | `agent_artifacts`, `evidence_items` | Output agent + bằng chứng |
| ANL-09 | DELETE | `/analyses/{analysis_id}` | access | current | `analyses` | Xoá analysis (cascade artifacts/evidence/report) |
| AGT-01 | GET | `/agents` | access | none | - | Registry 11 agent + capability |
| AGT-02 | GET | `/agents/{agent_key}` | access | none | - | Chi tiết 1 agent, input/output contract |
| RPT-01 | GET | `/reports` | access | current | `reports` | Danh sách báo cáo |
| RPT-02 | POST | `/reports` | access | current | `reports`, `analyses` | Tạo báo cáo từ analysis đã xong |
| RPT-03 | GET | `/reports/{report_id}` | access | current | `reports` | Nội dung báo cáo (markdown/json) |
| RPT-04 | GET | `/reports/{report_id}/export` | access | current | `reports` | Tải file export (watermark nếu mock) |
| USG-01 | GET | `/usage/summary` | access | current | `usage_ledger`, `analyses` | Token, quota, số analysis theo kỳ |

Tổng: **51 endpoint**.

## 3. Đặc tả chi tiết các endpoint trọng yếu

### 3.1 AUTH-01 `POST /auth/register`

```json
{
  "email": "binh@example.com",
  "password": "mat-khau-manh-12-ky-tu",
  "full_name": "Bình",
  "workspace_name": "Kênh của Bình",
  "locale": "vi"
}
```

`201`:

```json
{
  "user": {"id": "uuid", "email": "binh@example.com", "full_name": "Bình"},
  "tenant": {"id": "uuid", "name": "Kênh của Bình", "role": "owner"},
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 900
}
```

Quy tắc: mật khẩu ≥ 12 ký tự và không nằm trong danh sách mật khẩu phổ biến (10k, đóng gói trong repo), email unique toàn hệ thống, tạo tenant + membership `owner` trong **một transaction**. Refresh token đặt cookie `httpOnly; Secure; SameSite=Lax; Path=/api/v1/auth`.
Lỗi: `409 EMAIL_ALREADY_EXISTS`, `422 VALIDATION_ERROR`.

### 3.2 AUTH-02 `POST /auth/login`

Body: `{"email","password","tenant_id?}`. `200` trả access token + cookie refresh. Nếu user thuộc nhiều tenant và không truyền `tenant_id`, server chọn tenant mặc định (tenant đầu tiên theo `created_at`) và trả danh sách tenant để client cho chọn lại qua `POST /auth/refresh`.
Chống brute force: sai 5 lần → `locked_until = now() + 15 phút`; log `auth.login_failed` vào `audit_logs`; thông báo lỗi chung `INVALID_CREDENTIALS` (không tiết lộ email tồn tại).

### 3.3 AUTH-08/09 Google OAuth

`AUTH-08` trả `{"authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?..."}` với:

- `scope`: `openid email profile https://www.googleapis.com/auth/yt-analytics.readonly https://www.googleapis.com/auth/youtube.readonly`
- `access_type=offline`, `prompt=consent`, `include_granted_scopes=true`
- `state`: JWT ký bằng `SECRET_KEY`, chứa `tenant_id`, `user_id`, `nonce`, hết hạn 10 phút. `nonce` dùng một lần, lưu trong cache TTL (in-process ở Phase 1 vì API chạy 1 process; chuyển sang Redis qua `REDIS_URL` khi scale). Không cần bảng DB.

`AUTH-09` (callback): verify state → đổi code → lấy `sub`, email → mã hoá token bằng AES-256-GCM → upsert `oauth_connections` → audit `oauth.linked` → redirect về `FRONTEND_BASE_URL/settings/connections?status=success`. **Không** trả token ra ngoài.

### 3.4 VID-01 `POST /videos/resolve`

```json
{"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
```

Chỉ chấp nhận host `youtube.com`, `www.youtube.com`, `m.youtube.com`, `youtu.be` và path `/watch`, `/shorts/{id}`, `/embed/{id}`, `/live/{id}`. Trích video_id 11 ký tự `[A-Za-z0-9_-]{11}`. **Không** fetch URL người dùng nhập (chống SSRF).

`200`: metadata công khai đã lưu vào `videos` + `video_metrics_snapshots` (1 unit `videos.list`).
Lỗi: `422 INVALID_YOUTUBE_URL`, `404 VIDEO_NOT_FOUND_OR_PRIVATE`, `429 QUOTA_EXCEEDED`.

### 3.5 ANL-01 `POST /analyses`

```json
{
  "mode": "video_public",
  "data_mode": "live",
  "video_url": "https://youtu.be/dQw4w9WgXcQ",
  "channel_id": null,
  "competitor_channel_ids": [],
  "params": {"language": "vi", "depth": "standard", "include_thumbnail": true}
}
```

`202`:

```json
{"analysis_id": "uuid", "status": "queued", "data_mode": "live", "estimated_seconds": 90}
```

Kiểm tra trước khi tạo:

| Điều kiện | Lỗi |
|---|---|
| `data_mode=mock` nhưng `FEATURE_MOCK_MODE=false` | `403 FEATURE_DISABLED` |
| `mode=channel_owned` nhưng không có `oauth_connections` hợp lệ | `409 OAUTH_CONNECTION_REQUIRED` |
| `mode=competitor` nhưng `competitor_channel_ids` rỗng | `422 VALIDATION_ERROR` |
| Vượt quota ngày | `429 QUOTA_EXCEEDED` |
| Vượt số analysis/ngày | `429 RATE_LIMITED` |

### 3.6 ANL-04 `GET /analyses/{analysis_id}/events` (SSE)

`Content-Type: text/event-stream`. Sự kiện:

Frontend đọc stream bằng `fetch` + `ReadableStream` (không dùng `EventSource`) để giữ header `Authorization`; **không** chấp nhận access token trong query string.

```
event: analysis.status
data: {"status":"running","step":2,"agent_key":"hook_analyst","progress":0.3}

event: agent.completed
data: {"agent_key":"hook_analyst","status":"succeeded","duration_ms":8200}

event: analysis.completed
data: {"analysis_id":"uuid","partial":false}
```

Heartbeat `: ping` mỗi 15s. Đóng stream khi analysis ở trạng thái cuối. Client reconnect bằng `Last-Event-ID`.

### 3.6b ANL-05 `GET /analyses/{analysis_id}/runs`

Mỗi phần tử: `{id, agent_key, step_no, status, attempt, resumed, skip_reason, error_code, error_message,
tokens_in, tokens_out, duration_ms, started_at, finished_at}`.

`resumed=true` nghĩa là bước được lấy lại từ checkpoint của lần chạy trước (job `analysis.run` bị thử lại):
không gọi lại LLM, `tokens_in/tokens_out = 0`, và không tạo artifact mới.

### 3.7 ANL-08 `GET /analyses/{analysis_id}/artifacts`

```json
{
  "data_mode": "live",
  "artifacts": [
    {
      "agent_key": "hook_analyst",
      "summary": "...",
      "findings": [
        {"claim": "...", "kind": "observed", "evidence_ids": ["ev_..."], "confidence": 0.8}
      ],
      "limitations": ["..."],
      "evidence": [
        {"id": "ev_...", "source_type": "youtube_data_api", "api_method": "videos.list", "source_url": "https://youtu.be/...", "retrieved_at": "2026-01-01T00:00:00Z"}
      ]
    }
  ]
}
```

Bất biến: mọi `finding.kind in ("observed","derived")` phải có `evidence_ids` không rỗng, và mọi `evidence_id` phải tồn tại trong response. Server kiểm tra lại khi serialize (defense in depth).

### 3.8 AUTH-10 `POST /auth/invitations/accept`

Body: `{"token": "<token trong email>"}`. Điều kiện: user đã đăng nhập, `users.email` khớp `invitations.email`, invitation `status='pending'` và chưa hết hạn. Kết quả: tạo `memberships` với role trong invitation, set `invitations.status='accepted'`, audit `member.invited_joined`. Lỗi: `404 INVITATION_NOT_FOUND`, `409 INVITATION_EMAIL_MISMATCH`, `409 INVITATION_EXPIRED`.

### 3.8b `GET /analyses/{analysis_id}/report` (nội dung báo cáo)

Trả `{report, markdown, data_mode}`. `markdown` được đọc từ `reports.storage_path` (storage local/S3, không lưu trong DB).

| Tình huống | Kết quả |
|---|---|
| Chưa có báo cáo | `404 NOT_FOUND` |
| Có bản ghi, thiếu file trong storage | `503 STORAGE_UNAVAILABLE` (không trả chuỗi rỗng) |
| Báo cáo mock | `markdown` mở đầu bằng cảnh báo `DỮ LIỆU MOCK`, `report.watermark = "mock"` |

### 3.9 RPT-04 `GET /reports/{report_id}/export`

Query: `?format=markdown|json|pdf` (pdf → `501 FEATURE_DISABLED` cho tới Phase 6).
Response: `200` file, `Content-Disposition: attachment`. Nếu `watermark='mock'` → thêm dòng đầu `> ⚠️ DỮ LIỆU MÔ PHỎNG — KHÔNG PHẢI SỐ LIỆU THẬT`.

### 3.9b SYS-02 `GET /health/ready` (readiness 3 tầng)

Kiểm tra: DB (`SELECT 1`), migration head, và **storage thật**. Storage lỗi → `503` để orchestrator
ngừng đẩy traffic (không hạ cấp thành cảnh báo).

Phản hồi `200`:

```json
{"status": "ok", "database": "ok", "database_detail": null,
 "migrations": "0009", "storage": "ok", "storage_detail": null}
```

Phản hồi `503` khi **database không truy cập được** (không được hạ thành `500`):

```json
{"status": "error", "database": "error",
 "database_detail": "OperationalError: connection refused", "migrations": null,
 "storage": "ok", "storage_detail": null}
```

Phản hồi `503` khi bucket thiếu hoặc mất quyền:

```json
{"status": "error", "database": "ok", "migrations": "0009", "storage": "error",
 "storage_detail": "bucket 'byvia-backups' chưa tồn tại — tạo bucket hoặc kiểm tra STORAGE_S3_BUCKET"}
```

- `storage_detail` chỉ nêu bucket/đường dẫn và loại lỗi; không chứa credential.
- Kết quả probe được cache `STORAGE_HEALTH_CACHE_SECONDS` giây.
- Bảng mã lỗi chi tiết: `SECURITY_PLAN.md` §22.2.

### 3.10 SYS-03 `GET /meta/limits`

Giá trị dưới đây phản ánh cấu hình mặc định (`.env.example`); deployment có thể bật/tắt từng feature.

```json
{
  "plan": "free",
  "limits": {
    "analyses_per_day": 60,
    "concurrent_analyses": 1,
    "max_video_duration_seconds": 7200,
    "max_upload_mb": 25,
    "youtube_units_per_day": 10000,
    "llm_tokens_per_month": 2000000
  },
  "usage": {"analyses_today": 3, "youtube_units_today": 142, "llm_tokens_month": 18230},
  "features": {"mock_mode": true, "channel_analytics": true, "competitor_mode": true, "thumbnail_vision": false},
  "data_modes_available": ["live", "mock"]
}
```

### 3.11 AUTH-11 `DELETE /auth/google/connection`

Revoke token tại Google (best-effort, lỗi mạng không chặn), set `oauth_connections.revoked_at`, set `channels.oauth_connection_id = NULL` và `is_owned = false` cho các kênh liên quan, audit `oauth.revoked`. `204` khi thành công, `404 OAUTH_CONNECTION_REQUIRED` khi không có kết nối.

### 3.12 ANL-09 `DELETE /analyses/{analysis_id}`

Xoá cứng `analyses` + cascade `agent_runs`, `agent_artifacts`, `evidence_items`, `reports` (file export xoá theo). Không xoá `usage_ledger` (giữ để tính quota). Audit `analysis.deleted`. `204` khi thành công. Không cho xoá khi `status in (queued, planning, running, synthesizing)` → `409 ANALYSIS_RUNNING` (phải huỷ trước).

## 4. Ma trận phân quyền

| Hành động | viewer | analyst | admin | owner |
|---|---|---|---|---|
| Xem dashboard, analysis, report | ✅ | ✅ | ✅ | ✅ |
| Tạo analysis, upload transcript | ❌ | ✅ | ✅ | ✅ |
| Xoá analysis của mình | ❌ | ✅ | ✅ | ✅ |
| Mời/xoá thành viên, đổi role | ❌ | ❌ | ✅ | ✅ |
| Liên kết OAuth kênh sở hữu | ❌ | ✅ | ✅ | ✅ |
| Đổi cài đặt workspace | ❌ | ❌ | ✅ | ✅ |
| Xoá workspace | ❌ | ❌ | ❌ | ✅ (thủ công ở Phase 7, chưa có endpoint trong v1) |

## 5. Hợp đồng với frontend

- Frontend **không** giữ refresh token trong JS; chỉ dùng access token trong memory (không localStorage).
- Mọi request kèm `X-Request-Id` do client sinh (UUIDv4) để đối chiếu log.
- Endpoint trả kết quả phân tích phải kèm `data_mode`; UI bắt buộc hiển thị banner khi `mock`.
- Không endpoint nào trả về `access_token_enc`, `refresh_token_enc`, `password_hash`, hay `YOUTUBE_API_KEY`.

## 6. Phiên bản hoá

`/api/v1` cố định đến khi có breaking change. Thay đổi không phá vỡ (thêm field, thêm endpoint) không tăng version. Deprecation: header `Deprecation` + 90 ngày.
