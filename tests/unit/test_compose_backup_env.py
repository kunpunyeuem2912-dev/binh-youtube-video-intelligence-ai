"""Audit tĩnh `docker-compose.yml`: biến backup/restore phải vào đúng container.

Compose cố ý không dùng `env_file` (xem đầu file), nên biến nào không khai báo trong
`environment` thì container không thấy. Trước đây `backup` và `restore-drill` thiếu
`BACKUP_DESTINATION`, khiến worker định kỳ luôn fail với "BACKUP_DESTINATION rỗng".
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

COMPOSE = pathlib.Path(__file__).resolve().parents[2] / "docker-compose.yml"

BACKUP_KEYS = (
    "BACKUP_ENABLED",
    "BACKUP_INTERVAL_HOURS",
    "BACKUP_DESTINATION",
    "BACKUP_RETENTION_DAYS",
    "BACKUP_ALERT_EMAIL",
    "BACKUP_MAX_AGE_HOURS",
    "BACKUP_S3_REGION",
    "BACKUP_S3_ENDPOINT",
    "BACKUP_S3_ACCESS_KEY",
    "BACKUP_S3_SECRET_KEY",
    "BACKUP_S3_SSE",
)

RESTORE_KEYS = (
    "RESTORE_DRILL_ENABLED",
    "RESTORE_DRILL_INTERVAL_HOURS",
    "RESTORE_DRILL_KEEP_DIRS",
    "RESTORE_DRILL_ALLOW_PRODUCTION",
    "RESTORE_DRILL_MAX_AGE_HOURS",
    "BACKUP_DESTINATION",
    "BACKUP_S3_ACCESS_KEY",
    "BACKUP_S3_SECRET_KEY",
)


def _services() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def _environment(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        return dict(item.split("=", 1) for item in env)
    return {k: ("" if v is None else str(v)) for k, v in env.items()}


def test_backup_service_receives_all_backup_settings():
    env = _environment(_services()["backup"])
    missing = [key for key in BACKUP_KEYS if key not in env]
    assert not missing, f"service 'backup' thiếu biến: {missing}"


def test_restore_drill_receives_destination_and_restore_settings():
    env = _environment(_services()["restore-drill"])
    missing = [key for key in RESTORE_KEYS if key not in env]
    assert not missing, f"service 'restore-drill' thiếu biến: {missing}"


def test_api_only_gets_age_threshold_not_backup_credentials():
    env = _environment(_services()["api"])
    assert "BACKUP_MAX_AGE_HOURS" in env
    assert "RESTORE_DRILL_MAX_AGE_HOURS" in env
    for secret_key in ("BACKUP_S3_ACCESS_KEY", "BACKUP_S3_SECRET_KEY", "BACKUP_DESTINATION"):
        assert secret_key not in env, f"api không cần {secret_key} (least privilege)"
