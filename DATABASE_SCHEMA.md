# DATABASE SCHEMA — BÌNH YOUTUBE VIDEO INTELLIGENCE AI

> Phiên bản: `0.1.0-phase0` · PostgreSQL 16 · SQLAlchemy 2.0 (typed) · Alembic
> Nguồn sự thật duy nhất cho schema. `API_SPECIFICATION.md` tham chiếu tên bảng trong tài liệu này.

## 1. Nguyên tắc thiết kế

1. **Multi-tenant shared schema**: mọi bảng thuộc tenant đều có `tenant_id UUID NOT NULL` + FK + index. Cách ly 3 lớp: (a) `tenant_id` chỉ đến từ claim `tid` của JWT, (b) mọi query qua repository có `tenant_id` từ `TenantContext`, (c) PostgreSQL Row-Level Security.
2. **UUID v4** cho mọi PK (`gen_random_uuid()`), không lộ thứ tự tạo.
3. **Thời gian** luôn `timestamptz`, mặc định `now()`.
4. **Không lưu số liệu "suy diễn" như sự thật.** Số liệu API nằm ở bảng snapshot/evidence; output của agent nằm ở `agent_artifacts.payload` với `kind` rõ ràng.
5. **Không lưu token OAuth dạng plaintext.** Chỉ ciphertext + `token_key_id` (xem `SECURITY_PLAN.md`).
6. **Soft delete** chỉ dùng cho `memberships` (`status`) và `invitations`; các bảng dữ liệu phân tích xoá cứng theo tenant để đảm bảo quyền xoá dữ liệu.

## 2. Catalog bảng

| # | Table | Mô tả | Tenant-scoped | API liên quan |
|---|---|---|---|---|
| 1 | `tenants` | Workspace của khách hàng | no | TEN-01, TEN-02, AUTH-01, AUTH-05 |
| 2 | `users` | Tài khoản người dùng toàn cục | no | AUTH-01, AUTH-02, AUTH-03, AUTH-05, AUTH-06, AUTH-07, TEN-03 |
| 3 | `memberships` | Quan hệ user ↔ tenant + role | yes | AUTH-01, AUTH-03, AUTH-05, AUTH-10, TEN-01, TEN-03, TEN-04, TEN-07 |
| 4 | `invitations` | Lời mời vào tenant | yes | AUTH-10, TEN-05, TEN-06 |
| 5 | `oauth_connections` | Token Google OAuth đã mã hoá | yes | AUTH-09, AUTH-11, CHN-02 |
| 6 | `channels` | Kênh YouTube theo dõi (sở hữu hoặc đối thủ) | yes | AUTH-11, CHN-01, CHN-02, CHN-03, CHN-05, CMP-01, ANL-01 |
| 7 | `videos` | Cache metadata video công khai | yes | VID-01, VID-02, VID-03, CHN-04, CHN-05, ANL-01 |
| 8 | `video_metrics_snapshots` | Ảnh chụp metrics công khai theo thời điểm | yes | VID-02, CHN-04, CHN-05 |
| 9 | `analyses` | Job phân tích (video/kênh/đối thủ) | yes | ANL-01, ANL-02, ANL-03, ANL-04, ANL-05, ANL-06, ANL-09, CMP-01, RPT-02, USG-01 |
| 10 | `agent_runs` | Lần chạy của từng agent trong analysis | yes | ANL-04, ANL-07 |
| 11 | `agent_artifacts` | Output có cấu trúc của agent | yes | ANL-08 |
| 12 | `evidence_items` | Bằng chứng/nguồn cho từng finding | yes | ANL-08 |
| 13 | `transcripts` | Transcript do người dùng tải lên | yes | VID-03, VID-04 |
| 14 | `reports` | Báo cáo đã tổng hợp và file export | yes | RPT-01, RPT-02, RPT-03, RPT-04 |
| 15 | `usage_ledger` | Sổ ghi quota YouTube và token AI | yes | SYS-03, USG-01 |
| 16 | `audit_logs` | Nhật ký hành động nhạy cảm | yes | AUTH-01, AUTH-02, AUTH-06, AUTH-07, AUTH-09, AUTH-10, AUTH-11, TEN-02, TEN-04, TEN-05, TEN-07, SYS-04 |
| 17 | `background_jobs` | Hàng đợi job trong Postgres | yes | ANL-01, ANL-05, ANL-06, CHN-05 |
| 18 | `refresh_tokens` | Phiên đăng nhập (hash refresh token, xoay vòng) | yes | AUTH-01, AUTH-02, AUTH-03, AUTH-04, AUTH-07 |
| 19 | `backup_runs` | Mỗi lượt backup object storage (kể cả lượt lỗi) | no | SYS-05, SYS-06 |
| 20 | `restore_drills` | Mỗi lượt diễn tập restore + kết quả xác minh SHA-256 | no | SYS-05, SYS-06 |
| 21 | `alert_deliveries` | Mỗi lần gửi cảnh báo (kênh, kết quả) cho cooldown | no | SYS-06 |
| 22 | `ops_flags` | Cờ vận hành dùng chung (bảo trì, trạng thái xoay khoá) | no | SYS-06, SYS-07 |

## 3. Chi tiết bảng

Cột chung cho hầu hết bảng: `id uuid PK`, `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at timestamptz NOT NULL DEFAULT now()` (trigger `set_updated_at`).

