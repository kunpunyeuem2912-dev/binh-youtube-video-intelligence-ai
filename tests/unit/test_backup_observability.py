"""Backup/verify/restore dữ liệu Prometheus + Alertmanager: chạy thật trên HTTP server cục bộ."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "backup_observability.py"


def _load():
    spec = importlib.util.spec_from_file_location("backup_observability", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _Handler(BaseHTTPRequestHandler):
    seen_auth: list[str] = []

    def do_POST(self) -> None:  # noqa: N802 - API của http.server
        _Handler.seen_auth.append(self.headers.get("Authorization", ""))
        body = json.dumps({"status": "success", "data": {"name": "snap-test"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        return


@pytest.fixture
def prom_server(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Handler.seen_auth.clear()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def _fixture_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    prom = tmp_path / "prometheus"
    (prom / "snapshots" / "snap-test" / "block").mkdir(parents=True)
    (prom / "snapshots" / "snap-test" / "block" / "chunks").write_text("000001")
    am = tmp_path / "alertmanager"
    am.mkdir()
    (am / "nflog").write_text("notification log")
    (am / "silences").write_text("[]")
    return prom, am, tmp_path / "backups"


def test_snapshot_uses_basic_auth_when_configured(prom_server, monkeypatch):
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_USER", "byvia")
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD", "mat-khau")
    name = _load().request_snapshot(prom_server)
    assert name == "snap-test"
    assert _Handler.seen_auth[-1].startswith("Basic ")


def test_snapshot_without_credentials_sends_no_auth_header(prom_server, monkeypatch):
    monkeypatch.delenv("PROMETHEUS_BASIC_AUTH_USER", raising=False)
    monkeypatch.delenv("PROMETHEUS_BASIC_AUTH_PASSWORD", raising=False)
    assert _load().request_snapshot(prom_server) == "snap-test"
    assert _Handler.seen_auth[-1] == ""


def test_backup_manifest_verify_and_restore_roundtrip(tmp_path):
    tool = _load()
    prom, am, backups = _fixture_dirs(tmp_path)

    manifest = tool.run_once(backups, prom, am, keep=7, snapshot_name="snap-test")
    data = json.loads(manifest.read_text())
    assert {entry["archive"] for entry in data["archives"]} == {
        next(backups.glob("obs-prom-*.tar.gz")).name,
        next(backups.glob("obs-am-*.tar.gz")).name,
    }
    assert all(len(entry["sha256"]) == 64 for entry in data["archives"])
    assert tool.verify_manifest(manifest) == []

    dest = tmp_path / "restore"
    tool.restore_manifest(manifest, dest)
    assert (dest / "snapshots" / "snap-test" / "block" / "chunks").read_text() == "000001"
    assert (dest / "alertmanager" / "nflog").read_text() == "notification log"


def test_tampered_archive_is_detected(tmp_path):
    tool = _load()
    prom, am, backups = _fixture_dirs(tmp_path)
    manifest = tool.run_once(backups, prom, am, keep=7, snapshot_name="snap-test")

    archive = next(backups.glob("obs-am-*.tar.gz"))
    archive.write_bytes(archive.read_bytes() + b"tamper")

    errors = tool.verify_manifest(manifest)
    assert errors and "sha256 lệch" in errors[0]
    with pytest.raises(SystemExit, match="Manifest hỏng"):
        tool.restore_manifest(manifest, tmp_path / "restore")


def test_prune_keeps_newest_manifests(tmp_path):
    tool = _load()
    backups = tmp_path / "backups"
    backups.mkdir()
    for index in range(3):
        archive = backups / f"obs-am-2026010{index + 1}T000000Z.tar.gz"
        archive.write_bytes(b"payload")
        manifest = {
            "created_at": f"2026-01-0{index + 1}T00:00:00+00:00",
            "archives": [{"archive": archive.name, "sha256": tool.sha256_file(archive)}],
        }
        (backups / f"manifest-2026010{index + 1}T000000Z.json").write_text(json.dumps(manifest))

    removed = tool.prune(backups, keep=2)

    assert sorted(p.name for p in backups.glob("manifest-*.json")) == [
        "manifest-20260102T000000Z.json",
        "manifest-20260103T000000Z.json",
    ]
    assert sorted(p.name for p in backups.glob("obs-*.tar.gz")) == [
        "obs-am-20260102T000000Z.tar.gz",
        "obs-am-20260103T000000Z.tar.gz",
    ]
    assert "manifest-20260101T000000Z.json" in removed


def test_run_once_fails_when_no_data(tmp_path):
    tool = _load()
    with pytest.raises(SystemExit, match="Không có dữ liệu"):
        tool.run_once(tmp_path / "backups", tmp_path / "nope", tmp_path / "nope2", keep=1, snapshot_name="x")
