#!/usr/bin/env python3
"""Sao lưu object storage (báo cáo/transcript) ra thư mục local.

Chạy: python3 tools/backup_storage.py --dest /backup/byvia-$(date +%F)
Đọc cấu hình storage từ `.env` giống API/worker (STORAGE_BACKEND=local|s3).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.services.storage import StorageError, get_storage  # noqa: E402
from app.services.storage_backup import backup_storage, verify_backup  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description="Sao lưu object storage")
    parser.add_argument("--dest", required=True, help="Thư mục đích")
    parser.add_argument("--prefix", default="tenants/", help="Tiền tố object (mặc định tenants/)")
    parser.add_argument("--verify", action="store_true", help="Chỉ kiểm tra backup đã có")
    parser.add_argument("--allow-empty", action="store_true", help="Cho phép backup 0 object")
    args = parser.parse_args()

    backend = get_storage(get_settings())
    if args.verify:
        report = await verify_backup(args.dest)
    else:
        try:
            manifest = await backup_storage(
                backend, args.dest, prefix=args.prefix, allow_empty=args.allow_empty
            )
        except StorageError as exc:
            print(f"LỖI: {exc}", file=sys.stderr)
            return 2
        report = await verify_backup(args.dest)
        report["manifest_object_count"] = manifest["object_count"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
