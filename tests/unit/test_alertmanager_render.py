"""Render cấu hình Alertmanager từ env: không commit credential, thiếu biến thì không bật kênh."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "render_alertmanager_config.py"


def _load():
    spec = importlib.util.spec_from_file_location("render_alertmanager_config", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_no_channel_configured_keeps_empty_receiver():
    body, enabled, warnings = _load().build({})
    assert enabled == []
    assert warnings == []
    assert "receivers:\n  - name: default\n" in body


def test_webhook_receiver_rendered():
    body, enabled, warnings = _load().build({"ALERTMANAGER_WEBHOOK_URL": "https://hooks.example.com/byvia"})
    assert enabled == ["webhook"]
    assert warnings == []
    assert 'url: "https://hooks.example.com/byvia"' in body
    assert "send_resolved: true" in body


def test_plain_http_webhook_needs_explicit_opt_in():
    _, enabled, warnings = _load().build({"ALERTMANAGER_WEBHOOK_URL": "http://sink:9099/hook"})
    assert enabled == ["webhook"]
    assert any("http" in warning for warning in warnings)

    _, _, no_warning = _load().build(
        {"ALERTMANAGER_WEBHOOK_URL": "http://sink:9099/hook", "ALERTMANAGER_ALLOW_INSECURE_HTTP": "true"}
    )
    assert no_warning == []


def test_email_receiver_rendered_with_smtp():
    body, enabled, warnings = _load().build(
        {
            "ALERTMANAGER_EMAIL_TO": "ops@example.com",
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "bot",
            "SMTP_PASSWORD": "secret",
            "EMAIL_FROM": "byvia@example.com",
        }
    )
    assert enabled == ["email"]
    assert warnings == []
    assert 'smtp_smarthost: "smtp.example.com:587"' in body
    assert 'smtp_auth_password: "secret"' in body
    assert 'to: "ops@example.com"' in body


def test_email_without_smtp_host_is_skipped():
    _, enabled, warnings = _load().build({"ALERTMANAGER_EMAIL_TO": "ops@example.com"})
    assert enabled == []
    assert any("SMTP_HOST" in warning for warning in warnings)


@pytest.mark.parametrize("bad_url", ["ftp://example.com/hook", "hooks.example.com"])
def test_non_http_webhook_is_ignored(bad_url):
    _, enabled, warnings = _load().build({"ALERTMANAGER_WEBHOOK_URL": bad_url})
    assert enabled == []
    assert any("http" in warning for warning in warnings)
