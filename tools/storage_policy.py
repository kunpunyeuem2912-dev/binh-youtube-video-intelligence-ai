"""Bật versioning + lifecycle cho bucket và kiểm tra khôi phục phiên bản cũ.

Chạy:
    python tools/storage_policy.py apply  --bucket byvia-dev
    python tools/storage_policy.py verify --bucket byvia-dev

`apply` bật versioning và đặt 3 rule lifecycle (hết hạn phiên bản cũ, dọn upload dở, dọn delete
marker mồ côi). `verify` kiểm tra cấu hình đã đúng **và** chứng minh khôi phục được phiên bản cũ:
ghi 2 phiên bản của một object thăm dò, đọc lại bản cũ bằng `VersionId`, so khớp nội dung, rồi xoá
sạch mọi phiên bản đã tạo. Object thăm dò nằm dưới prefix `_ops-probe/` nên không đụng dữ liệu thật.

Credential lấy từ `STORAGE_S3_*` (hoặc `BACKUP_S3_*` nếu `--backup-creds`). Không in ra credential.
Ở `APP_ENV=production` cần `--allow-production` để tránh chạy nhầm vào bucket thật.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

PROBE_PREFIX = "_ops-probe/"
LIFECYCLE_RULES: list[dict[str, Any]] = [
    {
        "ID": "expire-noncurrent-versions",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "NoncurrentVersionExpiration": {"NoncurrentDays": 30},
    },
    {
        "ID": "abort-incomplete-multipart",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
    },
    {
        "ID": "expire-delete-markers",
        "Status": "Enabled",
        "Filter": {"Prefix": ""},
        "Expiration": {"ExpiredObjectDeleteMarker": True},
    },
]


def _client(backup_creds: bool) -> Any:
    prefix = "BACKUP_S3" if backup_creds else "STORAGE_S3"
    endpoint = os.environ.get(f"{prefix}_ENDPOINT", "").strip() or None
    region = os.environ.get(f"{prefix}_REGION", "").strip() or "us-east-1"
    access = os.environ.get(f"{prefix}_ACCESS_KEY", "").strip()
    secret = os.environ.get(f"{prefix}_SECRET_KEY", "").strip()
    kwargs: dict[str, Any] = {
        "endpoint_url": endpoint,
        "region_name": region,
        "config": BotoConfig(retries={"max_attempts": 3, "mode": "standard"}, signature_version="s3v4"),
    }
    if access and secret:
        kwargs["aws_access_key_id"] = access
        kwargs["aws_secret_access_key"] = secret
    return boto3.client("s3", **kwargs)


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def apply_policy(client: Any, bucket: str) -> dict[str, Any]:
    client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    client.put_bucket_lifecycle_configuration(
        Bucket=bucket, LifecycleConfiguration={"Rules": LIFECYCLE_RULES}
    )
    versioning = client.get_bucket_versioning(Bucket=bucket).get("Status")
    rules = client.get_bucket_lifecycle_configuration(Bucket=bucket).get("Rules", [])
    return {"versioning": versioning, "rules": sorted(rule["ID"] for rule in rules)}


def verify_policy(client: Any, bucket: str) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    versioning = client.get_bucket_versioning(Bucket=bucket).get("Status")
    check("versioning_enabled", versioning == "Enabled", f"Status={versioning}")

    rules = {
        rule["ID"]: rule for rule in client.get_bucket_lifecycle_configuration(Bucket=bucket).get("Rules", [])
    }
    expected = {rule["ID"] for rule in LIFECYCLE_RULES}
    check(
        "lifecycle_rules_present",
        expected.issubset(rules),
        f"có={sorted(rules)} thiếu={sorted(expected - set(rules))}",
    )
    noncurrent = rules.get("expire-noncurrent-versions", {}).get("NoncurrentVersionExpiration", {})
    check(
        "lifecycle_noncurrent_days",
        noncurrent.get("NoncurrentDays") == 30,
        f"NoncurrentDays={noncurrent.get('NoncurrentDays')}",
    )
    abort = rules.get("abort-incomplete-multipart", {}).get("AbortIncompleteMultipartUpload", {})
    check(
        "lifecycle_abort_multipart_days",
        abort.get("DaysAfterInitiation") == 7,
        f"DaysAfterInitiation={abort.get('DaysAfterInitiation')}",
    )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    key = f"{PROBE_PREFIX}{stamp}.json"
    first = b'{"probe":"v1"}'
    second = b'{"probe":"v2"}'
    version_ids: list[str] = []
    try:
        v1 = client.put_object(Bucket=bucket, Key=key, Body=first)["VersionId"]
        version_ids.append(v1)
        v2 = client.put_object(Bucket=bucket, Key=key, Body=second)["VersionId"]
        version_ids.append(v2)
        check("versioning_creates_versions", v1 != v2, f"v1={_fingerprint(v1)} v2={_fingerprint(v2)}")

        restored = client.get_object(Bucket=bucket, Key=key, VersionId=v1)["Body"].read()
        check(
            "restore_previous_version",
            restored == first,
            f"sha256={_fingerprint(restored.decode(errors='replace'))} khớp bản v1",
        )
        latest = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        check("latest_version_is_v2", latest == second, "GET không VersionId trả bản mới nhất")
    finally:
        for version in version_ids:
            try:
                client.delete_object(Bucket=bucket, Key=key, VersionId=version)
            except ClientError as exc:  # pragma: no cover - dọn dẹp best effort
                checks.append(
                    {"name": "cleanup_probe", "ok": False, "detail": f"{type(exc).__name__}: {exc}"}
                )
        try:
            remaining = client.list_object_versions(Bucket=bucket, Prefix=key).get("Versions", [])
            check("probe_cleaned_up", not remaining, f"còn {len(remaining)} phiên bản thăm dò")
        except ClientError:
            pass
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["apply", "verify"])
    parser.add_argument("--bucket", default=os.environ.get("STORAGE_S3_BUCKET", ""))
    parser.add_argument("--backup-creds", action="store_true", help="dùng BACKUP_S3_* thay STORAGE_S3_*")
    parser.add_argument("--allow-production", action="store_true")
    args = parser.parse_args(argv)

    if not args.bucket:
        print("FAIL thiếu --bucket (hoặc STORAGE_S3_BUCKET)")
        return 2
    if os.environ.get("APP_ENV", "").lower() == "production" and not args.allow_production:
        print("FAIL APP_ENV=production: thêm --allow-production nếu thực sự muốn đổi bucket này")
        return 2

    client = _client(args.backup_creds)
    try:
        if args.action == "apply":
            result = apply_policy(client, args.bucket)
            print(f"PASS apply bucket={args.bucket} versioning={result['versioning']}")
            print(f"     lifecycle rules: {', '.join(result['rules'])}")
            return 0
        checks = verify_policy(client, args.bucket)
    except (BotoCoreError, ClientError) as exc:
        print(f"FAIL {type(exc).__name__}: {exc}")
        return 1

    failed = 0
    for item in checks:
        status = "PASS" if item["ok"] else "FAIL"
        failed += 0 if item["ok"] else 1
        print(f"{status} {item['name']}: {item['detail']}")
    print(f"Tổng: {len(checks) - failed} PASS / {failed} FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
