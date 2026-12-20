"""Sinh cấu hình Prometheus (basic auth + TLS) từ env, không commit credential."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

TOOL = Path(__file__).resolve().parents[2] / "tools" / "render_prometheus_config.py"
HASH = "$2y$12$" + "a" * 53


def _load():
    spec = importlib.util.spec_from_file_location("render_prometheus_config", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _obs_dir(tmp_path: Path) -> Path:
    base = (TOOL.parents[1] / "infra" / "observability" / "prometheus" / "prometheus.yml").read_text()
    obs = tmp_path / "prometheus"
    obs.mkdir()
    (obs / "prometheus.yml").write_text(base)
    return obs


def test_without_env_renders_no_auth(tmp_path, monkeypatch):
    for name in (
        "PROMETHEUS_BASIC_AUTH_USER",
        "PROMETHEUS_BASIC_AUTH_PASSWORD",
        "PROMETHEUS_BASIC_AUTH_PASSWORD_HASH",
        "PROMETHEUS_TLS_CERT_FILE",
        "PROMETHEUS_TLS_KEY_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    obs = _obs_dir(tmp_path)

    assert _load().main(["--obs-dir", str(obs)]) == 0

    web = (obs / "web.generated.yml").read_text()
    assert "basic_auth_users: {}" in web
    assert "tls_server_config" not in web
    scrape = (obs / "prometheus.generated.yml").read_text()
    assert "__SELF_SCRAPE_AUTH__" not in scrape
    parsed = yaml.safe_load(scrape)
    assert all("basic_auth" not in job for job in parsed["scrape_configs"])
    assert yaml.safe_load((obs / "web.generated.yml").read_text()) == {"basic_auth_users": {}}
    assert not (obs / "scrape_password").exists()
    assert (obs / "web.generated.yml").stat().st_mode & 0o777 == 0o640


def test_basic_auth_written_with_bcrypt_hash_and_password_file(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_USER", "byvia")
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD_HASH", HASH)
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD", "mat-khau-rat-manh-123")

    assert _load().main(["--obs-dir", str(obs)]) == 0

    web = (obs / "web.generated.yml").read_text()
    assert f"'{HASH}'" in web
    scrape = (obs / "prometheus.generated.yml").read_text()
    parsed = yaml.safe_load(scrape)
    jobs = {job["job_name"]: job for job in parsed["scrape_configs"]}
    assert jobs["prometheus"]["basic_auth"] == {
        "username": "byvia",
        "password_file": "/etc/prometheus/scrape_password",
    }
    assert "basic_auth" not in jobs["byvia-api"]
    assert "__SELF_SCRAPE_AUTH__" not in scrape
    assert (obs / "scrape_password").read_text() == "mat-khau-rat-manh-123"
    assert (obs / "scrape_password").stat().st_mode & 0o777 == 0o640


def test_tls_block_requires_existing_files(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    monkeypatch.setenv("PROMETHEUS_TLS_CERT_FILE", str(tmp_path / "missing.pem"))
    monkeypatch.setenv("PROMETHEUS_TLS_KEY_FILE", str(tmp_path / "missing.key"))
    with pytest.raises(SystemExit, match="Không thấy file TLS"):
        _load().main(["--obs-dir", str(obs)])

    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert.write_text("x")
    key.write_text("y")
    monkeypatch.setenv("PROMETHEUS_TLS_CERT_FILE", str(cert))
    monkeypatch.setenv("PROMETHEUS_TLS_KEY_FILE", str(key))
    assert _load().main(["--obs-dir", str(obs)]) == 0
    web = (obs / "web.generated.yml").read_text()
    assert "tls_server_config" in web
    assert "min_version: TLS12" in web
    jobs = {
        j["job_name"]: j
        for j in yaml.safe_load((obs / "prometheus.generated.yml").read_text())["scrape_configs"]
    }
    assert jobs["prometheus"]["scheme"] == "https"
    assert jobs["prometheus"]["tls_config"]["ca_file"] == str(cert)


def test_rejects_short_password_and_bad_hash(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_USER", "byvia")
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD", "ngan")
    with pytest.raises(SystemExit, match="ít nhất 16"):
        _load().main(["--obs-dir", str(obs)])

    monkeypatch.delenv("PROMETHEUS_BASIC_AUTH_PASSWORD")
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD_HASH", "plain-text")
    with pytest.raises(SystemExit, match="bcrypt"):
        _load().main(["--obs-dir", str(obs)])


def test_tls_skip_verify_option_for_self_signed(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert.write_text("x")
    key.write_text("y")
    monkeypatch.setenv("PROMETHEUS_TLS_CERT_FILE", str(cert))
    monkeypatch.setenv("PROMETHEUS_TLS_KEY_FILE", str(key))
    monkeypatch.setenv("PROMETHEUS_TLS_SKIP_VERIFY", "true")

    assert _load().main(["--obs-dir", str(obs)]) == 0

    jobs = {
        j["job_name"]: j
        for j in yaml.safe_load((obs / "prometheus.generated.yml").read_text())["scrape_configs"]
    }
    assert jobs["prometheus"]["tls_config"] == {"insecure_skip_verify": True}


def test_username_without_credential_is_rejected(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_USER", "byvia")
    with pytest.raises(SystemExit, match="Cần PROMETHEUS_BASIC_AUTH_PASSWORD"):
        _load().main(["--obs-dir", str(obs)])


def test_hash_without_password_is_rejected(tmp_path, monkeypatch):
    obs = _obs_dir(tmp_path)
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_USER", "byvia")
    monkeypatch.setenv("PROMETHEUS_BASIC_AUTH_PASSWORD_HASH", HASH)
    with pytest.raises(SystemExit, match="mật khẩu gốc"):
        _load().main(["--obs-dir", str(obs)])
