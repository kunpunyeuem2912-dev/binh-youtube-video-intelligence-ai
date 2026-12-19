#!/usr/bin/env python3
"""Infrastructure as Code tối giản cho bucket S3 production (idempotent, không cần Terraform).

Vì sao: bucket production phải có versioning, mã hoá, chặn public và vòng đời xoá rác; nếu chỉ
làm tay trên console thì không ai kiểm được drift. Công cụ này mô tả trạng thái mong muốn bằng
code, so với trạng thái thật (`plan`/`verify`) và áp dụng phần lệch (`apply`).

Dùng:
    export S3_BUCKET=byvia-prod-storage S3_REGION=ap-southeast-1
    python3 tools/iac_s3.py plan      # xem lệch
    python3 tools/iac_s3.py apply     # áp dụng phần lệch (không xoá dữ liệu)
    python3 tools/iac_s3.py verify    # exit 1 nếu có drift (dùng trong CI/cron)

Không bao giờ xoá object, không đổi tên bucket, không tắt versioning của bucket đang có dữ liệu.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

MIN_NONCURRENT_DAYS = 30
ABORT_MULTIPART_DAYS = 7


def desired_state(kms_key_id: str | None = None) -> dict[str, Any]:
    """Trạng thái mong muốn, độc lập với SDK để test được không cần mạng."""

    encryption: dict[str, Any] = {"SSEAlgorithm": "AES256"}
    if kms_key_id:
        encryption = {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": kms_key_id}
    return {
        "versioning": {"Status": "Enabled"},
        "encryption": {"Rules": [{"ApplyServerSideEncryptionByDefault": encryption}]},
        "public_access_block": {
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
        "lifecycle": {
            "Rules": [
                {
                    "ID": "abort-incomplete-multipart",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": ABORT_MULTIPART_DAYS},
                },
                {
                    "ID": "expire-noncurrent-versions",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "NoncurrentVersionExpiration": {"NoncurrentDays": MIN_NONCURRENT_DAYS},
                },
            ]
        },
        "deny_insecure_transport": True,
    }


def policy_document(bucket: str) -> dict[str, Any]:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "DenyInsecureTransport",
                "Effect": "Deny",
                "Principal": "*",
                "Action": "s3:*",
                "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            }
        ],
    }


def _rules_by_id(lifecycle: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    return {rule.get("ID", ""): rule for rule in (lifecycle or {}).get("Rules", [])}


def diff_state(live: dict[str, Any], desired: dict[str, Any], bucket: str) -> list[str]:
    """So trạng thái thật với mong muốn. Trả về danh sách mô tả lệch (rỗng = đạt)."""

    drift: list[str] = []

    versioning = (live.get("versioning") or {}).get("Status")
    if versioning != desired["versioning"]["Status"]:
        drift.append(f"versioning: hiện {versioning!r}, cần 'Enabled'")

    rules = ((live.get("encryption") or {}).get("Rules") or [{}])[0]
    live_sse = (rules.get("ApplyServerSideEncryptionByDefault") or {}).get("SSEAlgorithm")
    want_sse = desired["encryption"]["Rules"][0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"]
    if live_sse != want_sse:
        drift.append(f"encryption: hiện {live_sse!r}, cần {want_sse!r}")

    block = live.get("public_access_block") or {}
    for key, want in desired["public_access_block"].items():
        if block.get(key) is not want:
            drift.append(f"public_access_block.{key}: hiện {block.get(key)!r}, cần {want}")

    live_rules = _rules_by_id(live.get("lifecycle"))
    for rule in desired["lifecycle"]["Rules"]:
        current = live_rules.get(rule["ID"])
        if current is None:
            drift.append(f"lifecycle: thiếu rule {rule['ID']}")
            continue
        for key in ("AbortIncompleteMultipartUpload", "NoncurrentVersionExpiration"):
            if key in rule and current.get(key) != rule[key]:
                drift.append(f"lifecycle[{rule['ID']}].{key}: hiện {current.get(key)!r}, cần {rule[key]!r}")

    policy = live.get("policy")
    if desired["deny_insecure_transport"]:
        if not policy:
            drift.append("bucket policy: chưa có policy chặn kết nối không TLS")
        else:
            statements = {stmt.get("Sid"): stmt for stmt in policy.get("Statement", [])}
            stmt = statements.get("DenyInsecureTransport")
            if not stmt or stmt.get("Effect") != "Deny":
                drift.append("bucket policy: thiếu statement DenyInsecureTransport")
            else:
                resources = stmt.get("Resource") or []
                if f"arn:aws:s3:::{bucket}/*" not in resources:
                    drift.append("bucket policy: DenyInsecureTransport thiếu resource object")
    return drift


def _client():
    import boto3

    return boto3.client(
        "s3",
        region_name=os.environ.get("S3_REGION", "ap-southeast-1"),
        endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
    )


def read_live(client, bucket: str) -> dict[str, Any]:
    live: dict[str, Any] = {}
    live["versioning"] = client.get_bucket_versioning(Bucket=bucket)
    try:
        live["encryption"] = client.get_bucket_encryption(Bucket=bucket)
    except client.exceptions.ClientError:
        live["encryption"] = {}
    live["public_access_block"] = client.get_public_access_block(Bucket=bucket)[
        "PublicAccessBlockConfiguration"
    ]
    try:
        live["lifecycle"] = client.get_bucket_lifecycle_configuration(Bucket=bucket)
    except client.exceptions.ClientError:
        live["lifecycle"] = {"Rules": []}
    try:
        live["policy"] = json.loads(client.get_bucket_policy(Bucket=bucket)["Policy"])
    except client.exceptions.ClientError:
        live["policy"] = None
    return live


def apply_state(client, bucket: str, desired: dict[str, Any], drift: list[str]) -> list[str]:
    """Chỉ sửa phần lệch; không thao tác trên object."""

    applied: list[str] = []
    if any(item.startswith("versioning") for item in drift):
        client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration=desired["versioning"])
        applied.append("versioning")
    if any(item.startswith("encryption") for item in drift):
        client.put_bucket_encryption(
            Bucket=bucket,
            ServerSideEncryptionConfiguration=desired["encryption"],
        )
        applied.append("encryption")
    if any(item.startswith("public_access_block") for item in drift):
        client.put_public_access_block(
            Bucket=bucket, PublicAccessBlockConfiguration=desired["public_access_block"]
        )
        applied.append("public_access_block")
    if any(item.startswith("lifecycle") for item in drift):
        client.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration=desired["lifecycle"])
        applied.append("lifecycle")
    if any(item.startswith("bucket policy") for item in drift):
        client.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy_document(bucket)))
        applied.append("bucket_policy")
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "apply", "verify"])
    parser.add_argument("--bucket", default=os.environ.get("S3_BUCKET", ""))
    parser.add_argument("--kms-key-id", default=os.environ.get("S3_KMS_KEY_ID") or None)
    args = parser.parse_args(argv)

    if not args.bucket:
        raise SystemExit("Cần S3_BUCKET (hoặc --bucket).")
    desired = desired_state(args.kms_key_id)
    client = _client()
    live = read_live(client, args.bucket)
    drift = diff_state(live, desired, args.bucket)

    if args.command == "plan":
        print("\n".join(f"DRIFT {item}" for item in drift) or "OK: bucket đúng trạng thái mong muốn")
        return 0
    if args.command == "verify":
        if drift:
            print("\n".join(f"DRIFT {item}" for item in drift))
            return 1
        print("OK: không có drift")
        return 0

    if not drift:
        print("OK: không có gì cần áp dụng")
        return 0
    applied = apply_state(client, args.bucket, desired, drift)
    print(f"Đã áp dụng: {', '.join(applied)}")
    remaining = diff_state(read_live(client, args.bucket), desired, args.bucket)
    if remaining:
        print("\n".join(f"DRIFT {item}" for item in remaining))
        return 1
    print("OK: bucket đã đúng trạng thái mong muốn")
    return 0


if __name__ == "__main__":
    sys.exit(main())
