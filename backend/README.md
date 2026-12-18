# backend/

FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL 16.

## Trạng thái

**Phase 0: chưa có mã nguồn.** Khung dự án ở Phase 1 (`TASK_TRACKER.md` T1-01 → T1-10).

## Cấu trúc dự kiến

```
backend/
├── app/
│   ├── main.py           # tạo app, middleware, mount router
│   ├── core/             # settings, security, logging, errors, rate limit
│   ├── api/v1/routers/   # 1 file / nhóm endpoint (auth, tenants, analyses, ...)
│   ├── models/           # SQLAlchemy models (18 bảng)
│   ├── schemas/          # Pydantic request/response
│   ├── services/         # nghiệp vụ: analysis, report, usage, tenancy
│   └── db/               # session, base, tenant context, repositories
├── migrations/           # Alembic: 0001_initial, 0002_rls
├── requirements.txt
└── Dockerfile
```

## Quy ước

- Router không chứa nghiệp vụ; chỉ validate → gọi service.
- Mọi query đi qua repository có `tenant_id`; RLS là lớp bảo vệ thứ hai.
- `tenant_id` không bao giờ đọc từ body/query.

Xem `DATABASE_SCHEMA.md` và `API_SPECIFICATION.md`.