### 3.1 `tenants`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| name | varchar(120) | NOT NULL | Tên workspace |
| slug | varchar(80) | NOT NULL, UNIQUE | Dùng cho URL nội bộ |
| plan | tenant_plan | NOT NULL DEFAULT 'free' | Chỉ `free` ở Phase 1 |
| status | varchar(20) | NOT NULL DEFAULT 'active', CHECK IN ('active','suspended') | |
| settings | jsonb | NOT NULL DEFAULT '{}' | Ngôn ngữ, tuỳ chọn UI |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

### 3.2 `users`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| email | citext | NOT NULL, UNIQUE | Chuẩn hoá lowercase |
| password_hash | text | NULL | Argon2id; NULL nếu chỉ đăng nhập Google (Phase 6) |
| full_name | varchar(120) | NULL | |
| locale | varchar(10) | NOT NULL DEFAULT 'vi' | |
| is_email_verified | boolean | NOT NULL DEFAULT false | Phase 1 luôn false (chưa gửi email); bật xác thực ở Phase 7 |
| is_platform_admin | boolean | NOT NULL DEFAULT false | Quản trị nền tảng (không phải owner workspace); chỉ dùng cho vận hành, không cấp quyền xem dữ liệu tenant |
| status | varchar(20) | NOT NULL DEFAULT 'active', CHECK IN ('active','locked','deleted') | |
| failed_login_count | smallint | NOT NULL DEFAULT 0 | |
| locked_until | timestamptz | NULL | Khoá tạm sau nhiều lần sai |
| last_login_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_users_email` (unique đã bao phủ). `users` **không** có `tenant_id` vì một user có thể thuộc nhiều tenant.

### 3.3 `memberships`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| user_id | uuid | NOT NULL, FK → users(id) ON DELETE CASCADE | |
| role | membership_role | NOT NULL DEFAULT 'viewer' | owner/admin/analyst/viewer |
| status | varchar(20) | NOT NULL DEFAULT 'active', CHECK IN ('active','invited','disabled') | |
| invited_by | uuid | NULL, FK → users(id) | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (tenant_id, user_id)`. Index: `idx_memberships_user (user_id)`.
Bất biến: mỗi tenant luôn có **ít nhất một** `role='owner'` active; service chặn hạ/xoá owner cuối cùng (`409 LAST_OWNER`). Không dùng unique index vì tenant có thể có nhiều owner.

### 3.4 `invitations`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| email | citext | NOT NULL | |
| role | membership_role | NOT NULL DEFAULT 'viewer' | Không cho mời role owner |
| token_hash | text | NOT NULL, UNIQUE | SHA-256 của token gửi qua email |
| status | varchar(20) | NOT NULL DEFAULT 'pending', CHECK IN ('pending','accepted','revoked','expired') | |
| expires_at | timestamptz | NOT NULL | Mặc định +7 ngày |
| accepted_at | timestamptz | NULL | |
| created_by | uuid | NOT NULL, FK → users(id) | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: partial unique index `uq_invitations_pending (tenant_id, email) WHERE status='pending'` để không mời trùng.

### 3.5 `oauth_connections`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| user_id | uuid | NOT NULL, FK → users(id) ON DELETE CASCADE | Người đã cấp quyền |
| provider | varchar(20) | NOT NULL DEFAULT 'google' | |
| provider_account_id | varchar(120) | NOT NULL | `sub` của Google |
| scopes | text[] | NOT NULL | Ví dụ `yt-analytics.readonly` |
| access_token_enc | bytea | NOT NULL | AES-256-GCM ciphertext |
| refresh_token_enc | bytea | NULL | AES-256-GCM ciphertext |
| token_key_id | varchar(32) | NOT NULL | Hỗ trợ xoay khoá |
| expires_at | timestamptz | NULL | |
| revoked_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (tenant_id, user_id, provider)`. Token **không bao giờ** trả về API.
Bất biến: `channels.oauth_connection_id` phải trỏ tới connection **cùng tenant** (kiểm tra ở service + composite FK tuỳ chọn).

### 3.6 `channels`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| youtube_channel_id | varchar(32) | NOT NULL | `UC...` |
| title | varchar(200) | NOT NULL | |
| handle | varchar(80) | NULL | `@handle` |
| description | text | NULL | |
| thumbnail_url | text | NULL | Chỉ URL, không lưu ảnh |
| subscriber_count | bigint | NULL | Từ Data API, có thể ẩn → NULL |
| video_count | bigint | NULL | |
| view_count | bigint | NULL | |
| is_owned | boolean | NOT NULL DEFAULT false | true = kênh của tenant |
| oauth_connection_id | uuid | NULL, FK → oauth_connections(id) ON DELETE SET NULL | Chỉ khi `is_owned` |
| source | channel_source | NOT NULL DEFAULT 'public_api' | |
| last_synced_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (tenant_id, youtube_channel_id)`. Index: `idx_channels_tenant (tenant_id)`.

