"""Storage Adapter: local ở Phase 1, đổi sang S3/Cloud khi triển khai SaaS.

Mọi nơi lưu file (transcript, report export) chỉ gọi interface này, không tự mở file.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings

SAFE_KEY = re.compile(r"^[A-Za-z0-9._/-]+$")

_HEALTH_CACHE: dict[str, tuple[float, bool, str]] = {}


class StorageError(Exception):
    pass


class StorageBackend(Protocol):
    async def save(self, key: str, data: bytes, *, content_type: str | None = None) -> str: ...
    async def read(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def exists(self, key: str) -> bool: ...
    async def list(self, prefix: str = "tenants/") -> list[str]: ...
    async def healthcheck(self) -> None: ...


def tenant_key(tenant_id: uuid.UUID, *parts: str) -> str:
    clean = [part.strip("/") for part in parts if part]
    key = "/".join(["tenants", str(tenant_id), *clean])
    if not SAFE_KEY.match(key) or ".." in key:
        raise StorageError("storage key không hợp lệ")
    return key


class LocalStorageBackend:
    """Lưu trên đĩa cục bộ, chống path traversal."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not SAFE_KEY.match(key) or ".." in key:
            raise StorageError("storage key không hợp lệ")
        path = (self.root / key).resolve()
        if not str(path).startswith(str(self.root) + os.sep):
            raise StorageError("storage key nằm ngoài thư mục cho phép")
        return path

    async def save(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)

        await asyncio.to_thread(_write)
        return key

    async def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise StorageError("không tìm thấy file")
        return await asyncio.to_thread(path.read_bytes)

    async def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            await asyncio.to_thread(path.unlink)

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    async def healthcheck(self) -> None:
        """Thư mục gốc phải tồn tại và ghi được — nếu không, báo cáo sẽ mất khi worker ghi."""

        def _check() -> None:
            try:
                self.root.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise StorageError(f"không tạo được thư mục storage {self.root}: {exc}") from exc
            if not os.access(self.root, os.W_OK):
                raise StorageError(f"thư mục storage không ghi được: {self.root}")

        await asyncio.to_thread(_check)

    async def list(self, prefix: str = "tenants/") -> list[str]:
        if not SAFE_KEY.match(prefix) or ".." in prefix:
            raise StorageError("storage prefix không hợp lệ")

        def _walk() -> list[str]:
            base = self.root / prefix
            if not base.exists():
                return []
            return sorted(
                str(path.relative_to(self.root)).replace(os.sep, "/")
                for path in base.rglob("*")
                if path.is_file()
            )

        return await asyncio.to_thread(_walk)


