# backend/

FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL 16. **Phase 1 đã hoàn thành** (T1-01 → T1-11).

## Cấu trúc thực tế

```
backend/
├── app/
│   ├── main.py              # tạo app, middleware request-id + security headers, mount /api/v1
│   ├── worker.py            # worker background_jobs (claim theo tenant, SKIP LOCKED)
│   ├── core/                # config, security (Argon2/JWT/AES-GCM), errors, logging, rate_limit, net
│   ├── api/v1/
│   │   ├── router.py        # gộp router
│   │   └── routers/         # health, meta, auth, tenants
│   ├── db/                  # base (Base + 12 enum + mixin), session (RLS), deps (auth/tenant/RBAC)
│   ├── models/              # models (22 bảng): identity, youtube, analysis, ops
│   ├── schemas/             # common, auth, tenant
│   └── services/            # auth, tenancy, usage (quota), jobs, audit, email, storage
├── migrations/
│   ├── env.py               # async, dùng MIGRATION_DATABASE_URL
│   └── versions/            # 0001_initial_schema, 0002_rls
├── alembic.ini
├── requirements.txt
├── requirements-dev.txt
└── Dockerfile
```

## Quy ước

- Router không chứa nghiệp vụ; chỉ validate → gọi service → `await db.commit()`.
- Mọi truy vấn bảng tenant-scoped chạy trong session có `app.tenant_id` (RLS là lớp bảo vệ thứ hai).
- `tenant_id` của tài nguyên luôn lấy từ JWT (`tid`), không đọc từ body/query.
- Bảng không có `tenant_id` (`users`, `tenants`) chỉ dùng cho luồng xác thực/workspace.
- `INSERT ... RETURNING` không dùng cho `audit_logs` toàn cục (policy SELECT sẽ chặn) — sinh `id`/`created_at` phía client.
- Không log secret; IP/user-agent trong audit được hash kèm `SECRET_KEY`.

## Lệnh thường dùng

```bash
alembic -c alembic.ini upgrade head      # cần MIGRATION_DATABASE_URL
alembic -c alembic.ini revision --autogenerate -m "..."   # sau khi sửa model
uvicorn app.main:app --reload
python -m app.worker --once              # xử lý 1 lượt job rồi thoát
```

Xem `DATABASE_SCHEMA.md`, `API_SPECIFICATION.md`, `SECURITY_PLAN.md`.