### 3.7 `videos`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| youtube_video_id | varchar(16) | NOT NULL | 11 ký tự thực tế, để 16 cho an toàn |
| channel_id | uuid | NULL, FK → channels(id) ON DELETE SET NULL | |
| title | text | NOT NULL | |
| description | text | NULL | |
| published_at | timestamptz | NULL | |
| duration_seconds | integer | NULL | Từ `contentDetails.duration` (ISO 8601 → giây) |
| tags | text[] | NULL | Công khai |
| category_id | varchar(10) | NULL | |
| default_language | varchar(10) | NULL | |
| thumbnail_url | text | NULL | URL công khai |
| privacy_status | varchar(20) | NULL | `public`/`unlisted`/`private` |
| first_seen_at | timestamptz | NOT NULL DEFAULT now() | |
| last_synced_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (tenant_id, youtube_video_id)`.

### 3.8 `video_metrics_snapshots`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| video_id | uuid | NOT NULL, FK → videos(id) ON DELETE CASCADE | |
| captured_at | timestamptz | NOT NULL DEFAULT now() | |
| view_count | bigint | NULL | |
| like_count | bigint | NULL | |
| comment_count | bigint | NULL | |
| favorite_count | bigint | NULL | |
| source | evidence_source | NOT NULL DEFAULT 'youtube_data_api' | |
| raw | jsonb | NULL | Payload gốc để audit |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (video_id, captured_at, source)`.
**Không có cột CTR/retention/impressions/revenue** — các chỉ số đó chỉ tồn tại khi gọi Analytics API, lưu trong `evidence_items.payload` với `source_type='youtube_analytics_api'` và không được nội suy cho video công khai.

### 3.9 `analyses`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| created_by | uuid | NOT NULL, FK → users(id) | |
| mode | analysis_mode | NOT NULL | video_public/channel_owned/competitor |
| data_mode | data_mode | NOT NULL DEFAULT 'live' | live/mock |
| status | analysis_status | NOT NULL DEFAULT 'queued' | |
| target_video_id | uuid | NULL, FK → videos(id) ON DELETE SET NULL | |
| target_channel_id | uuid | NULL, FK → channels(id) ON DELETE SET NULL | |
| competitor_channel_ids | uuid[] | NULL | Chỉ mode competitor; không FK, service kiểm tra tenant sở hữu từng kênh |
| params | jsonb | NOT NULL DEFAULT '{}' | Ngôn ngữ, độ sâu phân tích |
| plan | jsonb | NULL | Plan của Master Director |
| summary | jsonb | NULL | Payload báo cáo tổng hợp |
| partial | boolean | NOT NULL DEFAULT false | true khi có agent bị skip/fail không bắt buộc |
| error_code | varchar(64) | NULL | |
| error_message | text | NULL | Không chứa stack trace/secret |
| started_at | timestamptz | NULL | |
| finished_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_analyses_tenant_created (tenant_id, created_at DESC)`, `idx_analyses_status (status)`.
CHECK: mode `competitor` yêu cầu `competitor_channel_ids` không rỗng; mode `channel_owned` yêu cầu `target_channel_id` không NULL.

### 3.10 `agent_runs`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| analysis_id | uuid | NOT NULL, FK → analyses(id) ON DELETE CASCADE | |
| agent_key | agent_key | NOT NULL | 11 giá trị (gồm master_director) |
| step_no | smallint | NOT NULL | Thứ tự trong plan |
| status | agent_run_status | NOT NULL DEFAULT 'pending' | |
| attempt | smallint | NOT NULL DEFAULT 1 | |
| resumed | boolean | NOT NULL DEFAULT false | `true` khi bước lấy lại từ checkpoint của lần chạy trước |
| skip_reason | varchar(64) | NULL | Ví dụ `no_analytics_scope` |
| error_code | varchar(64) | NULL | |
| error_message | text | NULL | |
| tokens_in | integer | NULL | |
| tokens_out | integer | NULL | |
| duration_ms | integer | NULL | |
| started_at | timestamptz | NULL | |
| finished_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (analysis_id, step_no, attempt)`. Index: `idx_agent_runs_analysis (analysis_id)`,
`idx_agent_runs_step_status (analysis_id, step_no, status)` (tra checkpoint khi job thử lại).

### 3.11 `agent_artifacts`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| analysis_id | uuid | NOT NULL, FK → analyses(id) ON DELETE CASCADE | |
| agent_run_id | uuid | NOT NULL, FK → agent_runs(id) ON DELETE CASCADE | |
| agent_key | agent_key | NOT NULL | |
| artifact_version | varchar(10) | NOT NULL DEFAULT '1.0' | |
| data_mode | data_mode | NOT NULL | Không trộn live/mock |
| payload | jsonb | NOT NULL | Envelope `AgentArtifact` (xem SYSTEM_ARCHITECTURE §6) |
| confidence_avg | numeric(4,3) | NULL | Trung bình confidence của findings |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (agent_run_id)`. CHECK: `payload->>'agent_key' = agent_key::text`.

### 3.12 `evidence_items`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| analysis_id | uuid | NOT NULL, FK → analyses(id) ON DELETE CASCADE | |
| source_type | evidence_source | NOT NULL | youtube_data_api/youtube_analytics_api/user_upload/derived/manual |
| source_url | text | NULL | Link công khai để người dùng kiểm chứng |
| api_method | varchar(64) | NULL | Ví dụ `videos.list` |
| api_params | jsonb | NULL | Tham số đã dùng (không chứa token) |
| retrieved_at | timestamptz | NOT NULL DEFAULT now() | |
| excerpt | text | NULL | Trích dẫn ngắn (≤ 500 ký tự) |
| payload | jsonb | NULL | Dữ liệu gốc đã lọc |
| checksum | varchar(64) | NULL | SHA-256 payload, phát hiện sửa đổi |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_evidence_analysis (analysis_id)`.

