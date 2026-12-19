"""IaC bucket S3: so trạng thái thật với mong muốn (không gọi mạng, không đụng bucket thật)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "iac_s3.py"


def _load():
    spec = importlib.util.spec_from_file_location("iac_s3", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _compliant_live(bucket: str) -> dict:
    tool = _load()
    desired = tool.desired_state()
    return {
        "versioning": desired["versioning"],
        "encryption": desired["encryption"],
        "public_access_block": desired["public_access_block"],
        "lifecycle": desired["lifecycle"],
        "policy": tool.policy_document(bucket),
    }


def test_bucket_already_compliant_has_no_drift():
    tool = _load()
    bucket = "byvia-prod-storage"
    assert tool.diff_state(_compliant_live(bucket), tool.desired_state(), bucket) == []


def test_reports_each_missing_control():
    tool = _load()
    bucket = "byvia-prod-storage"
    drift = tool.diff_state({}, tool.desired_state(), bucket)
    joined = "\n".join(drift)
    assert "versioning" in joined
    assert "encryption" in joined
    assert "public_access_block.BlockPublicAcls" in joined
    assert "lifecycle: thiếu rule abort-incomplete-multipart" in joined
    assert "chưa có policy" in joined


def test_policy_denies_non_tls_for_bucket_and_objects():
    tool = _load()
    policy = tool.policy_document("byvia-prod")
    stmt = policy["Statement"][0]
    assert stmt["Sid"] == "DenyInsecureTransport"
    assert stmt["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}
    assert "arn:aws:s3:::byvia-prod" in stmt["Resource"]
    assert "arn:aws:s3:::byvia-prod/*" in stmt["Resource"]
    json.dumps(policy)  # phải serialize được để đưa vào put_bucket_policy


def test_kms_encryption_when_key_provided():
    tool = _load()
    desired = tool.desired_state("arn:aws:kms:ap-southeast-1:1:key/abc")
    rule = desired["encryption"]["Rules"][0]["ApplyServerSideEncryptionByDefault"]
    assert rule["SSEAlgorithm"] == "aws:kms"
    assert rule["KMSMasterKeyID"].endswith("/abc")


def test_policy_missing_deny_statement_is_drift():
    tool = _load()
    bucket = "byvia-prod-storage"
    live = _compliant_live(bucket)
    live["policy"] = {"Version": "2012-10-17", "Statement": []}
    drift = tool.diff_state(live, tool.desired_state(), bucket)
    assert any("DenyInsecureTransport" in item for item in drift)
