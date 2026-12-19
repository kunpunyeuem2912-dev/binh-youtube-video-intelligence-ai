#!/usr/bin/env python3
"""Đồng bộ mật khẩu role DB và khoá ký RLS của môi trường dev theo `.env`.

Vì sao cần: role Postgres là cấp cluster, còn migration đặt mật khẩu role từ biến môi trường.
Chạy test (DB `byvia_test` trên cùng cluster) sẽ đặt lại mật khẩu role theo biến của test,
khiến API/worker dev đang chạy bằng `.env` không đăng nhập được. Script này đưa cluster về
đúng giá trị trong `.env` mà không cần xoá dữ liệu.

Chạy: python3 tools/repair_dev_credentials.py
Cần: docker compose stack đang chạy (service `db`).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROLES = {
    "app_rw": "APP_DB_PASSWORD",
    "app_auth": "APP_AUTH_DB_PASSWORD",
    "app_worker": "APP_WORKER_DB_PASSWORD",
    "app_migrator": "APP_MIGRATOR_DB_PASSWORD",
}


def load_env() -> dict[str, str]:
    path = ROOT / ".env"
    if not path.exists():
        sys.exit("Không tìm thấy .env ở thư mục gốc repository")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> int:
    env = load_env()
    missing = [key for key in (*ROLES.values(), "RLS_SIGNING_KEY") if not env.get(key)]
    if missing:
        sys.exit(f".env thiếu biến: {', '.join(missing)}")

    statements = [f"ALTER ROLE {role} PASSWORD {quote(env[key])};" for role, key in ROLES.items()]
    statements.append(
        "INSERT INTO app_rls_secret (id, secret) "
        f"VALUES (1, convert_to({quote(env['RLS_SIGNING_KEY'])}, 'UTF8')) "
        "ON CONFLICT (id) DO UPDATE SET secret = EXCLUDED.secret, updated_at = now();"
    )
    sql = "\n".join(statements) + "\n"

    command = [
        "docker",
        "compose",
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "postgres",
        "-d",
        "byvia",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    try:
        result = subprocess.run(command, input=sql, text=True, capture_output=True, cwd=ROOT, check=False)
    except FileNotFoundError:
        sys.exit("Không tìm thấy docker trong PATH")
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        return result.returncode
    print("Đã đồng bộ mật khẩu role và khoá RLS theo .env.")
    print("Khởi động lại API/worker: docker compose restart api worker")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