### 3.13 `transcripts`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| video_id | uuid | NOT NULL, FK → videos(id) ON DELETE CASCADE | |
| language | varchar(10) | NOT NULL DEFAULT 'vi' | |
| format | varchar(10) | NOT NULL, CHECK IN ('srt','vtt','plain') | |
| storage_path | text | NOT NULL | Ngoài webroot |
| source | varchar(20) | NOT NULL DEFAULT 'user_upload' | **Chỉ** user_upload ở Phase 1–3 |
| uploaded_by | uuid | NOT NULL, FK → users(id) | |
| word_count | integer | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (video_id, language, format)`.

### 3.14 `reports`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| analysis_id | uuid | NOT NULL, FK → analyses(id) ON DELETE CASCADE | |
| title | varchar(200) | NOT NULL | |
| format | report_format | NOT NULL DEFAULT 'markdown' | |
| status | varchar(20) | NOT NULL DEFAULT 'ready', CHECK IN ('pending','ready','failed') | |
| storage_path | text | NULL | File export (nếu có) |
| watermark | varchar(10) | NOT NULL DEFAULT 'none', CHECK IN ('none','mock') | `mock` khi data_mode = mock |
| created_by | uuid | NOT NULL, FK → users(id) | |
| expires_at | timestamptz | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_reports_tenant_created (tenant_id, created_at DESC)`.

### 3.15 `usage_ledger`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| analysis_id | uuid | NULL, FK → analyses(id) ON DELETE SET NULL | |
| kind | usage_kind | NOT NULL | youtube_unit/llm_token_in/llm_token_out/analysis_run |
| quantity | numeric(12,2) | NOT NULL | |
| unit | varchar(20) | NOT NULL | `unit`, `token`, `run` |
| provider | varchar(40) | NULL | `youtube`, `gemini`, `mock` |
| model | varchar(80) | NULL | |
| occurred_at | timestamptz | NOT NULL DEFAULT now() | |
| metadata | jsonb | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_usage_tenant_time (tenant_id, occurred_at DESC)`. Dùng để chặn vượt quota ngày/tháng.

### 3.16 `audit_logs`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NULL, FK → tenants(id) ON DELETE SET NULL | NULL cho sự kiện trước khi có tenant; giữ log khi tenant bị xoá |
| actor_user_id | uuid | NULL, FK → users(id) ON DELETE SET NULL | |
| action | varchar(64) | NOT NULL | `auth.login`, `member.role_changed`, ... |
| resource_type | varchar(40) | NULL | |
| resource_id | uuid | NULL | |
| ip_hash | varchar(64) | NULL | SHA-256 + pepper, không lưu IP thô |
| user_agent_hash | varchar(64) | NULL | |
| metadata | jsonb | NULL | Không chứa token/password |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

### 3.17 `background_jobs`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | |
| kind | varchar(40) | NOT NULL | `analysis.run`, `channel.sync`, `report.export`, `oauth.reencrypt` |
| status | job_status | NOT NULL DEFAULT 'queued' | |
| payload | jsonb | NOT NULL DEFAULT '{}' | `analysis_id`, `channel_id`, ... |
| attempts | smallint | NOT NULL DEFAULT 0 | |
| max_attempts | smallint | NOT NULL DEFAULT 3 | |
| run_after | timestamptz | NOT NULL DEFAULT now() | Backoff |
| locked_at | timestamptz | NULL | |
| locked_by | varchar(80) | NULL | Worker id |
| last_error | text | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |
| updated_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_jobs_claim (status, run_after)`.

### 3.18 `refresh_tokens`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK | |
| tenant_id | uuid | NOT NULL, FK → tenants(id) ON DELETE CASCADE | Phiên gắn với tenant đã chọn |
| user_id | uuid | NOT NULL, FK → users(id) ON DELETE CASCADE | |
| token_hash | text | NOT NULL, UNIQUE | SHA-256 của refresh token (không lưu plaintext) |
| family_id | uuid | NOT NULL | Chuỗi phiên; reuse detection thu hồi cả family |
| issued_at | timestamptz | NOT NULL DEFAULT now() | |
| expires_at | timestamptz | NOT NULL | Mặc định +14 ngày |
| used_at | timestamptz | NULL | Thời điểm rotate |
| revoked_at | timestamptz | NULL | |
| revoked_reason | varchar(40) | NULL | `logout`/`rotated`/`reuse_detected`/`password_reset` |
| ip_hash | varchar(64) | NULL | Không lưu IP thô |
| user_agent_hash | varchar(64) | NULL | |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Constraints: `UNIQUE (token_hash)`. Index: `idx_refresh_tokens_family (family_id)`, `idx_refresh_tokens_user (user_id)`.
Bất biến: mỗi lần refresh tạo bản ghi mới và set `used_at` cho bản ghi cũ; dùng lại token đã `used_at` → thu hồi toàn bộ `family_id`.

### 3.19 Bảng hạ tầng vận hành (migration `0010`, `0012`)

Bốn bảng **không** có `tenant_id` và **không** bật RLS: chúng chỉ chứa dữ liệu vận hành của nền tảng
(không có dữ liệu người dùng), chỉ role dịch vụ đọc/ghi được. Quyền: `app_worker` SELECT/INSERT/UPDATE
(backup, drill, cảnh báo), `app_rw` chỉ SELECT (metrics, ops status), `app_auth` không có quyền,
`app_migrator` là chủ bảng.

