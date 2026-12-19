#!/usr/bin/env python3
"""Sinh `alertmanager.generated.yml` từ biến môi trường (không commit credential).

Vì sao cần: Alertmanager không đọc biến môi trường trong file cấu hình. Thay vì dán
webhook URL / mật khẩu SMTP vào file được version-control, script này render file cấu
hình cục bộ (quyền 0600, đã gitignore) từ `.env`.

Kênh nhận được bật khi có biến tương ứng:
  ALERTMANAGER_WEBHOOK_URL      → webhook (khuyến nghị https; http chỉ cho mạng nội bộ)
  ALERTMANAGER_EMAIL_TO         → email qua SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD
Không có biến nào → receiver rỗng, stack vẫn chạy, cảnh báo chỉ nằm trong Alertmanager UI.

Chạy:
  python3 tools/render_alertmanager_config.py            # render
  python3 tools/render_alertmanager_config.py --print    # in ra stdout, không ghi file
Kiểm cấu hình sau khi render (trong container):
  docker compose --profile obs run --rm --entrypoint amtool alertmanager \
      check-config /etc/alertmanager/alertmanager.generated.yml
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "infra/observability/alertmanager/alertmanager.generated.yml"

ROUTE = """route:
  receiver: default
  group_by: [alertname, severity]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
  routes:
    - matchers: [severity="critical"]
      receiver: default
      repeat_interval: 1h

inhibit_rules:
  # API chết thì đừng bắn thêm cảnh báo phụ thuộc vào nó
  - source_matchers: [alertname="ByviaApiDown"]
    target_matchers: [severity=~"warning|info"]
    equal: []
"""


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _bool(value: str, default: bool) -> bool:
    raw = (value or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def build(env: dict[str, str]) -> tuple[str, list[str], list[str]]:
    """Trả về (yaml, kênh đã bật, cảnh báo cấu hình)."""
    lines: list[str] = [
        "# FILE SINH TỰ ĐỘNG bởi tools/render_alertmanager_config.py — không commit.",
        "# Nguồn: biến môi trường trong .env (webhook URL, SMTP).",
        "global:",
        "  resolve_timeout: 5m",
    ]
    receivers = ["  - name: default"]
    children: list[str] = []
    enabled: list[str] = []
    warnings: list[str] = []

    webhook = env.get("ALERTMANAGER_WEBHOOK_URL", "").strip()
    if webhook:
        scheme = urlparse(webhook).scheme
        if scheme not in {"http", "https"}:
            warnings.append("ALERTMANAGER_WEBHOOK_URL phải là http(s) — bỏ qua webhook")
        else:
            if scheme == "http" and not _bool(env.get("ALERTMANAGER_ALLOW_INSECURE_HTTP", ""), False):
                warnings.append(
                    "ALERTMANAGER_WEBHOOK_URL dùng http: chỉ chấp nhận trong mạng nội bộ; "
                    "đặt ALERTMANAGER_ALLOW_INSECURE_HTTP=true để xác nhận"
                )
            children.append("    webhook_configs:")
            children.append(f"      - url: {_q(webhook)}")
            children.append("        send_resolved: true")
            children.append("        max_alerts: 0")
            enabled.append("webhook")

    email_to = env.get("ALERTMANAGER_EMAIL_TO", "").strip()
    if email_to:
        smtp_host = env.get("SMTP_HOST", "").strip()
        smtp_from = env.get("EMAIL_FROM", "").strip()
        if not smtp_host:
            warnings.append("ALERTMANAGER_EMAIL_TO có nhưng SMTP_HOST rỗng — bỏ qua email")
        elif not smtp_from:
            warnings.append("ALERTMANAGER_EMAIL_TO có nhưng EMAIL_FROM rỗng — bỏ qua email")
        else:
            port = env.get("SMTP_PORT", "").strip() or "587"
            user = env.get("SMTP_USER", "").strip()
            password = env.get("SMTP_PASSWORD", "").strip()
            require_tls = _bool(env.get("ALERTMANAGER_SMTP_REQUIRE_TLS", ""), port != "25")
            lines += [
                f"  smtp_smarthost: {_q(f'{smtp_host}:{port}')}",
                f"  smtp_from: {_q(smtp_from)}",
                f"  smtp_require_tls: {'true' if require_tls else 'false'}",
            ]
            if user:
                lines.append(f"  smtp_auth_username: {_q(user)}")
                if password:
                    lines.append(f"  smtp_auth_password: {_q(password)}")
                else:
                    warnings.append("SMTP_USER có nhưng SMTP_PASSWORD rỗng — email sẽ lỗi xác thực")
            children.append("    email_configs:")
            children.append(f"      - to: {_q(email_to)}")
            children.append("        send_resolved: true")
            children.append("        headers:")
            subject = "[BYVIA][{{ .Status | toUpper }}] {{ .CommonLabels.alertname }}"
            children.append(f"          Subject: {_q(subject)}")
            enabled.append("email")

    if children:
        receivers += children
    body = "\n".join(lines) + "\n\n" + ROUTE + "\nreceivers:\n" + "\n".join(receivers) + "\n"
    return body, enabled, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", dest="to_stdout", action="store_true", help="in ra stdout")
    parser.add_argument("--out", default=str(TARGET), help="đường dẫn file đích")
    args = parser.parse_args()

    body, enabled, warnings = build(dict(os.environ))
    for warning in warnings:
        print(f"! {warning}", file=sys.stderr)

    if args.to_stdout:
        print(body, end="")
        return 0

    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    target.chmod(stat.S_IRUSR | stat.S_IWUSR)
    channels = ", ".join(enabled) if enabled else "không có (receiver rỗng)"
    print(f"Đã ghi {target} (0600). Kênh nhận: {channels}")
    if not enabled:
        print("Chưa cấu hình kênh: cảnh báo chỉ hiển thị trong Alertmanager, không gửi ra ngoài.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
