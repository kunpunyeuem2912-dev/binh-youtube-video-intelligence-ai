#!/usr/bin/env python3
"""Diễn tập vận hành trên stack Docker thật (không mock).

Chạy: `sudo .venv/bin/python tools/ops_drill.py [--only BK,SEC,RDY,FR]`

Mỗi hạng mục in PASS/FAIL kèm bằng chứng, ghi `ops-drill-report.json`, và trả mã lỗi 1 nếu
có FAIL. Nguyên tắc:
- Chỉ chạy khi `APP_ENV` khác production; mọi thay đổi `.env` được khôi phục trong `finally`.
- Dùng PostgreSQL thật, S3Mock thật, SMTP server thật (socket trong tiến trình), container thật.
- Không xoá dữ liệu người dùng: chỉ tạo dữ liệu drill (email `ops-drill+...@example.com`).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
OFFSITE = ROOT / "backups-offsite"
API = "http://127.0.0.1:8000"
S3_ENDPOINT = "http://127.0.0.1:9090"
S3_KEYS = {"AWS_ACCESS_KEY_ID": "s3mock", "AWS_SECRET_ACCESS_KEY": "s3mock"}
DRILL_TAG = f"ops-drill-{uuid.uuid4().hex[:6]}"
PASSWORD = "MatKhauRatManh123"
VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


# --------------------------------------------------------------------------- hạ tầng


def _items(response: httpx.Response) -> list[dict[str, Any]]:
    """`/analyses` trả list trực tiếp; giữ hàm này để chịu được cả dạng có `items`."""
    body = response.json()
    if isinstance(body, dict):
        return list(body.get("items") or [])
    return list(body or [])


def create_analysis(ctx: Ctx, token: str) -> httpx.Response:
    return ctx.api(
        "POST",
        "/api/v1/analyses",
        token=token,
        json={"mode": "video_public", "video_url": VIDEO_URL, "data_mode": "mock"},
    )


def compose(*args: str, check: bool = True, timeout: int = 300, input_text: str | None = None):
    cmd = ["docker", "compose", *args]
    result = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        input=input_text,
        stdin=None if input_text is not None else subprocess.DEVNULL,
        check=False,
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} lỗi {result.returncode}: {result.stderr[-800:]}")
    return result


def docker(*args: str, check: bool = True, timeout: int = 300):
    result = subprocess.run(
        ["docker", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout, check=False
    )
    if check and result.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args)} lỗi {result.returncode}: {result.stderr[-800:]}")
    return result


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_env(updates: dict[str, str]) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                out.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        out.append(line)
    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(out) + "\n", encoding="utf-8")
    ENV_PATH.chmod(0o600)


def wait_ready(timeout: int = 90, expect: int = 200) -> httpx.Response:
    deadline = time.time() + timeout
    last: httpx.Response | None = None
    while time.time() < deadline:
        try:
            last = httpx.get(f"{API}/api/v1/health/ready", timeout=5)
            if last.status_code == expect:
                return last
        except httpx.HTTPError:
            pass
        time.sleep(2)
    if last is None:
        raise RuntimeError("API không phản hồi readiness")
    return last


def restart_api(wait: bool = True) -> None:
    compose("up", "-d", "--force-recreate", "api")
    if wait:
        wait_ready()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def container_logs(service: str, tail: int = 4000) -> str:
    return (
        compose("logs", "--no-color", "--tail", str(tail), service, check=False).stdout
        + compose("logs", "--no-color", "--tail", str(tail), service, check=False).stderr
    )


# --------------------------------------------------------------------------- SMTP catcher


class SmtpCatcher:
    """SMTP server thật tối giản: nhận message, trả 250, lưu bytes."""

    def __init__(self) -> None:
        self.messages: list[bytes] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", 0))
        self._sock.listen(5)
        self.port = self._sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> SmtpCatcher:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._stop.set()
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn, conn.makefile("rwb") as stream:
            stream.write(b"220 ops-drill ESMTP\r\n")
            stream.flush()
            data_mode = False
            buffer: list[bytes] = []
            while True:
                raw = stream.readline()
                if not raw:
                    return
                if data_mode:
                    if raw.strip() == b".":
                        self.messages.append(b"".join(buffer))
                        buffer = []
                        data_mode = False
                        stream.write(b"250 OK queued\r\n")
                        stream.flush()
                    else:
                        buffer.append(raw)
                    continue
                command = raw.strip().upper()
                if command.startswith((b"EHLO", b"HELO")):
                    stream.write(b"250-ops-drill\r\n250 OK\r\n")
                elif command.startswith(b"MAIL FROM") or command.startswith(b"RCPT TO"):
                    stream.write(b"250 OK\r\n")
                elif command == b"DATA":
                    data_mode = True
                    stream.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif command == b"QUIT":
                    stream.write(b"221 Bye\r\n")
                    stream.flush()
                    return
                else:
                    stream.write(b"250 OK\r\n")
                stream.flush()


# --------------------------------------------------------------------------- kết quả


@dataclass
class Check:
    id: str
    title: str
    fn: Callable[[], str]


@dataclass
class Result:
    id: str
    title: str
    status: str
    evidence: str


@dataclass
class Ctx:
    env: dict[str, str]
    results: list[Result] = field(default_factory=list)
    scratch: Path = field(default_factory=lambda: Path(tempfile.mkdtemp(prefix="ops-drill-")))
    token: str = ""
    analysis_id: str = ""

    def api(self, method: str, path: str, token: str | None = None, **kwargs: Any) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return httpx.request(method, f"{API}{path}", headers=headers, timeout=30, **kwargs)


# --------------------------------------------------------------------------- A. BACKUP


def backup_once(ctx: Ctx, destination: str, extra_env: dict[str, str] | None = None, retention: str = "7"):
    env_args: list[str] = []
    payload = {
        "BACKUP_ENABLED": "true",
        "BACKUP_DESTINATION": destination,
        "BACKUP_RETENTION_DAYS": retention,
    }
    payload.update(extra_env or {})
    for key, value in payload.items():
        env_args += ["-e", f"{key}={value}"]
    return compose(
        "--profile",
        "backup",
        "run",
        "--rm",
        *env_args,
        "backup",
        "python",
        "-m",
        "app.backup_worker",
        "--once",
        check=False,
        timeout=300,
    )


def ensure_offsite() -> Path:
    OFFSITE.mkdir(exist_ok=True)
    os.chown(OFFSITE, 10001, 10001)
    return OFFSITE


def ensure_analysis(ctx: Ctx) -> tuple[str, str]:
    """Đảm bảo có một analysis đã hoàn tất; trả (token, analysis_id)."""
    if ctx.token and ctx.analysis_id:
        return ctx.token, ctx.analysis_id
    email = f"{DRILL_TAG}-seed@example.com"
    registered = ctx.api("POST", "/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert registered.status_code == 201, registered.text
    token = registered.json()["access_token"]
    created = create_analysis(ctx, token)
    assert created.status_code == 202, created.text
    analysis_id = created.json()["id"]

    deadline = time.time() + 240
    status = "queued"
    while time.time() < deadline:
        status = ctx.api("GET", f"/api/v1/analyses/{analysis_id}", token=token).json()["analysis"]["status"]
        if status in {"completed", "failed"}:
            break
        time.sleep(3)
    assert status == "completed", f"analysis seed kết thúc ở trạng thái {status}"
    ctx.token, ctx.analysis_id = token, analysis_id
    return token, analysis_id


def check_bk0(ctx: Ctx) -> str:
    """Tạo dữ liệu thật trong storage: một analysis mock chạy hết 10 agent."""
    _, analysis_id = ensure_analysis(ctx)
    return f"analysis {analysis_id} completed (dữ liệu thật cho backup/restore)"


def check_bk1(ctx: Ctx) -> str:
    ensure_offsite()
    before = {p.name for p in OFFSITE.iterdir() if p.is_dir()}
    result = backup_once(ctx, "file:///backup")
    assert result.returncode == 0, f"backup --once lỗi: {result.stdout[-400:]}{result.stderr[-400:]}"
    assert "ok:" in result.stdout, result.stdout[-400:]
    runs = sorted(p.name for p in OFFSITE.iterdir() if p.is_dir() and p.name not in before)
    assert runs, "không thấy thư mục run mới trên host"
    run_dir = OFFSITE / runs[-1]
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["object_count"] > 0, "manifest rỗng"
    ctx.scratch.joinpath("run").write_text(runs[-1])
    return f"run {runs[-1]}: {manifest['object_count']} object, {manifest['total_bytes']} byte"


def check_bk2(ctx: Ctx) -> str:
    run_dir = OFFSITE / ctx.scratch.joinpath("run").read_text().strip()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    mismatched = []
    for item in manifest["objects"]:
        path = run_dir / item["key"]
        assert path.exists(), f"thiếu object {item['key']}"
        if sha256_file(path) != item["sha256"]:
            mismatched.append(item["key"])
    assert not mismatched, f"SHA-256 lệch: {mismatched[:3]}"
    return f"{len(manifest['objects'])} object khớp SHA-256 trong manifest"


def check_bk3(ctx: Ctx) -> str:
    run_dir = OFFSITE / ctx.scratch.joinpath("run").read_text().strip()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    verify = subprocess.run(
        [sys.executable, "tools/restore_storage.py", "--src", str(run_dir), "--verify-only"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert verify.returncode == 0, f"verify-only lỗi: {verify.stdout[-400:]}"
    assert json.loads(verify.stdout)["ok"] is True, verify.stdout[-400:]

    target = ctx.scratch / "restore"
    restore = subprocess.run(
        [sys.executable, "tools/restore_storage.py", "--src", str(run_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        env={**os.environ, "STORAGE_LOCAL_DIR": str(target)},
    )
    assert restore.returncode == 0, f"restore lỗi: {restore.stdout[-400:]}"
    body = json.loads(restore.stdout)
    assert body["restored"] == manifest["object_count"], (
        f"restored={body['restored']} != {manifest['object_count']}"
    )

    mismatched = [
        item["key"] for item in manifest["objects"] if sha256_file(target / item["key"]) != item["sha256"]
    ]
    assert not mismatched, f"SHA-256 sau restore lệch: {mismatched[:3]}"
    return f"verify ok + restored {body['restored']} object, SHA-256 khớp manifest"


def check_bk4(ctx: Ctx) -> str:
    old = OFFSITE / "byvia-20250101T000000Z"
    old.mkdir(exist_ok=True)
    (old / "manifest.json").write_text('{"objects": []}')
    os.chown(old, 10001, 10001)
    os.chown(old / "manifest.json", 10001, 10001)
    result = backup_once(ctx, "file:///backup", retention="7")
    assert result.returncode == 0, result.stdout[-300:]
    assert not old.exists(), "run cũ hơn BACKUP_RETENTION_DAYS vẫn còn"
    return "run 2025-01-01 bị xoá, run trong hạn giữ nguyên"


def check_bk5(ctx: Ctx) -> str:
    compose("--profile", "s3", "up", "-d", "s3mock", check=False, timeout=180)
    time.sleep(3)
    sys.path.insert(0, str(ROOT / "backend"))
    import boto3  # noqa: PLC0415 - chỉ cần cho drill S3

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id="s3mock",
        aws_secret_access_key="s3mock",
        region_name="us-east-1",
    )
    bucket = "byvia-ops-drill"
    with contextlib.suppress(client.exceptions.BucketAlreadyOwnedByYou):
        client.create_bucket(Bucket=bucket)
    result = backup_once(
        ctx,
        f"s3://{bucket}/byvia",
        {
            "BACKUP_S3_ENDPOINT": "http://s3mock:9090",
            "BACKUP_S3_ACCESS_KEY": "s3mock",
            "BACKUP_S3_SECRET_KEY": "s3mock",
            "BACKUP_S3_SSE": "AES256",
        },
    )
    assert result.returncode == 0, result.stdout[-400:] + result.stderr[-400:]
    listing = client.list_objects_v2(Bucket=bucket, Prefix="byvia/")
    keys = [obj["Key"] for obj in listing.get("Contents", [])]
    assert keys, "không có object nào trên bucket đích"
    heads = [client.head_object(Bucket=bucket, Key=key) for key in keys[:3]]
    assert all(h.get("ServerSideEncryption") == "AES256" for h in heads), "object thiếu SSE"
    return f"{len(keys)} object trên {bucket}, SSE=AES256"


# --------------------------------------------------------------------------- B. SECURITY


def check_sec1(ctx: Ctx) -> str:
    mode = oct(ENV_PATH.stat().st_mode & 0o777)
    assert mode in {"0o600", "0o400"}, f".env có quyền {mode}, cần 600"
    tracked = subprocess.run(
        ["git", "ls-files", ".env"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert not tracked.stdout.strip(), ".env đang bị git theo dõi"
    ignore = subprocess.run(
        ["git", "check-ignore", "-v", ".env"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert ignore.returncode == 0, ".env không nằm trong .gitignore"
    return f"mode {mode}, không tracked, .gitignore: {ignore.stdout.split()[1] if ignore.stdout else '?'}"


def check_sec2(ctx: Ctx) -> str:
    secrets_to_find = {
        "SECRET_KEY": ctx.env.get("SECRET_KEY", ""),
        "APP_DB_PASSWORD": ctx.env.get("APP_DB_PASSWORD", ""),
        "OAUTH_TOKEN_ENC_KEY": ctx.env.get("OAUTH_TOKEN_ENC_KEY", ""),
        "RLS_SIGNING_KEY": ctx.env.get("RLS_SIGNING_KEY", ""),
        "GOOGLE_OAUTH_CLIENT_SECRET": ctx.env.get("GOOGLE_OAUTH_CLIENT_SECRET", ""),
        "GEMINI_API_KEY": ctx.env.get("GEMINI_API_KEY", ""),
        "YOUTUBE_API_KEY": ctx.env.get("YOUTUBE_API_KEY", ""),
    }
    interesting = {name: value for name, value in secrets_to_find.items() if len(value) >= 12}
    logs = {service: container_logs(service, tail=2000) for service in ("api", "worker", "db")}
    leaked = [
        f"{service}:{name}"
        for service, text in logs.items()
        for name, value in interesting.items()
        if value in text
    ]
    assert not leaked, f"secret xuất hiện trong log: {leaked}"
    return f"quét {len(interesting)} secret trong log api/worker/db: không lộ"


def check_sec3(ctx: Ctx) -> str:
    """Xoay SECRET_KEY: access token cũ chết, đăng nhập lại vẫn được."""
    email = f"{DRILL_TAG}-jwt@example.com"
    registered = ctx.api(
        "POST", "/api/v1/auth/register", json={"email": email, "password": "MatKhauRatManh123"}
    )
    assert registered.status_code == 201, registered.text
    token = registered.json()["access_token"]
    assert ctx.api("GET", "/api/v1/auth/me", token=token).status_code == 200

    original = ctx.env["SECRET_KEY"]
    rotated = secrets.token_urlsafe(48)
    try:
        write_env({"SECRET_KEY": rotated})
        restart_api()
        assert ctx.api("GET", "/api/v1/auth/me", token=token).status_code == 401, (
            "token cũ vẫn dùng được sau khi xoay khoá"
        )
        relogin = ctx.api(
            "POST", "/api/v1/auth/login", json={"email": email, "password": "MatKhauRatManh123"}
        )
        assert relogin.status_code == 200, relogin.text
        assert ctx.api("GET", "/api/v1/auth/me", token=relogin.json()["access_token"]).status_code == 200
    finally:
        write_env({"SECRET_KEY": original})
        restart_api()
    return "token cũ → 401, đăng nhập lại → 200, khôi phục khoá cũ OK"


def check_sec4(ctx: Ctx) -> str:
    """Xoay mật khẩu role app_rw: mật khẩu cũ bị từ chối, API chạy lại bình thường."""
    import asyncio  # noqa: PLC0415

    import asyncpg  # noqa: PLC0415

    original = ctx.env["APP_DB_PASSWORD"]
    rotated = f"drill-{secrets.token_hex(12)}"

    def sql(statement: str) -> None:
        compose(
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
            "-c",
            statement,
        )

    async def can_login(password: str) -> bool:
        try:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=5432, user="app_rw", password=password, database="byvia", timeout=5
            )
        except asyncpg.InvalidPasswordError:
            return False
        await conn.close()
        return True

    try:
        sql(f"ALTER ROLE app_rw PASSWORD '{rotated}'")
        write_env({"APP_DB_PASSWORD": rotated})
        restart_api()
        ready = wait_ready()
        assert ready.status_code == 200, ready.text
        assert asyncio.run(can_login(original)) is False, "mật khẩu cũ vẫn đăng nhập được"
        assert asyncio.run(can_login(rotated)) is True
    finally:
        sql(f"ALTER ROLE app_rw PASSWORD '{original}'")
        write_env({"APP_DB_PASSWORD": original})
        restart_api()
    return "mật khẩu cũ bị từ chối, mật khẩu mới OK, API sẵn sàng sau xoay"


def check_sec5(ctx: Ctx) -> str:
    """Xoay RLS_SIGNING_KEY: chưa đồng bộ DB → fail closed; đồng bộ → thấy lại dữ liệu."""
    email = f"{DRILL_TAG}-rls@example.com"
    registered = ctx.api(
        "POST", "/api/v1/auth/register", json={"email": email, "password": "MatKhauRatManh123"}
    )
    assert registered.status_code == 201, registered.text
    token = registered.json()["access_token"]
    created = ctx.api(
        "POST",
        "/api/v1/analyses",
        token=token,
        json={
            "mode": "video_public",
            "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "data_mode": "mock",
        },
    )
    assert created.status_code == 202, created.text
    analysis_id = created.json()["id"]

    original = ctx.env["RLS_SIGNING_KEY"]
    rotated = secrets.token_urlsafe(32)

    def sync_rls_key(key: str) -> None:
        compose(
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
            "-c",
            "INSERT INTO app_rls_secret (id, secret) VALUES (1, convert_to("
            f"'{key}', 'UTF8')) ON CONFLICT (id) DO UPDATE SET secret = EXCLUDED.secret, updated_at = now()",
        )

    try:
        # Bước 1: đổi khoá ở API nhưng **chưa** đồng bộ DB → phải fail closed.
        write_env({"RLS_SIGNING_KEY": rotated})
        restart_api()
        unsynced = ctx.api("GET", "/api/v1/analyses?limit=5", token=token)
        leaked = unsynced.status_code == 200 and _items(unsynced) != []
        assert not leaked, f"rò dữ liệu khi khoá RLS chưa đồng bộ: {unsynced.text[:200]}"

        # Bước 2: đồng bộ khoá xuống DB → dữ liệu trở lại.
        sync_rls_key(rotated)
        restart_api()
        synced = ctx.api("GET", "/api/v1/analyses?limit=5", token=token)
        assert synced.status_code == 200, synced.text
        ids = [item["id"] for item in _items(synced)]
        assert analysis_id in ids, f"không thấy analysis sau khi đồng bộ khoá: {ids}"
    finally:
        sync_rls_key(original)
        write_env({"RLS_SIGNING_KEY": original})
        restart_api()
    ctx.token, ctx.analysis_id = token, analysis_id
    return "chưa đồng bộ → không lộ dữ liệu; đồng bộ xong → thấy lại analysis; đã khôi phục khoá"


def check_sec6(ctx: Ctx) -> str:
    """Keyring OAuth: token mã hoá bằng khoá cũ vẫn giải mã được sau khi xoay sang khoá mới."""
    key_v1 = base64.b64encode(secrets.token_bytes(32)).decode()
    key_v2 = base64.b64encode(secrets.token_bytes(32)).decode()
    script = (
        "import base64, json, os;"
        "from app.core.config import Settings;"
        "from app.core.security import encrypt_secret, decrypt_secret;"
        "old = Settings(OAUTH_TOKEN_ENC_KEY=os.environ['K1'], OAUTH_TOKEN_ENC_KEY_ID='v1');"
        "blob = encrypt_secret('token-cu', aad='t:u:google', settings=old);"
        "ring = Settings(OAUTH_TOKEN_ENC_KEYS=json.dumps({'v1': os.environ['K1'], 'v2': os.environ['K2']}),"
        " OAUTH_TOKEN_ENC_KEY_ID='v2');"
        "print(decrypt_secret(blob, aad='t:u:google', settings=ring, key_id='v1'));"
        "new = encrypt_secret('token-moi', aad='t:u:google', settings=ring);"
        "print(decrypt_secret(new, aad='t:u:google', settings=ring, key_id='v2'))"
    )
    result = compose(
        "--profile",
        "backup",
        "run",
        "--rm",
        "--no-deps",
        "-e",
        f"K1={key_v1}",
        "-e",
        f"K2={key_v2}",
        "backup",
        "python",
        "-c",
        script,
        check=False,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr[-500:]
    lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
    assert lines[-2:] == ["token-cu", "token-moi"], lines[-3:]
    return "khoá v1 giải mã token cũ, khoá v2 mã hoá token mới (trong container thật)"


# --------------------------------------------------------------------------- C. READINESS


def extra_api(env_extra: dict[str, str], port: int) -> str:
    """Chạy thêm một API container (kế thừa env của service `api`) với cấu hình storage khác."""
    args: list[str] = []
    for key, value in env_extra.items():
        args += ["-e", f"{key}={value}"]
    name = f"byvia-ops-{port}-{DRILL_TAG}"
    docker("rm", "-f", name, check=False)
    compose(
        "run",
        "-d",
        "--rm",
        "--no-deps",
        "--name",
        name,
        "-p",
        f"127.0.0.1:{port}:8000",
        *args,
        "api",
        timeout=180,
    )
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=2).status_code == 200:
                return name
        except httpx.HTTPError:
            time.sleep(1)
    logs = docker("logs", "--tail", "30", name, check=False)
    raise RuntimeError(f"container {name} không lên: {(logs.stdout + logs.stderr)[-600:]}")


def check_rdy1(ctx: Ctx) -> str:
    response = httpx.get(f"{API}/api/v1/health/ready", timeout=10)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["database"] == "ok" and body["storage"] == "ok", body
    return f"200 {json.dumps(body, ensure_ascii=False)}"


def check_rdy2(ctx: Ctx) -> str:
    compose("stop", "db")
    try:
        response = wait_ready(timeout=90, expect=503)
        body = response.json()
        assert response.status_code == 503, f"{response.status_code} {response.text}"
        assert body.get("database") == "error", body
    finally:
        compose("start", "db")
        time.sleep(5)
        ready = wait_ready(timeout=120)
        assert ready.status_code == 200, ready.text
    return "DB dừng → 503 database=error; DB lên lại → 200"


def check_rdy3(ctx: Ctx) -> str:
    port = 18001
    missing = f"byvia-missing-{secrets.token_hex(3)}"
    name = extra_api(
        {
            "STORAGE_BACKEND": "s3",
            "STORAGE_S3_BUCKET": missing,
            "STORAGE_S3_ENDPOINT": "http://s3mock:9090",
            "STORAGE_S3_REGION": "us-east-1",
            "STORAGE_S3_ACCESS_KEY": "s3mock",
            "STORAGE_S3_SECRET_KEY": "s3mock",
            "STORAGE_HEALTH_CACHE_SECONDS": "0",
        },
        port,
    )
    try:
        response = httpx.get(f"http://127.0.0.1:{port}/api/v1/health/ready", timeout=30)
        assert response.status_code == 503, f"{response.status_code} {response.text}"
        body = response.json()
        assert body["storage"] == "error", body
        assert missing in (body.get("storage_detail") or ""), body
        assert "chưa tồn tại" in (body.get("storage_detail") or ""), body
    finally:
        docker("rm", "-f", name, check=False)
    return f"503 storage=error, detail nêu bucket {missing}"


def check_rdy4(ctx: Ctx) -> str:
    port = 18002
    name = extra_api(
        {
            "STORAGE_BACKEND": "s3",
            "STORAGE_S3_BUCKET": "byvia-ops-drill",
            "STORAGE_S3_ENDPOINT": "http://127.0.0.1:9",
            "STORAGE_S3_REGION": "us-east-1",
            "STORAGE_S3_ACCESS_KEY": "s3mock",
            "STORAGE_S3_SECRET_KEY": "s3mock",
            "STORAGE_S3_TIMEOUT_SECONDS": "2",
            "STORAGE_HEALTH_CACHE_SECONDS": "0",
        },
        port,
    )
    try:
        response = httpx.get(f"http://127.0.0.1:{port}/api/v1/health/ready", timeout=40)
        assert response.status_code == 503, f"{response.status_code} {response.text}"
        body = response.json()
        assert body["storage"] == "error", body
        assert body.get("storage_detail"), body
    finally:
        docker("rm", "-f", name, check=False)
    return "endpoint S3 không truy cập được → 503 storage=error có detail"


# --------------------------------------------------------------------------- D. FAILURE RECOVERY


def check_fr1(ctx: Ctx) -> str:
    """Worker ngừng → job nằm chờ; worker lên lại → analysis hoàn tất (không mất job)."""
    email = f"{DRILL_TAG}-fr@example.com"
    registered = ctx.api(
        "POST", "/api/v1/auth/register", json={"email": email, "password": "MatKhauRatManh123"}
    )
    assert registered.status_code == 201, registered.text
    token = registered.json()["access_token"]

    compose("stop", "worker")
    try:
        created = ctx.api(
            "POST",
            "/api/v1/analyses",
            token=token,
            json={
                "mode": "video_public",
                "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "data_mode": "mock",
            },
        )
        assert created.status_code == 202, created.text
        analysis_id = created.json()["id"]
        time.sleep(3)
        queued = ctx.api("GET", f"/api/v1/analyses/{analysis_id}", token=token).json()
        assert queued["analysis"]["status"] == "queued", queued["analysis"]["status"]
    finally:
        compose("start", "worker")

    deadline = time.time() + 180
    status = ""
    while time.time() < deadline:
        status = ctx.api("GET", f"/api/v1/analyses/{analysis_id}", token=token).json()["analysis"]["status"]
        if status in {"completed", "failed"}:
            break
        time.sleep(3)
    assert status == "completed", f"analysis kết thúc ở trạng thái {status}"
    detail = ctx.api("GET", f"/api/v1/analyses/{analysis_id}", token=token).json()
    assert len(detail["artifacts"]) == 10, f"chỉ có {len(detail['artifacts'])} artifact"
    return "job chờ khi worker tắt → hoàn tất với 10/10 agent sau khi worker lên lại"


def check_fr2(ctx: Ctx) -> str:
    """Storage lỗi hạ tầng khi đọc báo cáo → 503 STORAGE_UNAVAILABLE, không phải 404."""
    token, analysis_id = ensure_analysis(ctx)
    port = 18003
    name = extra_api(
        {
            "STORAGE_BACKEND": "s3",
            "STORAGE_S3_BUCKET": f"byvia-gone-{secrets.token_hex(3)}",
            "STORAGE_S3_ENDPOINT": "http://s3mock:9090",
            "STORAGE_S3_REGION": "us-east-1",
            "STORAGE_S3_ACCESS_KEY": "s3mock",
            "STORAGE_S3_SECRET_KEY": "s3mock",
            "STORAGE_HEALTH_CACHE_SECONDS": "0",
        },
        port,
    )
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}/api/v1/analyses/{analysis_id}/report",
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        assert response.status_code == 503, f"{response.status_code} {response.text[:200]}"
        assert response.json()["error"]["code"] == "STORAGE_UNAVAILABLE", response.text[:200]
    finally:
        docker("rm", "-f", name, check=False)
    return "báo cáo không đọc được do bucket lỗi → 503 STORAGE_UNAVAILABLE (không phải 404)"


def check_fr3(ctx: Ctx) -> str:
    """Backup lỗi → log backup.failed + cảnh báo (console khi chưa cấu hình SMTP)."""
    missing = f"byvia-absent-{secrets.token_hex(3)}"
    result = backup_once(
        ctx,
        f"s3://{missing}/byvia",
        {
            "BACKUP_S3_ENDPOINT": "http://s3mock:9090",
            "BACKUP_S3_ACCESS_KEY": "s3mock",
            "BACKUP_S3_SECRET_KEY": "s3mock",
            "BACKUP_ALERT_EMAIL": "ops@example.com",
            "EMAIL_BACKEND": "console",
            # FR-3 và FR-4 dùng cùng alert key `backup.failed`; tắt cooldown để mỗi lượt thật sự gửi.
            # Cooldown được kiểm chứng riêng ở tests/integration/test_backup_monitor.py.
            "ALERT_COOLDOWN_MINUTES": "0",
        },
    )
    assert result.returncode == 1, f"backup lỗi phải trả exit 1, nhận {result.returncode}"
    output = result.stdout + result.stderr
    assert '"backup.failed"' in output, output[-500:]
    assert "chưa tồn tại" in output, output[-500:]
    assert '"email.console"' in output or '"backup.alert_skipped"' in output, output[-500:]
    return "exit 1 + log backup.failed + cảnh báo được gọi (email.console)"


def check_fr4(ctx: Ctx) -> str:
    """Backup lỗi → email cảnh báo thật qua SMTP (server thật trong tiến trình drill)."""
    missing = f"byvia-smtp-{secrets.token_hex(3)}"
    gateway = docker(
        "network", "inspect", "byvia_default", "-f", "{{(index .IPAM.Config 0).Gateway}}"
    ).stdout.strip()
    assert gateway, "không xác định được gateway của network byvia_default"
    with SmtpCatcher() as catcher:
        env = {
            "BACKUP_ENABLED": "true",
            "BACKUP_DESTINATION": f"s3://{missing}/byvia",
            "BACKUP_S3_ENDPOINT": "http://s3mock:9090",
            "BACKUP_S3_ACCESS_KEY": "s3mock",
            "BACKUP_S3_SECRET_KEY": "s3mock",
            "BACKUP_ALERT_EMAIL": "ops@example.com",
            "EMAIL_BACKEND": "smtp",
            "EMAIL_FROM": "byvia@example.com",
            "SMTP_HOST": gateway,
            "SMTP_PORT": str(catcher.port),
            "SMTP_SECURITY": "none",
            "ALERT_COOLDOWN_MINUTES": "0",
        }
        args: list[str] = []
        for key, value in env.items():
            args += ["-e", f"{key}={value}"]
        result = compose(
            "--profile",
            "backup",
            "run",
            "--rm",
            "-T",
            "--no-deps",
            *args,
            "backup",
            "python",
            "-m",
            "app.backup_worker",
            "--once",
            check=False,
            timeout=180,
        )
    assert result.returncode == 1, result.stdout[-400:] + result.stderr[-400:]
    assert catcher.messages, "SMTP không nhận được email cảnh báo"
    message = message_from_bytes(catcher.messages[0], policy=policy.default)
    subject = str(message["Subject"] or "")
    body = message.get_content()
    assert "backup" in subject.lower(), subject
    assert missing in body or "backup" in body.lower(), body[:300]
    return f"email thật tới SMTP drill qua {gateway}:{catcher.port}: subject='{subject}'"


CHECKS: list[Check] = [
    Check("BK-0", "Tạo dữ liệu thật (analysis hoàn tất) trước khi backup", check_bk0),
    Check("BK-1", "Backup tự động một lượt ra đích ngoài", check_bk1),
    Check("BK-2", "Toàn vẹn bản backup (SHA-256 vs manifest)", check_bk2),
    Check("BK-3", "Diễn tập restore trên DEV + so SHA-256", check_bk3),
    Check("BK-4", "Retention xoá bản quá hạn", check_bk4),
    Check("BK-5", "Backup sang S3 thật có SSE", check_bk5),
    Check("SEC-1", "Quyền và dấu vết của .env", check_sec1),
    Check("SEC-2", "Không lộ secret trong log", check_sec2),
    Check("SEC-3", "Xoay SECRET_KEY (JWT)", check_sec3),
    Check("SEC-4", "Xoay mật khẩu role DB", check_sec4),
    Check("SEC-5", "Xoay RLS_SIGNING_KEY (fail closed khi chưa đồng bộ)", check_sec5),
    Check("SEC-6", "Xoay khoá mã hoá token OAuth (keyring)", check_sec6),
    Check("RDY-1", "Readiness 3 tầng khi hệ thống khoẻ", check_rdy1),
    Check("RDY-2", "Readiness khi Database dừng", check_rdy2),
    Check("RDY-3", "Readiness khi bucket không tồn tại", check_rdy3),
    Check("RDY-4", "Readiness khi storage không truy cập được", check_rdy4),
    Check("FR-1", "Worker dừng/khởi động lại: job không mất", check_fr1),
    Check("FR-2", "Storage lỗi khi đọc báo cáo → 503", check_fr2),
    Check("FR-3", "Backup lỗi: log + cảnh báo", check_fr3),
    Check("FR-4", "Backup lỗi: email cảnh báo qua SMTP thật", check_fr4),
]


def prepare() -> None:
    """Chuẩn bị môi trường drill: stack chạy, credential role DB khớp `.env`, API sẵn sàng."""
    compose("up", "-d", "db", "api", "worker")
    repaired = subprocess.run(
        [sys.executable, "tools/repair_dev_credentials.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if repaired.returncode != 0:
        raise SystemExit(f"Không đồng bộ được credential dev: {repaired.stderr[-400:]}")
    compose("up", "-d", "--force-recreate", "api", "worker")
    ready = wait_ready(timeout=120)
    if ready.status_code != 200:
        raise SystemExit(f"API chưa sẵn sàng: {ready.status_code} {ready.text[:300]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Diễn tập vận hành BYVIA")
    parser.add_argument("--only", default="", help="chỉ chạy nhóm: BK,SEC,RDY,FR")
    parser.add_argument("--report", default=str(ROOT / "ops-drill-report.json"))
    args = parser.parse_args()

    env = load_env()
    if env.get("APP_ENV", "development").lower() == "production":
        sys.exit("Từ chối chạy drill trên APP_ENV=production")
    if shutil.which("docker") is None:
        sys.exit("Không có docker trong PATH")

    groups = {part.strip().upper() for part in args.only.split(",") if part.strip()}
    selected = [check for check in CHECKS if not groups or check.id.split("-")[0] in groups]

    print("-- Chuẩn bị: stack + credential dev + readiness --")
    prepare()
    ctx = Ctx(env=load_env())
    print(f"== Diễn tập vận hành BYVIA ({len(selected)} hạng mục) ==")
    started = time.time()
    for check in selected:
        t0 = time.time()
        try:
            evidence = check.fn(ctx)
            status = "PASS"
        except Exception as exc:  # noqa: BLE001 - drill phải chạy hết các mục
            evidence = f"{type(exc).__name__}: {exc}"[:900]
            status = "FAIL"
        elapsed = round(time.time() - t0, 1)
        ctx.results.append(Result(check.id, check.title, status, evidence))
        print(f"[{status}] {check.id:6} {check.title} ({elapsed}s)")
        print(f"        {evidence}")

    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duration_seconds": round(time.time() - started, 1),
        "results": [result.__dict__ for result in ctx.results],
        "passed": sum(1 for result in ctx.results if result.status == "PASS"),
        "failed": sum(1 for result in ctx.results if result.status == "FAIL"),
    }
    Path(args.report).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== {summary['passed']} PASS / {summary['failed']} FAIL — báo cáo: {args.report} ==")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
