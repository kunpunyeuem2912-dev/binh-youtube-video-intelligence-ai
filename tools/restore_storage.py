#!/usr/bin/env python3
"""Phục hồi object storage từ thư mục backup (kiểm tra SHA-256 trước khi ghi).

Chạy: python3 tools/restore_storage.py --src /backup/byvia-2026-12-18 [--verify-only]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.services.storage import get_storage  # noqa: E402
from app.services.storage_backup import restore_storage  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description="Phục hồi object storage")
    parser.add_argument("--src", required=True, help="Thư mục backup có manifest.json")
    parser.add_argument("--verify-only", action="store_true", help="Chỉ kiểm tra, không ghi")
    args = parser.parse_args()

    backend = get_storage(get_settings())
    report = await restore_storage(backend, args.src, verify_only=args.verify_only)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
