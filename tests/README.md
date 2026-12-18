# tests/

Kiểm thử toàn hệ thống.

## Trạng thái

**Phase 0: chưa có test.** Bắt đầu từ Phase 1 (`TASK_TRACKER.md` T1-10).

## Cấu trúc

```
tests/
├── unit/         # parser, validator, crypto, ai_gateway (mock provider)
├── integration/  # API + PostgreSQL thật (Docker), SSE, export
└── isolation/    # 4 test đa tenant bắt buộc + RLS trực tiếp
```

## Yêu cầu tối thiểu trước khi sang Phase 2

| Test | Kỳ vọng |
|---|---|
| `test_tenant_isolation_reads` | tenant A đọc analysis của B → 404 |
| `test_tenant_isolation_writes` | tenant A sửa membership của B → 404 |
| `test_rls_direct_sql` | role `app_rw` không set `app.tenant_id` → 0 dòng |
| `test_id_enumeration` | 50 ID ngẫu nhiên → 100% 404 |
| `test_auth_flow` | register → login → refresh → logout |
| `test_refresh_reuse` | dùng lại refresh token cũ → thu hồi phiên |

Chạy: `pytest tests -q` (cần `DATABASE_URL` trỏ DB test).