#### `backup_runs`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK DEFAULT gen_random_uuid() | |
| run_id | varchar(40) | NOT NULL, UNIQUE | Dạng `byvia-<UTC ISO>` |
| status | varchar(20) | NOT NULL | `ok`/`failed`/`skipped` |
| started_at | timestamptz | NOT NULL | |
| finished_at | timestamptz | NULL | |
| destination_kind | varchar(10) | NULL | `file` hoặc `s3` |
| object_count | integer | NULL | Số object đã đẩy |
| total_bytes | bigint | NULL | |
| duration_seconds | double precision | NULL | |
| error | text | NULL | Thông điệp lỗi đã lọc credential |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_backup_runs_status_started (status, started_at)` — dùng cho đếm thất bại và tuổi backup.

#### `restore_drills`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK DEFAULT gen_random_uuid() | |
| run_id | varchar(40) | NOT NULL | `drill-<UTC ISO>` |
| source | varchar(300) | NOT NULL | Bản backup được khôi phục (đã bỏ credential) |
| status | varchar(20) | NOT NULL | `ok`/`failed`/`skipped` |
| started_at / finished_at | timestamptz | NOT NULL / NULL | |
| duration_seconds | double precision | NULL | |
| objects_restored / objects_verified | integer | NULL | Số object tải về / số object khớp SHA-256 |
| bytes_restored | bigint | NULL | |
| verified | boolean | NULL | `true` chỉ khi mọi object khớp hash |
| error | text | NULL | |

Index: `idx_restore_drills_status_started (status, started_at)`.

#### `alert_deliveries`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK DEFAULT gen_random_uuid() | |
| alert_key | varchar(120) | NOT NULL | Khoá cảnh báo (`backup.failed`, `backup.stale`, …) |
| channel | varchar(20) | NOT NULL | `email`/`webhook`/`slack`/`log` |
| severity | varchar(10) | NOT NULL | `info`/`warning`/`critical` |
| ok | boolean | NOT NULL | Kết quả gửi (cảnh báo không im lặng) |
| detail | text | NULL | Lỗi gửi nếu có |
| created_at | timestamptz | NOT NULL DEFAULT now() | |

Index: `idx_alert_deliveries_key_created (alert_key, created_at)` — dùng cho cooldown.

#### `ops_flags`

| Column | Type | Constraints | Ghi chú |
|---|---|---|---|
| id | uuid | PK DEFAULT gen_random_uuid() | |
| name | varchar(60) | NOT NULL, UNIQUE | `maintenance_mode`, `rls_rotation` |
| value | jsonb | NOT NULL DEFAULT `{}` | Nội dung cờ (lý do, trạng thái xoay khoá) |
| expires_at | timestamptz | NULL | Cửa sổ bảo trì tự hết hạn |
| created_at / updated_at | timestamptz | NOT NULL DEFAULT now() | Trigger `updated_at` chung |

Bất biến: `maintenance_mode` hết hạn thì coi như tắt; gate đọc qua cache 5 giây và cache bị xoá ngay khi
admin đổi cờ, nên hiệu lực tức thì.

## 4. Enum chính thức

| Enum | Giá trị | Ghi chú |
|---|---|---|
| `tenant_plan` | `free` | Chỉ free ở giai đoạn 0 đồng |
| `membership_role` | `owner`, `admin`, `analyst`, `viewer` | owner không mời được qua invitation |
| `analysis_mode` | `video_public`, `channel_owned`, `competitor` | |
| `data_mode` | `live`, `mock` | |
| `analysis_status` | `queued`, `planning`, `running`, `synthesizing`, `completed`, `failed`, `cancelled` | |
| `agent_key` | `master_director`, `video_intelligence`, `hook_analyst`, `retention_analyst`, `viral_title`, `seo_specialist`, `thumbnail_expert`, `cta_engagement`, `analytics_detective`, `competitor_intelligence`, `content_strategist` | 11 giá trị, khớp registry |
| `agent_run_status` | `pending`, `running`, `succeeded`, `failed`, `skipped` | |
| `evidence_source` | `youtube_data_api`, `youtube_analytics_api`, `user_upload`, `derived`, `manual` | |
| `channel_source` | `public_api`, `analytics_api` | |
| `report_format` | `markdown`, `json`, `pdf` | `pdf` chỉ Phase 6 |
| `usage_kind` | `youtube_unit`, `llm_token_in`, `llm_token_out`, `analysis_run` | |
| `job_status` | `queued`, `running`, `succeeded`, `failed`, `cancelled` | |

## 5. Row-Level Security

Áp dụng cho **16 bảng** có `tenant_id` (tất cả trừ `tenants` và `users`) ở migration `0002`, bổ sung 2 bảng toàn cục
`users`/`tenants` ở migration `0003`, siết lại toàn bộ ở migration `0004` — tổng **18 bảng** được bật RLS với
**25 policy**: 15 `tenant_isolation` + 4 policy tách theo lệnh trên `memberships` (`memberships_select`,
`memberships_insert`, `memberships_update`, `memberships_delete`) + 3 policy tự thân trên `users` + 3 trên `tenants`.

`FORCE ROW LEVEL SECURITY` chỉ được bật cho `users`/`tenants` ở `0003`; 16 bảng còn lại được bật ở `0005`
(trước đó chủ bảng `app_migrator` đọc được dữ liệu mọi tenant — xem `SECURITY_PLAN.md` §17 F-2).

Migration `0006_identity_signing` thay gốc tin cậy: policy không đọc GUC trần mà đọc danh tính **đã ký HMAC**
qua `app_identity_verified_context()`. Bảng hạ tầng `app_rls_secret` (không nằm trong catalog 18 bảng nghiệp vụ)
giữ khoá ký: `ENABLE` + `FORCE ROW LEVEL SECURITY`, **0 policy**, chủ sở hữu `app_definer`, không grant cho
`app_rw`/`app_auth`/`app_worker`/`app_migrator` — nên chỉ hàm `SECURITY DEFINER` đọc được.

```sql
-- migration 0002_rls: bật RLS (policy mặc định theo GUC)
ALTER TABLE analyses ENABLE ROW LEVEL SECURITY;

