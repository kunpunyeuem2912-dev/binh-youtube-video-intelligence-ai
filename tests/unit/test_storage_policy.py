"""Chính sách bucket: versioning + lifecycle, kiểm trên S3 thật khi có `TEST_S3_ENDPOINT`.

Không mock: `apply_policy`/`verify_policy` gọi thẳng API S3. Khi không có endpoint (CI mặc định),
chỉ kiểm định nghĩa rule — phần này không thể sai lệch mà không ai biết.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import uuid
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "storage_policy.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("storage_policy_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["storage_policy_tool"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


tool = _load_tool()

S3_ENDPOINT = os.environ.get("TEST_S3_ENDPOINT", "")
S3_ACCESS_KEY = os.environ.get("TEST_S3_ACCESS_KEY", "s3mock")
S3_SECRET_KEY = os.environ.get("TEST_S3_SECRET_KEY", "s3mock")


def test_lifecycle_rules_cover_required_controls():
    rules = {rule["ID"]: rule for rule in tool.LIFECYCLE_RULES}
    assert rules["expire-noncurrent-versions"]["NoncurrentVersionExpiration"]["NoncurrentDays"] == 30
    assert rules["abort-incomplete-multipart"]["AbortIncompleteMultipartUpload"]["DaysAfterInitiation"] == 7
    assert rules["expire-delete-markers"]["Expiration"]["ExpiredObjectDeleteMarker"] is True
    assert all(rule["Status"] == "Enabled" for rule in tool.LIFECYCLE_RULES)


def test_probe_keys_live_under_dedicated_prefix():
    assert tool.PROBE_PREFIX.startswith("_ops-probe/")
    assert not tool.PROBE_PREFIX.startswith("tenants/")


@pytest.mark.skipif(not S3_ENDPOINT, reason="cần TEST_S3_ENDPOINT (S3Mock)")
def test_apply_and_verify_against_real_s3():
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
    )
    bucket = f"byvia-policy-{uuid.uuid4().hex[:8]}"
    client.create_bucket(Bucket=bucket)

    applied = tool.apply_policy(client, bucket)
    assert applied["versioning"] == "Enabled"
    assert set(applied["rules"]) == {rule["ID"] for rule in tool.LIFECYCLE_RULES}

    checks = {item["name"]: item for item in tool.verify_policy(client, bucket)}
    failed = [name for name, item in checks.items() if not item["ok"]]
    assert not failed, checks
    assert checks["restore_previous_version"]["ok"] is True
    assert checks["probe_cleaned_up"]["ok"] is True
