"""Storage Adapter: local ở Phase 1, đổi sang S3/Cloud khi triển khai SaaS.

Mọi nơi lưu file (transcript, report export) chỉ gọi interface này, không tự mở file.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings

SAFE_KEY = re.compile(r"^[A-Za-z0-9._/-]+$")


class StorageError(Exception):
    pass


class StorageBackend(Protocol):
    async def save(self, key: str, data: bytes, *, content_type: str | None = None) -> str: ...
    async def read(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def exists(self, key: str) -> bool: ...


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


class S3StorageBackend:
    """Placeholder cho Cloud Storage (S3/R2/MinIO) — bật khi triển khai SaaS thật."""

    def __init__(self, settings: Settings) -> None:
        if not settings.STORAGE_S3_BUCKET:
            raise StorageError("STORAGE_S3_BUCKET chưa cấu hình")
        self.settings = settings

    def _client(self) -> Any:
        try:
            import boto3
        except ImportError as exc:
            raise StorageError("Cần cài boto3 để dùng STORAGE_BACKEND=s3 (pip install boto3)") from exc
        return boto3.client(
            "s3",
            region_name=self.settings.STORAGE_S3_REGION or None,
            endpoint_url=self.settings.STORAGE_S3_ENDPOINT or None,
        )

    async def save(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        client = self._client()
        extra = {"ContentType": content_type} if content_type else {}
        await asyncio.to_thread(
            client.put_object, Bucket=self.settings.STORAGE_S3_BUCKET, Key=key, Body=data, **extra
        )
        return key

    async def read(self, key: str) -> bytes:
        client = self._client()
        response = await asyncio.to_thread(client.get_object, Bucket=self.settings.STORAGE_S3_BUCKET, Key=key)
        body: bytes = response["Body"].read()
        return body

    async def delete(self, key: str) -> None:
        client = self._client()
        await asyncio.to_thread(client.delete_object, Bucket=self.settings.STORAGE_S3_BUCKET, Key=key)

    async def exists(self, key: str) -> bool:
        client = self._client()
        try:
            await asyncio.to_thread(client.head_object, Bucket=self.settings.STORAGE_S3_BUCKET, Key=key)
            return True
        except Exception:  # noqa: BLE001 - boto3 là optional dependency
            return False


def get_storage(settings: Settings) -> StorageBackend:
    backend = settings.STORAGE_BACKEND.lower()
    if backend == "local":
        return LocalStorageBackend(settings.STORAGE_LOCAL_DIR)
    if backend == "s3":
        return S3StorageBackend(settings)
    raise StorageError(f"STORAGE_BACKEND không hỗ trợ: {settings.STORAGE_BACKEND}")
