#!/usr/bin/env python3
"""Backup/verify/restore dữ liệu Prometheus + Alertmanager (OSS, chỉ dùng stdlib).

Vì sao cần: backup DB không đủ để dựng lại nguồn sự thật khi sự cố — mất TSDB là mất lịch sử
metric, mất `data/alertmanager` là mất silence và notification log.

Cách làm:
  1. Gọi API admin `POST /api/v1/admin/tsdb/snapshot` (Prometheus tự tạo snapshot nhất quán).
  2. Nén snapshot + thư mục dữ liệu Alertmanager thành tar.gz, tính SHA-256 từng file nén.
  3. Ghi manifest JSON, giữ `OBS_BACKUP_KEEP` bản mới nhất.

Dùng (chạy trong service `obs-backup`, nơi có mount các volume):
    python3 tools/backup_observability.py                 # một lần
    python3 tools/backup_observability.py --loop 86400    # chạy lặp mỗi ngày
    python3 tools/backup_observability.py --verify /backups/manifest-....json
    python3 tools/backup_observability.py --restore /backups/manifest-....json --dest /tmp/restore
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import sys
import tarfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_BACKUP_DIR = Path(os.environ.get("OBS_BACKUP_DIR", "/backups"))
DEFAULT_PROM_DATA = Path(os.environ.get("OBS_PROMETHEUS_DATA", "/data/prometheus"))
DEFAULT_AM_DATA = Path(os.environ.get("OBS_ALERTMANAGER_DATA", "/data/alertmanager"))
DEFAULT_ALERTMANAGER_DATA = DEFAULT_AM_DATA
CHUNK = 1024 * 1024


def _log(message: str) -> None:
    print(f"[obs-backup] {message}", flush=True)


def _ssl_context() -> ssl.SSLContext:
    if os.environ.get("PROMETHEUS_TLS_SKIP_VERIFY", "").lower() in {"1", "true", "yes"}:
        return ssl._create_unverified_context()  # noqa: SLF001 - dev tự ký, có chủ đích
    return ssl.create_default_context()


def request_snapshot(url: str | None = None, timeout: int = 60) -> str:
    """Yêu cầu Prometheus tạo snapshot TSDB, trả về tên thư mục snapshot."""

    base = (url or os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")).rstrip("/")
    req = urllib.request.Request(f"{base}/api/v1/admin/tsdb/snapshot", data=b"", method="POST")
    user = os.environ.get("PROMETHEUS_BASIC_AUTH_USER", "").strip()
    password = os.environ.get("PROMETHEUS_BASIC_AUTH_PASSWORD", "").strip()
    if user and password:
        import base64

        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        req.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Prometheus từ chối snapshot: HTTP {exc.code} {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Không gọi được Prometheus tại {base}: {exc.reason}") from exc
    if payload.get("status") != "success":
        raise SystemExit(f"Snapshot thất bại: {payload}")
    return str(payload["data"]["name"])


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_archive(source: Path, target: Path, arcname: str) -> dict[str, object]:
    if not source.exists():
        raise SystemExit(f"Không thấy dữ liệu để nén: {source}")
    files = 0
    with tarfile.open(target, "w:gz") as tar:
        tar.add(source, arcname=arcname, recursive=True)
        files = sum(1 for _ in source.rglob("*"))
    return {
        "archive": target.name,
        "source": str(source),
        "arcname": arcname,
        "files": files,
        "bytes": target.stat().st_size,
        "sha256": sha256_file(target),
    }


def prune(backup_dir: Path, keep: int) -> list[str]:
    """Xoá manifest + archive cũ, giữ `keep` manifest mới nhất. Trả về tên file đã xoá."""

    manifests = sorted(backup_dir.glob("manifest-*.json"))
    removed: list[str] = []
    for manifest_path in manifests[: max(0, len(manifests) - keep)]:
        try:
            data = json.loads(manifest_path.read_text())
        except json.JSONDecodeError:
            data = {"archives": []}
        for entry in data.get("archives", []):
            archive = backup_dir / str(entry.get("archive", ""))
            if archive.is_file():
                archive.unlink()
                removed.append(archive.name)
        manifest_path.unlink()
        removed.append(manifest_path.name)
    return removed


def run_once(
    backup_dir: Path = DEFAULT_BACKUP_DIR,
    prom_data: Path = DEFAULT_PROM_DATA,
    am_data: Path = DEFAULT_ALERTMANAGER_DATA,
    keep: int | None = None,
    snapshot_name: str | None = None,
) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    # microsecond để hai lần chạy trong cùng giây không ghi đè archive của nhau
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    name = snapshot_name or request_snapshot()
    _log(f"snapshot Prometheus: {name}")

    archives: list[dict[str, object]] = []
    snapshot_dir = prom_data / "snapshots" / name
    if snapshot_dir.is_dir():
        archives.append(
            make_archive(snapshot_dir, backup_dir / f"obs-prom-{stamp}.tar.gz", f"snapshots/{name}")
        )
    else:
        _log(f"cảnh báo: không thấy {snapshot_dir} (kiểm tra volume prometheus-data)")

    if am_data.is_dir():
        archives.append(make_archive(am_data, backup_dir / f"obs-am-{stamp}.tar.gz", "alertmanager"))
    else:
        _log(f"cảnh báo: không thấy {am_data} (kiểm tra mount alertmanager)")

    if not archives:
        raise SystemExit("Không có dữ liệu nào được backup — kiểm tra mount volume.")

    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "prometheus_snapshot": name,
        "archives": archives,
        "restore_hint": (
            "Prometheus: dừng service, giải nén archive vào /prometheus/snapshots/<name>, "
            "rồi chạy lại với --storage.tsdb.path trỏ tới thư mục snapshot (hoặc dùng "
            "promtool tsdb create-blocks-from openmetrics). Alertmanager: giải nén vào "
            "/alertmanager khi service đã dừng."
        ),
    }
    manifest_path = backup_dir / f"manifest-{stamp}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_path.chmod(0o640)
    _log(f"manifest: {manifest_path.name} ({len(archives)} archive)")

    removed = prune(backup_dir, keep if keep is not None else int(os.environ.get("OBS_BACKUP_KEEP", "7")))
    if removed:
        _log(f"đã xoá bản cũ: {', '.join(removed)}")
    return manifest_path


def verify_manifest(manifest_path: Path) -> list[str]:
    """Kiểm SHA-256 từng archive. Trả về danh sách lỗi (rỗng = OK)."""

    data = json.loads(manifest_path.read_text())
    errors: list[str] = []
    for entry in data.get("archives", []):
        archive = manifest_path.parent / str(entry["archive"])
        if not archive.is_file():
            errors.append(f"thiếu archive: {archive.name}")
            continue
        actual = sha256_file(archive)
        if actual != entry["sha256"]:
            errors.append(f"sha256 lệch: {archive.name} (mong {entry['sha256'][:12]}, thực {actual[:12]})")
    return errors


def restore_manifest(manifest_path: Path, dest: Path) -> list[str]:
    """Kiểm tra rồi giải nén vào `dest` (không đụng dữ liệu đang chạy)."""

    errors = verify_manifest(manifest_path)
    if errors:
        raise SystemExit("Manifest hỏng, không restore: " + "; ".join(errors))
    dest.mkdir(parents=True, exist_ok=True)
    data = json.loads(manifest_path.read_text())
    restored: list[str] = []
    for entry in data.get("archives", []):
        archive = manifest_path.parent / str(entry["archive"])
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                target = (dest / member.name).resolve()
                if not str(target).startswith(str(dest.resolve())):
                    raise SystemExit(f"Archive chứa đường dẫn không an toàn: {member.name}")
            tar.extractall(dest, filter="data")  # noqa: S202 - đã kiểm tra path traversal ở trên
        restored.append(archive.name)
    return restored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--prometheus-data", type=Path, default=DEFAULT_PROM_DATA)
    parser.add_argument("--alertmanager-data", type=Path, default=DEFAULT_AM_DATA)
    parser.add_argument("--keep", type=int, default=None, help="số manifest giữ lại")
    parser.add_argument("--loop", type=int, default=0, help="chạy lặp mỗi N giây (0 = một lần)")
    parser.add_argument("--verify", type=Path, default=None)
    parser.add_argument("--restore", type=Path, default=None)
    parser.add_argument("--dest", type=Path, default=None, help="thư mục đích khi --restore")
    args = parser.parse_args(argv)

    if args.verify:
        errors = verify_manifest(args.verify)
        if errors:
            print("\n".join(errors))
            return 1
        print(f"OK: {args.verify.name} toàn vẹn")
        return 0
    if args.restore:
        if not args.dest:
            raise SystemExit("--restore cần --dest")
        restored = restore_manifest(args.restore, args.dest)
        print(f"Đã giải nén {len(restored)} archive vào {args.dest}")
        return 0

    while True:
        run_once(args.backup_dir, args.prometheus_data, args.alertmanager_data, args.keep)
        if not args.loop:
            return 0
        _log(f"ngủ {args.loop}s")
        time.sleep(args.loop)


if __name__ == "__main__":
    sys.exit(main())
