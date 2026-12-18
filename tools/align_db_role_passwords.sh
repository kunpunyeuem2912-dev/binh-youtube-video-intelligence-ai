#!/usr/bin/env bash
# Căn lại mật khẩu role database theo .env sau khi chạy pytest.
#
# Vì sao cần: `app_rw`/`app_auth`/`app_worker`/`app_migrator` là role cấp cluster và migration
# 0004 đặt lại mật khẩu mỗi lần chạy. `pytest` chạy migration trên DB test với mật khẩu mặc định
# của conftest, nên role bị đổi mật khẩu và container api/worker đang chạy mất kết nối
# (SECURITY_PLAN.md §17 F-8). Script này đặt lại mật khẩu từ `.env` mà không in giá trị ra.
#
# Dùng: tools/align_db_role_passwords.sh [đường_dẫn_.env]
set -euo pipefail

ENV_FILE="${1:-.env}"
[[ -f "$ENV_FILE" ]] || { echo "Không thấy $ENV_FILE" >&2; exit 1; }

DB_USER="${POSTGRES_USER:-postgres}"
DB_NAME="${POSTGRES_DB:-byvia}"

for pair in \
  "app_rw:APP_DB_PASSWORD" \
  "app_auth:APP_AUTH_DB_PASSWORD" \
  "app_worker:APP_WORKER_DB_PASSWORD" \
  "app_migrator:APP_MIGRATOR_DB_PASSWORD"; do
  role="${pair%%:*}"
  var="${pair##*:}"
  value="$(grep -E "^${var}=" "$ENV_FILE" | head -1 | cut -d= -f2-)"
  if [[ -z "$value" ]]; then
    echo "Bỏ qua $role: thiếu $var trong $ENV_FILE" >&2
    continue
  fi
  docker compose exec -T -e PW="$value" -e ROLE="$role" db \
    psql -U "$DB_USER" -d "$DB_NAME" -q >/dev/null <<'SQL'
\getenv pw PW
\getenv role ROLE
SELECT format('ALTER ROLE %I PASSWORD %L', :'role', :'pw') \gexec
SQL
  echo "Đã căn mật khẩu cho $role"
done

echo "Khởi động lại api/worker để dùng mật khẩu mới."
docker compose restart api worker >/dev/null