class S3StorageBackend:
    """S3/MinIO/R2: khoá luôn nằm dưới `tenants/`, có mã hoá khi lưu và lỗi rõ ràng.

    `exists()` chỉ trả `False` khi object thật sự không tồn tại; lỗi cấu hình/quyền phải
    nổi lên `StorageError` để không biến sự cố hạ tầng thành "báo cáo không tồn tại".
    """

    def __init__(self, settings: Settings) -> None:
        if not settings.STORAGE_S3_BUCKET.strip():
            raise StorageError("STORAGE_S3_BUCKET chưa cấu hình")
        self.settings = settings
        self.bucket = settings.STORAGE_S3_BUCKET.strip()
        self._client_instance: Any = None

    def _client(self) -> Any:
        if self._client_instance is not None:
            return self._client_instance
        try:
            import boto3
            from botocore.config import Config as BotoConfig
        except ImportError as exc:
            raise StorageError("Cần cài boto3 để dùng STORAGE_BACKEND=s3") from exc

        settings = self.settings
        timeout = settings.STORAGE_S3_TIMEOUT_SECONDS
        kwargs: dict[str, Any] = {
            "region_name": settings.STORAGE_S3_REGION or None,
            "endpoint_url": settings.STORAGE_S3_ENDPOINT or None,
            "config": BotoConfig(
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=timeout,
                read_timeout=timeout,
                signature_version="s3v4",
            ),
        }
        if settings.STORAGE_S3_ACCESS_KEY and settings.STORAGE_S3_SECRET_KEY:
            kwargs["aws_access_key_id"] = settings.STORAGE_S3_ACCESS_KEY
            kwargs["aws_secret_access_key"] = settings.STORAGE_S3_SECRET_KEY
        self._client_instance = boto3.client("s3", **kwargs)
        return self._client_instance

    @staticmethod
    def _check_key(key: str) -> str:
        if not SAFE_KEY.match(key) or ".." in key or not key.startswith("tenants/"):
            raise StorageError("storage key S3 phải nằm dưới tenants/")
        return key

    async def save(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        key = self._check_key(key)
        client = self._client()
        extra: dict[str, Any] = {"ContentType": content_type} if content_type else {}
        if self.settings.STORAGE_S3_SSE:
            extra["ServerSideEncryption"] = self.settings.STORAGE_S3_SSE
        try:
            await asyncio.to_thread(client.put_object, Bucket=self.bucket, Key=key, Body=data, **extra)
        except Exception as exc:  # noqa: BLE001 - chuẩn hoá lỗi hạ tầng thành StorageError
            if _error_code(exc) == "NoSuchBucket":
                raise StorageError(
                    f"bucket '{self.bucket}' chưa tồn tại — tạo bucket hoặc kiểm tra STORAGE_S3_BUCKET"
                ) from exc
            raise StorageError(f"không ghi được object S3: {exc}") from exc
        return key

    async def read(self, key: str) -> bytes:
        key = self._check_key(key)
        client = self._client()
        try:
            response = await asyncio.to_thread(client.get_object, Bucket=self.bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404", "NotFound"}:
                raise StorageError("không tìm thấy file") from exc
            raise StorageError(f"không đọc được object S3: {exc}") from exc
        body: bytes = response["Body"].read()
        return body

    async def delete(self, key: str) -> None:
        key = self._check_key(key)
        client = self._client()
        try:
            await asyncio.to_thread(client.delete_object, Bucket=self.bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            raise StorageError(f"không xoá được object S3: {exc}") from exc

    async def exists(self, key: str) -> bool:
        key = self._check_key(key)
        client = self._client()
        try:
            await asyncio.to_thread(client.head_object, Bucket=self.bucket, Key=key)
            return True
        except Exception as exc:  # noqa: BLE001
            status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if status == 404 or code in {"NoSuchKey", "404", "NotFound"}:
                return False
            raise StorageError(f"không kiểm tra được object S3: {exc}") from exc

    async def healthcheck(self) -> None:
        """`head_bucket`: phân biệt rõ bucket thiếu / thiếu quyền / không kết nối được."""
        client = self._client()
        try:
            await asyncio.to_thread(client.head_bucket, Bucket=self.bucket)
        except Exception as exc:  # noqa: BLE001
            code = _error_code(exc)
            status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in {"NoSuchBucket", "404", "NotFound"} or status == 404:
                raise StorageError(
                    f"bucket '{self.bucket}' chưa tồn tại — tạo bucket hoặc kiểm tra STORAGE_S3_BUCKET"
                ) from exc
            denied = {"403", "AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch"}
            if code in denied or status == 403:
                raise StorageError(
                    f"không có quyền truy cập bucket '{self.bucket}': {code or status}"
                ) from exc
            raise StorageError(f"không kiểm tra được bucket '{self.bucket}': {exc}") from exc

    async def list(self, prefix: str = "tenants/") -> list[str]:
        if not prefix.startswith("tenants/"):
            raise StorageError("storage prefix S3 phải nằm dưới tenants/")
        client = self._client()

        def _collect() -> list[str]:
            keys: list[str] = []
            paginator = client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                keys.extend(item["Key"] for item in page.get("Contents", []))
            return sorted(keys)

        try:
            return await asyncio.to_thread(_collect)
        except Exception as exc:  # noqa: BLE001
            raise StorageError(f"không liệt kê được object S3: {exc}") from exc


def _error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None) or {}
    return str(response.get("Error", {}).get("Code", ""))


def storage_cache_key(settings: Settings) -> str:
    if settings.STORAGE_BACKEND.lower() == "s3":
        return f"s3:{settings.STORAGE_S3_BUCKET}:{settings.STORAGE_S3_ENDPOINT}"
    return f"local:{Path(settings.STORAGE_LOCAL_DIR).resolve()}"


async def storage_health(
    settings: Settings, *, use_cache: bool = True, now: float | None = None
) -> tuple[bool, str]:
    """Kiểm tra storage thật (bucket/thư mục) cho readiness, có cache ngắn.

    Gọi S3 mỗi request probe sẽ tốn tiền và chậm, nên cache `STORAGE_HEALTH_CACHE_SECONDS`.
    Lỗi luôn trả lý do cụ thể để người vận hành biết phải sửa gì.
    """
    key = storage_cache_key(settings)
    moment = time.monotonic() if now is None else now
    ttl = settings.STORAGE_HEALTH_CACHE_SECONDS
    cached = _HEALTH_CACHE.get(key)
    if use_cache and cached is not None and ttl > 0 and moment - cached[0] < ttl:
        return cached[1], cached[2]
    result: tuple[bool, str]
    try:
        backend = get_storage(settings)
        await backend.healthcheck()
        result = (True, "")
    except StorageError as exc:
        result = (False, str(exc))
    except Exception as exc:  # noqa: BLE001 - probe không được làm sập readiness
        result = (False, f"storage không khả dụng: {exc}")
    _HEALTH_CACHE[key] = (moment, result[0], result[1])
    return result


def reset_storage_health_cache() -> None:
    _HEALTH_CACHE.clear()


def get_storage(settings: Settings) -> StorageBackend:
    backend = settings.STORAGE_BACKEND.lower()
    if backend == "local":
        return LocalStorageBackend(settings.STORAGE_LOCAL_DIR)
    if backend == "s3":
        return S3StorageBackend(settings)
    raise StorageError(f"STORAGE_BACKEND không hỗ trợ: {settings.STORAGE_BACKEND}")
