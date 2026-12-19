"""Đích backup ngoài máy chính: thư mục đĩa (kể cả mount NFS) hoặc bucket S3 khác.

Báo cáo nằm trong object storage; nếu chỉ backup vào chính máy đang chạy thì mất máy là mất
backup. Module này đẩy bản backup ra ngoài (`BACKUP_DESTINATION`) và dọn bản cũ theo
`BACKUP_RETENTION_DAYS`.
"""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.services.storage import StorageError

RUN_PREFIX = "byvia-"
RUN_TIME_FORMAT = "%Y%m%dT%H%M%SZ"


@dataclass(frozen=True)
class BackupDestination:
    kind: str  # "file" | "s3"
    path: Path | None = None
    bucket: str = ""
    prefix: str = ""


def parse_destination(raw: str) -> BackupDestination:
    value = raw.strip()
    if not value:
        raise StorageError("BACKUP_DESTINATION rỗng")
    if value.lower().startswith("s3://"):
        rest = value[5:]
        bucket, _, prefix = rest.partition("/")
        if not bucket:
            raise StorageError("BACKUP_DESTINATION dạng s3:// phải có tên bucket")
        return BackupDestination(kind="s3", bucket=bucket, prefix=prefix.strip("/"))
    path = value[7:] if value.lower().startswith("file://") else value
    return BackupDestination(kind="file", path=Path(path).expanduser().resolve())


def run_name(moment: datetime) -> str:
    return f"{RUN_PREFIX}{moment.astimezone(UTC).strftime(RUN_TIME_FORMAT)}"


