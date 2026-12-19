"""Xoay `RLS_SIGNING_KEY` có cửa sổ bảo trì và rollback.

Khoá ký identity context nằm ở hai nơi: env của api/worker và bảng `app_rls_secret`. Từ migration
0011 bảng này giữ **hai** khoá (`secret`, `previous_secret`) nên quá trình xoay không làm policy
trả 0 dòng trong lúc deploy.

Quy trình (không downtime):

1. `window-open --minutes 30` — bật cờ bảo trì (API trả 503, LB rút instance dần).
2. `plan` — so khoá env với khoá trong DB (in fingerprint, không in khoá).
3. `prepare` — dồn khoá hiện tại sang `previous_secret`, ghi khoá mới từ `RLS_SIGNING_KEY`.
   Cả hai khoá đều được chấp nhận → deploy env mới cho api/worker an toàn.
4. `verify` — kiểm tra chữ ký hợp lệ với cả hai khoá (gọi chính hàm xác minh trong DB).
5. Deploy env mới + rolling restart api/worker.
6. `finalize --yes` — xoá `previous_secret` khi mọi instance đã dùng khoá mới.
7. `window-close` — tắt cờ bảo trì.

Rollback: nếu bước 5 lỗi, chạy `rollback --yes` để đưa `previous_secret` về `secret` rồi trả env
cũ; trong lúc chưa rollback, chữ ký bằng khoá cũ vẫn hợp lệ nên không có downtime.

`prepare`/`rollback` từ chối chạy ngoài cửa sổ bảo trì nếu `RLS_MAINTENANCE_WINDOW` được đặt
(vd `daily 02:00-04:00` hoặc `Sun 02:00-04:00`, giờ UTC) trừ khi thêm `--force`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta

import asyncpg

MIN_KEY_LENGTH = 32
WINDOW_RE = re.compile(
    r"^(?:(?P<day>mon|tue|wed|thu|fri|sat|sun|daily)\s+)?(?P<start>\d{2}:\d{2})-(?P<end>\d{2}:\d{2})$",
    re.IGNORECASE,
)
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FLAG_NAME = "maintenance_mode"


def _dsn() -> str:
    dsn = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("Thiếu MIGRATION_DATABASE_URL (credential của service migrate)")
    return dsn.replace("postgresql+asyncpg://", "postgresql://")


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def window_open(spec: str, now: datetime | None = None) -> tuple[bool, str]:
    """Trả (đang mở?, mô tả). Spec rỗng = luôn cho phép."""
    if not spec.strip():
        return True, "không đặt RLS_MAINTENANCE_WINDOW"
    match = WINDOW_RE.match(spec.strip())
    if match is None:
        raise SystemExit(f"RLS_MAINTENANCE_WINDOW không hợp lệ: {spec} (vd 'daily 02:00-04:00')")
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    day = (match.group("day") or "daily").lower()
    if day != "daily" and DAYS[moment.weekday()] != day:
        return False, f"hôm nay là {DAYS[moment.weekday()]}, cửa sổ chỉ {day}"
    start_h, start_m = (int(part) for part in match.group("start").split(":"))
    end_h, end_m = (int(part) for part in match.group("end").split(":"))
    start = moment.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    end = moment.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    if end <= start:  # cửa sổ qua nửa đêm: thuộc buổi tối hôm nay hay sáng sớm hôm nay?
        if moment.time() >= start.time():
            end += timedelta(days=1)
        else:
            start -= timedelta(days=1)
    inside = start <= moment <= end
    return inside, f"cửa sổ {spec} (UTC), hiện tại {moment:%H:%M} → {'trong' if inside else 'ngoài'}"


async def _connect() -> asyncpg.Connection:
    return await asyncpg.connect(_dsn())


async def _key_row(conn: asyncpg.Connection) -> dict[str, object]:
    row = await conn.fetchrow("SELECT secret, previous_secret, rotated_at FROM app_rls_secret WHERE id = 1")
    if row is None:
        raise SystemExit("Không tìm thấy hàng app_rls_secret id = 1 (đã chạy migration 0006?)")
    return dict(row)


async def _require_privilege(conn: asyncpg.Connection) -> None:
    role, is_super, can_definer = await conn.fetchrow(
        "SELECT current_user, "
        "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
        "pg_has_role(current_user, 'app_definer', 'USAGE')"
    )
    if not (is_super or can_definer):
        raise SystemExit(
            f"Role '{role}' không được ghi app_rls_secret: cần superuser hoặc thành viên app_definer"
        )


async def _set_maintenance(conn: asyncpg.Connection, enabled: bool, minutes: int, reason: str) -> None:
    expires = datetime.now(UTC) + timedelta(minutes=max(1, minutes)) if enabled else None
    await conn.execute(
        """
        INSERT INTO ops_flags (name, value, expires_at)
        VALUES ($1, $2::jsonb, $3)
        ON CONFLICT (name) DO UPDATE
        SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at, updated_at = now()
        """,
        FLAG_NAME,
        json.dumps({"enabled": enabled, "reason": reason[:300]}),
        expires,
    )


async def _cmd_plan(conn: asyncpg.Connection) -> int:
    row = await _key_row(conn)
    env_key = os.environ.get("RLS_SIGNING_KEY", "")
    print(f"DB secret fingerprint      : {fingerprint(row['secret'].decode())}")
    previous = row["previous_secret"]
    print(f"DB previous fingerprint    : {fingerprint(previous.decode()) if previous else '—'}")
    print(f"ENV RLS_SIGNING_KEY        : {fingerprint(env_key) if env_key else '— (rỗng)'}")
    print(f"rotated_at                 : {row['rotated_at'] or '—'}")
    env_matches = bool(env_key) and fingerprint(env_key) == fingerprint(row["secret"].decode())
    print(f"khoá env khớp DB secret    : {'có' if env_matches else 'KHÔNG'}")
    print(f"đang trong giai đoạn 2 khoá: {'có' if previous else 'không'}")
    return 0


async def _cmd_prepare(conn: asyncpg.Connection, force: bool) -> int:
    await _require_privilege(conn)
    new_key = os.environ.get("RLS_SIGNING_KEY", "")
    if len(new_key) < MIN_KEY_LENGTH:
        print(f"FAIL RLS_SIGNING_KEY phải >= {MIN_KEY_LENGTH} ký tự (đang {len(new_key)})")
        return 2
    spec = os.environ.get("RLS_MAINTENANCE_WINDOW", "")
    inside, description = window_open(spec)
    if not inside and not force:
        print(f"FAIL ngoài cửa sổ bảo trì: {description}. Mở cửa sổ hoặc thêm --force")
        return 2

    row = await _key_row(conn)
    current = row["secret"].decode()
    if fingerprint(current) == fingerprint(new_key):
        print("PASS khoá env đã trùng khoá DB — không cần prepare")
        return 0
    async with conn.transaction():
        await conn.execute(
            "UPDATE app_rls_secret SET previous_secret = secret, secret = convert_to($1, 'UTF8'), "
            "rotated_at = now() WHERE id = 1",
            new_key,
        )
    print(f"PASS prepare: secret={fingerprint(new_key)} previous={fingerprint(current)}")
    print("Bước tiếp theo: deploy RLS_SIGNING_KEY mới cho api/worker + rolling restart,")
    print("sau đó `python tools/rls_rotate.py verify` rồi `finalize --yes`.")
    return 0


async def _signature_accepted(conn: asyncpg.Connection, key: str, message: str) -> bool:
    signature = hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()
    return bool(await conn.fetchval("SELECT app_identity_signature_matches($1, $2)", message, signature))


async def _cmd_verify(conn: asyncpg.Connection) -> int:
    row = await _key_row(conn)
    current = row["secret"].decode()
    previous = row["previous_secret"].decode() if row["previous_secret"] else None
    env_key = os.environ.get("RLS_SIGNING_KEY", "")
    if not env_key:
        print("FAIL thiếu RLS_SIGNING_KEY trong env để kiểm tra")
        return 2

    message = "user:00000000-0000-0000-0000-000000000001:00000000-0000-0000-0000-000000000002:9999999999"
    failures = 0
    checks: list[tuple[str, bool, str]] = []

    checks.append(
        (
            "khoá hiện tại được chấp nhận",
            await _signature_accepted(conn, current, message),
            f"secret {fingerprint(current)}",
        )
    )
    if previous is not None:
        checks.append(
            (
                "khoá trước được chấp nhận",
                await _signature_accepted(conn, previous, message),
                f"previous {fingerprint(previous)}",
            )
        )

    env_in_db = fingerprint(env_key) in {fingerprint(current)} | (
        {fingerprint(previous)} if previous else set()
    )
    env_accepted = await _signature_accepted(conn, env_key, message)
    if env_in_db:
        checks.append(("khoá env được chấp nhận", env_accepted, f"env {fingerprint(env_key)} nằm trong DB"))
    else:
        checks.append(
            (
                "khoá env lạ bị từ chối (fail-closed)",
                not env_accepted,
                f"env {fingerprint(env_key)} không có trong DB",
            )
        )

    for name, ok, detail in checks:
        failures += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")

    if previous is not None:
        print("INFO đang ở giai đoạn 2 khoá: deploy env mới xong thì chạy `finalize --yes`")
    return 0 if failures == 0 else 1


async def _cmd_finalize(conn: asyncpg.Connection, yes: bool) -> int:
    await _require_privilege(conn)
    row = await _key_row(conn)
    if not row["previous_secret"]:
        print("PASS không có previous_secret — đã finalize trước đó")
        return 0
    if not yes:
        print("FAIL cần --yes để xoá previous_secret (thao tác không thể hoàn tác)")
        return 2
    await conn.execute("UPDATE app_rls_secret SET previous_secret = NULL, rotated_at = now() WHERE id = 1")
    print("PASS finalize: chỉ còn khoá hiện tại được chấp nhận")
    return 0


async def _cmd_rollback(conn: asyncpg.Connection, yes: bool) -> int:
    await _require_privilege(conn)
    row = await _key_row(conn)
    if not row["previous_secret"]:
        print("FAIL không có previous_secret để rollback")
        return 2
    if not yes:
        print("FAIL cần --yes để rollback khoá")
        return 2
    async with conn.transaction():
        await conn.execute(
            "UPDATE app_rls_secret SET secret = previous_secret, previous_secret = NULL, "
            "rotated_at = now() WHERE id = 1"
        )
    print("PASS rollback: khoá cũ đã về secret; trả RLS_SIGNING_KEY cũ cho api/worker")
    return 0


async def _cmd_window(conn: asyncpg.Connection, enabled: bool, minutes: int, reason: str) -> int:
    await _set_maintenance(conn, enabled, minutes, reason)
    print(f"PASS maintenance={'on' if enabled else 'off'} ({minutes} phút, lý do: {reason})")
    return 0


async def run(args: argparse.Namespace) -> int:
    conn = await _connect()
    try:
        if args.command == "plan":
            return await _cmd_plan(conn)
        if args.command == "prepare":
            return await _cmd_prepare(conn, args.force)
        if args.command == "verify":
            return await _cmd_verify(conn)
        if args.command == "finalize":
            return await _cmd_finalize(conn, args.yes)
        if args.command == "rollback":
            return await _cmd_rollback(conn, args.yes)
        if args.command == "window-open":
            return await _cmd_window(conn, True, args.minutes, args.reason)
        if args.command == "window-close":
            return await _cmd_window(conn, False, args.minutes, args.reason)
        raise SystemExit(f"lệnh không hỗ trợ: {args.command}")
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=["plan", "prepare", "verify", "finalize", "rollback", "window-open", "window-close"],
    )
    parser.add_argument("--force", action="store_true", help="bỏ qua kiểm tra cửa sổ bảo trì")
    parser.add_argument("--yes", action="store_true", help="xác nhận thao tác không hoàn tác")
    parser.add_argument("--minutes", type=int, default=60, help="độ dài cửa sổ bảo trì")
    parser.add_argument("--reason", default="xoay RLS_SIGNING_KEY")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except asyncpg.PostgresError as exc:  # pragma: no cover - lỗi vận hành
        print(f"FAIL lỗi database: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
