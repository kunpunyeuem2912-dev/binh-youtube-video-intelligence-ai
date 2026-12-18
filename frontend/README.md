# frontend/

SPA React 18 + TypeScript + Vite + Tailwind CSS. Giao diện tiếng Việt mặc định, responsive Android/iPhone/iPad/desktop.

## Trạng thái

**Phase 0: chưa có mã nguồn.** Khung dự án được tạo ở Phase 4 (`TASK_TRACKER.md` T4-01).

## Cấu trúc dự kiến

```
frontend/
├── src/
│   ├── app/            # router, providers, layout
│   ├── features/       # auth, dashboard, analysis, agents, reports
│   ├── components/     # UI dùng chung (Button, Card, Banner, DataTable)
│   ├── lib/            # api client, sse client, format, i18n
│   ├── i18n/vi.ts      # toàn bộ chuỗi tiếng Việt
│   └── styles/
├── index.html
├── vite.config.ts
└── tailwind.config.ts
```

## Ràng buộc bảo mật

- Chỉ biến `VITE_*` được nhúng vào bundle. **Không** đặt API key, client secret ở đây.
- Access token giữ trong memory; refresh token do backend đặt cookie `httpOnly`.
- Không `localStorage` cho token.

Xem `API_SPECIFICATION.md` §5 (hợp đồng với frontend).
