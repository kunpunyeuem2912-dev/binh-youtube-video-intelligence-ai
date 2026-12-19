#!/usr/bin/env python3
"""Sinh cấu hình Prometheus có xác thực/TLS từ biến môi trường (không commit credential).

Sinh ra trong `infra/observability/prometheus/` (đã gitignore):
  - `web.generated.yml`: `basic_auth_users` (bcrypt) + `tls_server_config` nếu có cert
  - `prometheus.generated.yml`: bản sao `prometheus.yml` với block basic_auth cho self-scrape
  - `scrape_password`: mật khẩu cho Prometheus tự scrape chính nó (0640, cùng group OBS_GID)

Dùng:
    PROMETHEUS_BASIC_AUTH_USER=byvia \\
    PROMETHEUS_BASIC_AUTH_PASSWORD_HASH='$2y$05$...' \\
    PROMETHEUS_TLS_CERT_FILE=/etc/byvia/tls/fullchain.pem \\
    PROMETHEUS_TLS_KEY_FILE=/etc/byvia/tls/privkey.pem \\
        python3 tools/render_prometheus_config.py

Tạo hash bcrypt mà không cần cài gì thêm:
    docker run --rm httpd:2.4-alpine htpasswd -nbB byvia 'mat-khau-rat-manh'
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

OBS_DIR = Path(__file__).resolve().parent.parent / "infra" / "observability" / "prometheus"
MARKER = "# __SELF_SCRAPE_AUTH__"
BCRYPT_RE = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")
MIN_PASSWORD = 16


def _q(value: str) -> str:
    """Quote chuỗi YAML an toàn (dùng nháy đơn, escape nháy đơn bên trong)."""

    return "'" + value.replace("'", "''") + "'"


def _write(path: Path, content: str, mode: int) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def render_web_config(username: str | None, password_hash: str | None, tls: tuple[str, str] | None) -> str:
    lines = [
        "# File sinh tự động bởi tools/render_prometheus_config.py — KHÔNG sửa tay, KHÔNG commit.",
    ]
    if username and password_hash:
        lines += [
            "basic_auth_users:",
            f"  {_q(username)}: {_q(password_hash)}",
        ]
    else:
        lines.append("basic_auth_users: {}")
    if tls:
        cert, key = tls
        lines += [
            "tls_server_config:",
            f"  cert_file: {_q(cert)}",
            f"  key_file: {_q(key)}",
            "  min_version: TLS12",
        ]
    return "\n".join(lines) + "\n"


def render_scrape_config(
    base: str,
    username: str | None,
    tls: tuple[str, str] | None = None,
    insecure_skip_verify: bool = False,
) -> str:
    """Thay marker bằng block cho self-scrape (basic_auth, scheme, tls_config) hoặc xoá marker."""

    if not base.count(MARKER):
        raise SystemExit(f"prometheus.yml thiếu marker {MARKER}")
    lines: list[str] = []
    if tls:
        lines += ["    scheme: https"]
    if username:
        lines += [
            "    basic_auth:",
            f"      username: {_q(username)}",
            "      password_file: /etc/prometheus/scrape_password",
        ]
    if tls:
        lines.append("    tls_config:")
        if insecure_skip_verify:
            lines.append("      insecure_skip_verify: true")
        else:
            lines.append(f"      ca_file: {_q(tls[0])}")
    return base.replace(MARKER, "\n".join(lines))


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--obs-dir", type=Path, default=OBS_DIR, help="thư mục cấu hình Prometheus")
    args = parser.parse_args(argv)

    obs_dir: Path = args.obs_dir
    base_path = obs_dir / "prometheus.yml"
    generated_config = obs_dir / "prometheus.generated.yml"
    generated_web = obs_dir / "web.generated.yml"
    scrape_password = obs_dir / "scrape_password"

    username = _env("PROMETHEUS_BASIC_AUTH_USER")
    password = _env("PROMETHEUS_BASIC_AUTH_PASSWORD")
    password_hash = _env("PROMETHEUS_BASIC_AUTH_PASSWORD_HASH")
    # Đường dẫn trong container (ghi vào config) + đường dẫn trên host (để kiểm tra tồn tại)
    cert = _env("PROMETHEUS_TLS_CERT_FILE")
    key = _env("PROMETHEUS_TLS_KEY_FILE")
    cert_host = _env("PROMETHEUS_TLS_CERT_HOST_FILE")
    key_host = _env("PROMETHEUS_TLS_KEY_HOST_FILE")

    if username and not (password or password_hash):
        raise SystemExit(
            "Cần PROMETHEUS_BASIC_AUTH_PASSWORD (và/hoặc PROMETHEUS_BASIC_AUTH_PASSWORD_HASH) "
            "khi đặt PROMETHEUS_BASIC_AUTH_USER."
        )
    if (password or password_hash) and not username:
        raise SystemExit("Cần PROMETHEUS_BASIC_AUTH_USER khi đặt mật khẩu/hash cho Prometheus.")
    if username and not password:
        raise SystemExit(
            "Cần PROMETHEUS_BASIC_AUTH_PASSWORD: Prometheus tự scrape chính nó nên phải có mật "
            "khẩu gốc; hash bcrypt không dùng lại được."
        )
    if password:
        if len(password) < MIN_PASSWORD:
            raise SystemExit(f"PROMETHEUS_BASIC_AUTH_PASSWORD phải dài ít nhất {MIN_PASSWORD} ký tự.")
        if not password_hash:
            try:
                import bcrypt  # type: ignore[import-not-found]
            except ModuleNotFoundError:
                raise SystemExit(
                    "Không có module bcrypt nên không tự băm được mật khẩu. Đặt thêm "
                    "PROMETHEUS_BASIC_AUTH_PASSWORD_HASH, tạo bằng:\n"
                    "  docker run --rm httpd:2.4-alpine htpasswd -nbB <user> '<password>'\n"
                    "(phần sau dấu ':' là hash cần đặt)."
                ) from None
            password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()
    if password_hash and not BCRYPT_RE.match(password_hash):
        raise SystemExit("PROMETHEUS_BASIC_AUTH_PASSWORD_HASH phải là hash bcrypt ($2a$/$2b$/$2y$).")

    tls: tuple[str, str] | None = None
    if cert or key:
        if not (cert and key):
            raise SystemExit("Cần đủ PROMETHEUS_TLS_CERT_FILE và PROMETHEUS_TLS_KEY_FILE.")
        for path in (cert_host or cert, key_host or key):
            if not Path(path).is_file():
                raise SystemExit(f"Không thấy file TLS: {path}")
        tls = (cert, key)

    base = base_path.read_text(encoding="utf-8")
    insecure = _env("PROMETHEUS_TLS_SKIP_VERIFY").lower() in {"1", "true", "yes"}
    _write(
        generated_config,
        render_scrape_config(base, username or None, tls, insecure),
        0o640,
    )
    _write(generated_web, render_web_config(username or None, password_hash or None, tls), 0o640)

    if username and password:
        _write(scrape_password, password, 0o640)

    print(f"Đã sinh: {generated_config.name}, {generated_web.name}")
    print("Đặt trong .env: PROMETHEUS_CONFIG_FILE=prometheus.generated.yml")
    print("                PROMETHEUS_WEB_CONFIG_FILE=web.generated.yml")
    if username:
        print(f"Bật basic auth cho user '{username}'" + (" + TLS" if tls else ""))
        print("Grafana dùng PROMETHEUS_BASIC_AUTH_USER/PASSWORD để query.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
