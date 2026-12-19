"""Cấu hình cảnh báo, metrics và diễn tập restore: giá trị mặc định và validate.

Không mock: chỉ dựng `Settings` thật và gọi `validate_for_startup` thật.
"""

from __future__ import annotations

import pytest
from app.core.config import Settings


def _settings(**overrides) -> Settings:
    base = {
        "APP_ENV": "development",
        "SECRET_KEY": "s" * 48,
        "BACKUP_DESTINATION": "file:///tmp/backups",
    }
    base.update(overrides)
    return Settings(**base)


def test_auto_channels_only_console_by_default():
    assert _settings().alert_channels() == ["console"]


def test_auto_channels_expands_configured_targets():
    settings = _settings(
        BACKUP_ALERT_EMAIL="ops@example.com",
        ALERT_WEBHOOK_URL="https://example.com/hook",
        SLACK_WEBHOOK_URL="https://hooks.slack.com/services/x",
    )
    assert settings.alert_channels() == ["console", "email", "webhook", "slack"]


def test_explicit_channels_are_respected():
    settings = _settings(ALERT_CHANNELS="Console, SLACK", SLACK_WEBHOOK_URL="https://hooks/x")
    assert settings.alert_channels() == ["console", "slack"]


def test_unknown_channel_fails_startup():
    with pytest.raises(RuntimeError, match="kênh không hỗ trợ"):
        _settings(ALERT_CHANNELS="console,pagerduty").validate_for_startup()


def test_explicit_webhook_without_url_fails_startup():
    with pytest.raises(RuntimeError, match="ALERT_WEBHOOK_URL rỗng"):
        _settings(ALERT_CHANNELS="webhook").validate_for_startup()


def test_auto_mode_does_not_require_recipient_configuration():
    _settings(BACKUP_ALERT_EMAIL="", ALERT_WEBHOOK_URL="").validate_for_startup()


def test_production_requires_https_webhook():
    with pytest.raises(RuntimeError, match="https"):
        _settings(
            APP_ENV="production",
            ALERT_WEBHOOK_URL="http://example.com/hook",
            ALERT_WEBHOOK_SECRET="x" * 20,
            METRICS_TOKEN="m" * 20,
            BACKUP_ALERT_EMAIL="ops@example.com",
            CORS_ORIGINS="https://app.example.com",
            TRUSTED_HOSTS="app.example.com",
            EMAIL_BACKEND="smtp",
            SMTP_HOST="smtp.example.com",
            SMTP_USER="user",
            SMTP_PASSWORD="pass",
            OAUTH_TOKEN_ENC_KEY="a" * 44,
        ).validate_for_startup()


def test_backup_max_age_must_be_positive():
    with pytest.raises(RuntimeError, match="BACKUP_MAX_AGE_HOURS"):
        _settings(BACKUP_MAX_AGE_HOURS=0).validate_for_startup()


def test_restore_drill_requires_destination():
    with pytest.raises(RuntimeError, match="BACKUP_DESTINATION rỗng"):
        _settings(RESTORE_DRILL_ENABLED=True, BACKUP_DESTINATION="").validate_for_startup()


def test_restore_drill_blocked_in_production_without_opt_in():
    with pytest.raises(RuntimeError, match="RESTORE_DRILL_ALLOW_PRODUCTION"):
        _settings(
            APP_ENV="production",
            RESTORE_DRILL_ENABLED=True,
            CORS_ORIGINS="https://app.example.com",
            TRUSTED_HOSTS="app.example.com",
            EMAIL_BACKEND="smtp",
            SMTP_HOST="smtp.example.com",
            SMTP_USER="user",
            SMTP_PASSWORD="pass",
            OAUTH_TOKEN_ENC_KEY="a" * 44,
            METRICS_TOKEN="m" * 20,
        ).validate_for_startup()


def test_metrics_token_minimum_length():
    with pytest.raises(RuntimeError, match="METRICS_TOKEN"):
        _settings(METRICS_TOKEN="short").validate_for_startup()


def test_metrics_token_strong_is_accepted():
    _settings(METRICS_TOKEN="t" * 32).validate_for_startup()