def run_moment(name: str) -> datetime | None:
    if not name.startswith(RUN_PREFIX):
        return None
    try:
        return datetime.strptime(name[len(RUN_PREFIX) :], RUN_TIME_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def _s3_client(settings: Any) -> Any:
    try:
        import boto3
        from botocore.config import Config as BotoConfig
    except ImportError as exc:  # pragma: no cover - chỉ xảy ra khi thiếu phụ thuộc
        raise StorageError("Cần cài boto3 để backup lên S3") from exc
    kwargs: dict[str, Any] = {
        "region_name": settings.BACKUP_S3_REGION or None,
        "endpoint_url": settings.BACKUP_S3_ENDPOINT or None,
        "config": BotoConfig(
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=settings.STORAGE_S3_TIMEOUT_SECONDS,
            read_timeout=settings.STORAGE_S3_TIMEOUT_SECONDS,
            signature_version="s3v4",
        ),
    }
    if settings.BACKUP_S3_ACCESS_KEY and settings.BACKUP_S3_SECRET_KEY:
        kwargs["aws_access_key_id"] = settings.BACKUP_S3_ACCESS_KEY
        kwargs["aws_secret_access_key"] = settings.BACKUP_S3_SECRET_KEY
    return boto3.client("s3", **kwargs)


def _object_key(prefix: str, name: str, relative: str) -> str:
    parts = [part for part in (prefix, name, relative) if part]
    return "/".join(parts)


async def push_backup(settings: Any, destination: BackupDestination, run_dir: Path) -> dict[str, Any]:
    """Đẩy toàn bộ `run_dir` sang đích ngoài; trả số file + vị trí thực tế."""
    files = sorted(path for path in run_dir.rglob("*") if path.is_file())
    if not files:
        raise StorageError(f"thư mục backup {run_dir} không có file nào để đẩy đi")

    if destination.kind == "file":
        assert destination.path is not None
        target = destination.path / run_dir.name

        def _copy() -> None:
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(run_dir, target)

        try:
            await asyncio.to_thread(_copy)
        except OSError as exc:
            raise StorageError(f"không ghi được backup ra {target}: {exc}") from exc
        return {"kind": "file", "location": str(target), "files": len(files)}

    client = _s3_client(settings)

    def _upload() -> None:
        for path in files:
            relative = str(path.relative_to(run_dir)).replace("\\", "/")
            extra: dict[str, Any] = {}
            if settings.BACKUP_S3_SSE:
                extra["ServerSideEncryption"] = settings.BACKUP_S3_SSE
            client.put_object(
                Bucket=destination.bucket,
                Key=_object_key(destination.prefix, run_dir.name, relative),
                Body=path.read_bytes(),
                **extra,
            )

    try:
        await asyncio.to_thread(_upload)
    except Exception as exc:  # noqa: BLE001 - chuẩn hoá lỗi hạ tầng
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        if code == "NoSuchBucket":
            raise StorageError(
                f"bucket backup '{destination.bucket}' chưa tồn tại — "
                "tạo bucket hoặc kiểm tra BACKUP_DESTINATION"
            ) from exc
        raise StorageError(f"không đẩy được backup lên S3: {exc}") from exc
    return {
        "kind": "s3",
        "location": f"s3://{destination.bucket}/{destination.prefix}".rstrip("/"),
        "files": len(files),
    }


async def prune_destination(
    settings: Any,
    destination: BackupDestination,
    *,
    keep_days: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Xoá bản backup cũ hơn `keep_days`; chỉ xoá thư mục/object tên `byvia-<timestamp>`."""
    if keep_days < 1:
        raise StorageError("BACKUP_RETENTION_DAYS phải >= 1")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=keep_days)

    if destination.kind == "file":
        assert destination.path is not None
        root = destination.path
        if not root.is_dir():
            return {"removed_runs": [], "kept_runs": []}

        def _prune() -> tuple[list[str], list[str]]:
            removed: list[str] = []
            kept: list[str] = []
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or run_moment(entry.name) is None:
                    continue
                moment = run_moment(entry.name)
                if moment is not None and moment < cutoff:
                    shutil.rmtree(entry)
                    removed.append(entry.name)
                else:
                    kept.append(entry.name)
            return removed, kept

        removed, kept = await asyncio.to_thread(_prune)
        return {"removed_runs": removed, "kept_runs": kept}

    client = _s3_client(settings)
    prefix = f"{destination.prefix}/" if destination.prefix else ""

    def _prune_s3() -> tuple[list[str], list[str]]:
        paginator = client.get_paginator("list_objects_v2")
        per_run: dict[str, list[str]] = {}
        for page in paginator.paginate(Bucket=destination.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                relative = item["Key"][len(prefix) :]
                name = relative.split("/", 1)[0]
                if run_moment(name) is None:
                    continue
                per_run.setdefault(name, []).append(item["Key"])
        removed: list[str] = []
        kept: list[str] = []
        for name, keys in per_run.items():
            moment = run_moment(name)
            if moment is not None and moment < cutoff:
                for start in range(0, len(keys), 1000):
                    client.delete_objects(
                        Bucket=destination.bucket,
                        Delete={"Objects": [{"Key": key} for key in keys[start : start + 1000]]},
                    )
                removed.append(name)
            else:
                kept.append(name)
        return sorted(removed), sorted(kept)

    try:
        removed, kept = await asyncio.to_thread(_prune_s3)
    except Exception as exc:  # noqa: BLE001
        raise StorageError(f"không dọn được backup cũ trên S3: {exc}") from exc
    return {"removed_runs": removed, "kept_runs": kept}


async def list_runs(settings: Any, destination: BackupDestination) -> list[str]:
    """Tên các bản backup hiện có ở đích, mới nhất trước (chỉ tên dạng `byvia-<timestamp>`)."""
    if destination.kind == "file":
        assert destination.path is not None
        root = destination.path
        if not root.is_dir():
            return []

        def _list() -> list[str]:
            return sorted(
                (entry.name for entry in root.iterdir() if entry.is_dir() and run_moment(entry.name)),
                reverse=True,
            )

        return await asyncio.to_thread(_list)

    client = _s3_client(settings)
    prefix = f"{destination.prefix}/" if destination.prefix else ""

    def _list_s3() -> list[str]:
        names: set[str] = set()
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=destination.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                name = item["Key"][len(prefix) :].split("/", 1)[0]
                if run_moment(name) is not None:
                    names.add(name)
        return sorted(names, reverse=True)

    try:
        return await asyncio.to_thread(_list_s3)
    except Exception as exc:  # noqa: BLE001 - chuẩn hoá lỗi hạ tầng
        raise StorageError(f"không liệt kê được backup trên S3: {exc}") from exc


async def download_run(
    settings: Any, destination: BackupDestination, name: str, target_dir: Path
) -> dict[str, Any]:
    """Tải một bản backup về `target_dir` để kiểm tra/phục hồi (không ghi vào storage chính)."""
    if run_moment(name) is None:
        raise StorageError(f"tên bản backup không hợp lệ: {name}")
    root = Path(target_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    if destination.kind == "file":
        assert destination.path is not None
        source = destination.path / name
        if not source.is_dir():
            raise StorageError(f"không thấy bản backup {name} ở {destination.path}")

        def _copy() -> int:
            shutil.copytree(source, root, dirs_exist_ok=True)
            return sum(1 for path in root.rglob("*") if path.is_file())

        files = await asyncio.to_thread(_copy)
        return {"files": files, "location": str(root)}

    client = _s3_client(settings)
    # Prefix phải có "/" cuối: thiếu nó thì key "byvia-...Zextra/..." cũng khớp và
    # relative path bắt đầu bằng "/" (ghi ra ngoài thư mục đích).
    prefix = _object_key(destination.prefix, name, "") + "/"

    def _download() -> int:
        count = 0
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=destination.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                relative = item["Key"][len(prefix) :]
                if not relative or relative.startswith("/") or ".." in relative.split("/"):
                    raise StorageError(f"key không an toàn trong bản backup {name}: {item['Key']}")
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                body = client.get_object(Bucket=destination.bucket, Key=item["Key"])["Body"].read()
                target.write_bytes(body)
                count += 1
        return count

    try:
        files = await asyncio.to_thread(_download)
    except Exception as exc:  # noqa: BLE001
        raise StorageError(f"không tải được bản backup {name}: {exc}") from exc
    if not files:
        raise StorageError(f"bản backup {name} không có object nào trên S3")
    return {"files": files, "location": str(root)}


__all__ = [
    "BackupDestination",
    "download_run",
    "list_runs",
    "parse_destination",
    "prune_destination",
    "push_backup",
    "run_moment",
    "run_name",
]
