"""Audit tĩnh `docker-compose.yml`: credential migration không được vào api/worker.

Không cần Docker: đọc YAML và kiểm tra cấu trúc. Đây là hàng rào chống tái phát lỗi
`env_file: .env` — cách đó đẩy toàn bộ secret (kể cả DSN của role owner) vào mọi container.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

COMPOSE = pathlib.Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _services() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def _environment(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        return dict(item.split("=", 1) for item in env)
    return {k: ("" if v is None else str(v)) for k, v in env.items()}


def test_no_service_injects_whole_env_file():
    for name, service in _services().items():
        assert not service.get("env_file"), (
            f"service '{name}' dùng env_file: mọi secret trong file đó vào container, "
            "hãy khai báo từng biến trong `environment`"
        )


def test_api_and_worker_have_no_migration_credential():
    for name in ("api", "worker"):
        env = _environment(_services()[name])
        assert env.get("MIGRATION_DATABASE_URL", "") == "", (
            f"{name} không được có MIGRATION_DATABASE_URL (credential owner/migration)"
        )
        assert "APP_MIGRATOR_DB_PASSWORD" not in env, f"{name} không được có mật khẩu app_migrator"


def test_api_and_worker_only_get_their_own_role_url():
    api = _environment(_services()["api"])
    worker = _environment(_services()["worker"])
    assert "WORKER_DATABASE_URL" not in api, "API không được có DSN của app_worker"
    assert "AUTH_DATABASE_URL" not in worker, "worker không được có DSN của app_auth"
    assert api["AUTH_DATABASE_URL"].startswith("postgresql+asyncpg://app_auth:")
    assert worker["WORKER_DATABASE_URL"].startswith("postgresql+asyncpg://app_worker:")
    assert api["DATABASE_URL"].startswith("postgresql+asyncpg://app_rw:")


def test_migrate_service_is_the_only_one_with_owner_credential():
    holders = [
        name for name, service in _services().items() if _environment(service).get("MIGRATION_DATABASE_URL")
    ]
    assert holders == ["migrate"], f"Chỉ service migrate được có credential migration: {holders}"


def test_database_port_is_bound_to_loopback():
    ports = _services()["db"].get("ports") or []
    assert all(str(p).startswith("127.0.0.1:") for p in ports), (
        "PostgreSQL không được expose ra ngoài loopback"
    )