-- migration 0005_force_rls: chủ bảng cũng phải chịu policy
ALTER TABLE analyses FORCE ROW LEVEL SECURITY;

-- migration 0006: danh tính đã ký + membership thật; worker chỉ tenant của job
CREATE POLICY tenant_isolation ON analyses FOR ALL
  USING (
    (tenant_id = app_current_tenant_id()
     AND tenant_id IN (SELECT app_authorized_tenant_ids()))
    OR tenant_id = app_identity_verified_worker_tenant()
  )
  WITH CHECK (
    (tenant_id = app_current_tenant_id()
     AND tenant_id IN (SELECT app_authorized_tenant_ids()))
    OR tenant_id = app_identity_verified_worker_tenant()
  );
```

`app_current_user_id()`/`app_current_tenant_id()` từ `0006` trả `NULL` nếu chữ ký không hợp lệ, nên mọi policy
cũ tự động fail-closed.

Quy tắc vận hành:

- `app_rw`/`app_auth`/`app_worker` **không** có `BYPASSRLS`. `app_migrator` sở hữu schema (DDL); từ `0005` mọi bảng
  tenant `FORCE ROW LEVEL SECURITY` nên role này **cũng** bị policy chặn khi đọc dữ liệu (trước `0005` chủ bảng bỏ qua RLS).
  Chỉ `app_definer` (`NOLOGIN`) có `BYPASSRLS` và chỉ dùng được qua các hàm `SECURITY DEFINER` đã liệt kê.
  Từ `0009`, `app_definer` có thêm `SELECT` trên `analyses` (chỉ để `worker_tenant_ids_with_stale_work` đếm tenant kẹt).
- Role ứng dụng **không** có `CREATE` trên schema `public` hay trên database (`0005`), nên không tạo được hàm/bảng
  trùng tên để che hàm policy.
- Mỗi transaction: `SET LOCAL` bốn biến `app.user_id`, `app.tenant_id`, `app.identity_exp`, `app.identity_sig`
  (SQLAlchemy event hook `after_begin`). Chữ ký do `app/core/identity.py` tạo bằng `RLS_SIGNING_KEY`.
- Job worker `SET LOCAL` ba biến `app.worker_tenant`, `app.worker_exp`, `app.worker_sig` theo
  `background_jobs.tenant_id`; không dùng biến danh tính người dùng.
- Thiếu GUC hoặc chữ ký sai/hết hạn → danh tính `NULL` → policy trả 0 dòng (fail-closed).
- Đặt `app.tenant_id` sang tenant khác (SQL injection) vẫn **0 dòng**: chữ ký phủ cả `user_id` lẫn `tenant_id`, và
  `app_authorized_tenant_ids()` đọc membership thật; ghi sang tenant khác → vi phạm `WITH CHECK`.
- Worker chỉ thấy tenant đã ký trong `app.worker_tenant`; nhánh `current_user = 'app_worker'` (đọc mọi tenant) đã bị xoá
  ở `0006`. Hàm xác minh worker còn đòi `session_user = 'app_worker'`.
- Test bắt buộc: tenant A không đọc được 1 dòng nào của tenant B trên cả 16 bảng.
- `audit_logs` có policy riêng: `app_rw` chỉ thấy dòng cùng tenant; dòng `tenant_id IS NULL` chỉ đọc được bằng role `app_auditor` (dùng cho SYS-04).

### 5.1 Bảng toàn cục `users` và `tenants` (migration `0003`)

Hai bảng này không có `tenant_id` nên policy `tenant_isolation` không dùng được. Thay vào đó:

```sql
-- users: chỉ thấy chính mình
CREATE POLICY users_self_select ON users FOR SELECT USING (id = app_current_user_id());
CREATE POLICY users_self_insert ON users FOR INSERT WITH CHECK (id = app_current_user_id());
CREATE POLICY users_self_update ON users FOR UPDATE
  USING (id = app_current_user_id()) WITH CHECK (id = app_current_user_id());
REVOKE DELETE, TRUNCATE ON users FROM app_rw;

-- tenants: chỉ thấy tenant hiện tại **và** phải là thành viên (migration 0007)
CREATE POLICY tenants_self_select ON tenants FOR SELECT USING (
  id = app_current_tenant_id()
  AND (id IN (SELECT app_authorized_tenant_ids())   -- thành viên active
       OR app_tenant_has_no_members(id)             -- tenant vừa tạo lúc đăng ký (INSERT … RETURNING)
       OR app_invitation_allows_membership(id))     -- đang nhận lời mời
);
CREATE POLICY tenants_self_insert ON tenants FOR INSERT WITH CHECK (id = app_current_tenant_id());
CREATE POLICY tenants_self_update ON tenants FOR UPDATE
  USING (id = app_current_tenant_id() AND id IN (SELECT app_authorized_tenant_ids()))
  WITH CHECK (id = app_current_tenant_id() AND id IN (SELECT app_authorized_tenant_ids()));
