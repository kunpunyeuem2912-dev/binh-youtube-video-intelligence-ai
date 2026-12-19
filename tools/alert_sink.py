#!/usr/bin/env python3
"""Sink webhook cục bộ để kiểm chứng Alertmanager gửi cảnh báo thật.

Không cần credential: chạy sink trong cùng mạng docker, trỏ `ALERTMANAGER_WEBHOOK_URL`
vào sink, bắn một alert bằng `amtool`, rồi đọc payload nhận được.

  docker run --rm --name byvia-alert-sink --network byvia_default \
      -v "$PWD/tools:/tools:ro" python:3.12-slim python /tools/alert_sink.py --port 9099

Mỗi request được in một dòng JSON: {"path": ..., "alerts": <số alert>, "body": <payload>}.
Chỉ dùng cho kiểm thử; không phải thành phần production.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Sink(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - tên do BaseHTTPRequestHandler quy định
        length = int(self.headers.get("content-length", "0") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
            alerts = len(payload.get("alerts", []))
        except json.JSONDecodeError:
            alerts = -1
        print(
            json.dumps(
                {
                    "path": self.path,
                    "alerts": alerts,
                    "status": payload.get("status") if alerts >= 0 else "unparsed",
                    "body": raw[:4000],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9099)
    args = parser.parse_args()
    print(f"alert sink nghe trên 0.0.0.0:{args.port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", args.port), Sink).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