REVOKE DELETE, TRUNCATE ON tenants FROM app_rw;
```

Hệ quả: đăng ký tài khoản sinh `id` phía client và đặt `app.user_id`/`app.tenant_id` trước khi `INSERT`
(điều kiện `WITH CHECK`). Mọi nhu cầu đọc toàn cục dùng hàm `SECURITY DEFINER` (pin `search_path`):

| Hàm | Trả về | Dùng ở |
|---|---|---|
| `app_identity_verified_context()` | `(user_id, tenant_id)` đã xác minh HMAC + hạn; `NULL` nếu sai | mọi policy, `app_current_user_id()`, `app_current_tenant_id()` |
| `app_identity_verified_worker_tenant()` | tenant của job nếu chữ ký worker hợp lệ **và** `session_user = 'app_worker'` | nhánh worker của policy |
| `auth_user_by_email(citext)` | 1 user theo email: `id, email, full_name, status, is_email_verified, failed_login_count, locked_until, last_login_at` (**không** còn `password_hash` từ `0004`) | đăng nhập, quên mật khẩu, kiểm tra email trùng, mời thành viên |
| `auth_credentials_by_email(citext)` | `(id, password_hash)` — chỉ `app_auth` được EXECUTE | xác thực mật khẩu |
| `auth_password_hash_by_id(uuid)` | `password_hash` — chỉ `app_auth` được EXECUTE | đổi mật khẩu, kiểm tra token reset |
| `auth_tenant_slug_exists(text)` | boolean | sinh slug workspace |
| `tenant_member_directory()` | `id, email, full_name, status` của thành viên tenant hiện tại | TEN-03 (không đọc `users`) |
| `my_workspaces()` | `tenant_id, name, slug, role` của user hiện tại | AUTH-07 `/auth/me` |
| `worker_tenant_ids_with_jobs()` | tenant có job đến hạn | worker `background_jobs` |

Rủi ro tồn dư: `auth_user_by_email` trả `password_hash` cho **một** email cụ thể (bắt buộc để xác thực mật khẩu);
không có đường đọc hàng loạt.

## 6. Chỉ mục và hiệu năng

| Index | Bảng | Mục đích |
|---|---|---|
| `idx_<table>_tenant` | 16 bảng tenant-scoped | Bắt buộc cho RLS + truy vấn theo tenant |
| `idx_memberships_user` | memberships | Liệt kê tenant của user khi login |
| `idx_refresh_tokens_family` | refresh_tokens | Thu hồi cả chuỗi phiên |
| `idx_refresh_tokens_user` | refresh_tokens | Thu hồi mọi phiên của user |
| `idx_channels_tenant` | channels | Danh sách kênh theo tenant |
| `idx_analyses_tenant_created` | analyses | Lịch sử phân tích (sort mới nhất) |
| `idx_analyses_status` | analyses | Worker quét job |
| `idx_agent_runs_analysis` | agent_runs | Timeline agent của 1 analysis |
| `idx_evidence_analysis` | evidence_items | Join evidence khi render report |
| `idx_usage_tenant_time` | usage_ledger | Tính quota ngày/tháng |
| `idx_jobs_claim` | background_jobs | `FOR UPDATE SKIP LOCKED` |

## 7. Lưu trữ và vòng đời dữ liệu

| Dữ liệu | Thời hạn | Cơ chế |
|---|---|---|
| `videos`, `video_metrics_snapshots` | 180 ngày kể từ lần sync cuối | Job dọn dẹp hằng tuần |
| `agent_artifacts`, `evidence_items` | Theo `analyses`, xoá cascade | Xoá analysis = xoá toàn bộ |
| `reports` file export | 30 ngày | `expires_at` + job xoá file |
| `audit_logs` | 365 ngày | Không xoá theo tenant khi tenant bị xoá (giữ `tenant_id` NULL hoá) |
| `transcripts` | Theo video/tenant | Xoá khi user xoá |

## 8. Migration plan

| Revision | Nội dung |
|---|---|
| `0001_initial` | Extensions (`pgcrypto`, `citext`), 18 bảng, enum, index, trigger `updated_at` |
| `0002_rls` | Bật RLS + policy cho 16 bảng, tạo role `app_rw` và `app_auditor` |
| `0003_least_privilege` | RLS theo hàng cho `users`/`tenants`, 6 policy, thu hồi `DELETE`, 5 hàm `SECURITY DEFINER` |
| `0004_security_roles` | Tách role `app_auth`/`app_worker`/`app_migrator`/`app_definer`, chuyển ownership schema, policy theo membership, cô lập cột `password_hash` |
| `0005_force_rls` | `FORCE ROW LEVEL SECURITY` cho toàn bộ 18 bảng tenant + thu hồi `CREATE` trên schema `public`/database khỏi role ứng dụng |
| `0006_identity_signing` | Ký HMAC identity context (`app.identity_*`, `app.worker_*`), bảng `app_rls_secret`, xoá nhánh worker đọc mọi tenant, siết thuộc tính role |
| `0007_harden_tenants_visibility` | `tenants_self_select/update` đòi membership (đóng R-3); ngoại lệ có kiểm soát: tenant rỗng lúc đăng ký, lời mời đang chờ |
| `0008_resume_and_stale_sweep` | `agent_runs.resumed` + index `idx_agent_runs_step_status`; hàm `worker_tenant_ids_with_stale_work(cutoff)` (`SECURITY DEFINER`, chủ `app_definer`, `EXECUTE` cho `app_worker`) để worker tìm tenant có analysis/job kẹt |
| `0009_definer_analyses_select` | `GRANT SELECT ON analyses TO app_definer` — hàm phát hiện việc kẹt cần đọc `analyses`; hàm chỉ trả `tenant_id` |
| `0010_ops_monitoring` | Bốn bảng vận hành `backup_runs`, `restore_drills`, `alert_deliveries`, `ops_flags` + quyền `app_worker`/`app_rw` |
| `0011_rls_dual_key` | `app_rls_secret.previous_secret`/`rotated_at`, hàm `app_identity_signature_matches` chấp nhận 2 khoá (xoay `RLS_SIGNING_KEY` không downtime) |
| `0012_ops_table_ownership` | Đưa 4 bảng vận hành về chủ `app_migrator` khi `0010` chạy bằng superuser; cấp lại quyền worker/rw |

Alembic: `backend/migrations/`, URL đọc từ `MIGRATION_DATABASE_URL` (không hardcode, không fallback sang `DATABASE_URL`
của ứng dụng — `backend/migrations/env.py`).

## 9. Ghi chú triển khai Phase 1 (đã chạy thật trên PostgreSQL 16)

- **Migration đã áp dụng**: `0001_initial_schema` (18 bảng, 12 enum, extension `citext` + `pgcrypto`), `0002_rls`,
  `0003_least_privilege`, `0004_security_roles` (25 policy, 5 role, cột `password_hash` bị cô lập) và
  `0005_force_rls` (18/18 bảng `FORCE ROW LEVEL SECURITY`).
- **Đã kiểm chứng migration trên DB đang có dữ liệu**: nâng một database đang ở `0004` (2 tenant, 2 user, 2 channel,
  1 membership) lên `0005` → dữ liệu giữ nguyên, `forced=18`; `downgrade 0004` → `forced=2`; `upgrade head` lại → `forced=18`.
  Lưu ý cho migration sau: vì bảng đã `FORCE RLS`, backfill bằng `app_migrator` phải `NO FORCE ROW LEVEL SECURITY`
  tạm thời rồi bật lại.
- **Role**: `app_rw` (API), `app_auth` (xác thực, được EXECUTE hàm hash), `app_worker` (job, không chạm `users`/`tenants`),
  `app_migrator` (chủ schema), `app_definer` (`NOLOGIN BYPASSRLS`, chủ hàm definer), `app_auditor` (đọc kiểm toán).
  `app_rw` bị `REVOKE DELETE` trên `audit_logs`, `users`, `tenants`. Migration đầu tiên chạy bằng role owner của database
  (cần quyền tạo schema); từ `0004` mọi object thuộc `app_migrator`.
- **Biến phiên RLS**: `app.user_id`, `app.tenant_id`, `app.identity_exp`, `app.identity_sig`,
  `app.worker_tenant`, `app.worker_exp`, `app.worker_sig`, `app.invitation_token`, `app.refresh_token` — đặt bằng
  `set_config(..., true)` trong transaction (`SET LOCAL`), nên không rò rỉ giữa các request dùng lại connection.
  `app.invitation_token`/`app.refresh_token` là capability token: policy cho đọc đúng hàng có hash khớp.
- **Policy đặc biệt**: `memberships`/`refresh_tokens` cho phép đọc theo `app.user_id` (chọn workspace khi đăng nhập,
  thu hồi phiên), `invitations` cho phép đọc theo `app.invitation_token`, `refresh_tokens` cho phép đọc theo
  `app.refresh_token`. Mọi `WITH CHECK` vẫn giới hạn theo tenant hoặc user.
- **Audit toàn cục**: bản ghi `audit_logs.tenant_id IS NULL` (ví dụ đăng nhập thất bại) được phép ghi nhưng không
  đọc được từ phiên tenant. Vì `INSERT ... RETURNING` cũng chịu policy `SELECT`, service audit sinh `id` và
  `created_at` phía client để không dùng `RETURNING`.
- **Token đặt lại mật khẩu là stateless**: JWT 30 phút, claim `pwf` = vân tay `password_hash`, nên token tự vô hiệu
  sau khi đổi mật khẩu — không cần bảng riêng, không lệch với 18 bảng ở trên.
- **Worker** claim job theo từng tenant: `worker_tenant_ids_with_jobs()` chỉ trả `tenant_id` có job đến hạn (đường đọc
  chéo tenant duy nhất còn lại, không chứa dữ liệu người dùng), sau đó ký context worker cho tenant đó rồi
  `FOR UPDATE SKIP LOCKED`. Không cần role `BYPASSRLS` nào đăng nhập được.
- **`0006` cần credential migration mạnh hơn**: phải `CREATE OR REPLACE` các hàm thuộc `app_definer` (superuser hoặc
  thành viên `app_definer`); migration kiểm tra trước và báo lỗi rõ ràng. Credential này chỉ ở service `migrate`.
- **Downgrade không drop role**: `app_rw`/`app_auditor` là đối tượng cấp cluster (dùng chung mọi database trên cùng
  server), nên `0002_rls.downgrade()` chỉ thu hồi policy/quyền trong database hiện tại. Nhờ vậy
  `upgrade head → downgrade base → upgrade head` chạy được mà không phá database dev/test khác.
- **Đã kiểm chứng tự động**: migration đảo ngược, không lệch cột giữa ORM và DB, và 12 enum khớp `pg_enum`
  (`tests/integration/test_migrations.py`).
- **`0003` không xoá dữ liệu**: chỉ bật RLS, tạo policy, thu hồi `DELETE`, tạo hàm. Downgrade khôi phục đúng quyền
  mà `0002` đã cấp. `tests/integration/test_migration_safety.py` chặn `DROP ROLE`/`DROP DATABASE`/`DROP SCHEMA`/
  `TRUNCATE TABLE`/`DELETE FROM` trong mọi migration và chặn `DROP TABLE` trong downgrade của `0002`/`0003`.
