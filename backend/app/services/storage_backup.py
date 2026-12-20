"""Sao lưu và phục hồi object storage (báo cáo, transcript) có kiểm tra toàn vẹn.

Báo cáo không nằm trong PostgreSQL nên backup DB **không đủ**. Module này đọc mọi object
dưới `tenants/` qua đúng adapter storage (local hoặc S3), ghi ra thư mục đích kèm
`manifest.json` chứa SHA-256 từng object, và khi phục hồi thì kiểm tra lại hash trước khi
ghi đè — hỏng hoặc thiếu file phải báo lỗi, không được im lặng.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.services.storage import SAFE_KEY, StorageBackend, StorageError

logger = logging.getLogger("app.storage_backup")

MANIFEST_NAME = "manifest.json"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _target_path(root: Path, key: str) -> Path:
    if not SAFE_KEY.match(key) or ".." in key:
        raise StorageError("storage key không hợp lệ khi backup")
    path = (root / key).resolve()
    if not str(path).startswith(str(root.resolve())):
        raise StorageError("đường dẫn backup nằm ngoài thư mục đích")
    return path


async def backup_storage(
    backend: StorageBackend,
    dest: str | Path,
    *,
    prefix: str = "tenants/",
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Ghi toàn bộ object dưới `prefix` vào `dest`, trả manifest.

    Backup rỗng thường là cấu hình sai (trỏ nhầm `STORAGE_LOCAL_DIR`, thiếu credential S3)
    chứ không phải "storage đang trống": mặc định coi là lỗi để không ai yên tâm với bản
    backup không có gì.
    """
    root = Path(dest).resolve()
    root.mkdir(parents=True, exist_ok=True)

    keys = await backend.list(prefix)
    if not keys and not allow_empty:
        raise StorageError(
            f"không có object nào dưới '{prefix}' để backup — kiểm tra STORAGE_BACKEND/STORAGE_LOCAL_DIR "
            "hoặc dùng --allow-empty nếu storage thật sự trống"
        )
    objects: list[dict[str, Any]] = []
    for key in keys:
        data = await backend.read(key)
        path = _target_path(root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        objects.append({"key": key, "size": len(data), "sha256": _sha256(data)})

    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "prefix": prefix,
        "object_count": len(objects),
        "total_bytes": sum(item["size"] for item in objects),
        "objects": objects,
    }
    (root / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    logger.info("storage.backup", extra={"objects": len(objects), "dest": str(root)})
    return manifest


def load_manifest(src: str | Path) -> dict[str, Any]:
    path = Path(src).resolve() / MANIFEST_NAME
    if not path.is_file():
        raise StorageError(f"không tìm thấy {MANIFEST_NAME} trong thư mục backup")
    data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return data


async def verify_backup(src: str | Path) -> dict[str, Any]:
    """Kiểm tra file backup khớp manifest (hash + kích thước) mà không ghi vào storage."""
    root = Path(src).resolve()
    manifest = load_manifest(root)
    missing: list[str] = []
    corrupted: list[str] = []
    for item in manifest["objects"]:
        path = _target_path(root, item["key"])
        if not path.is_file():
            missing.append(item["key"])
            continue
        data = path.read_bytes()
        if len(data) != item["size"] or _sha256(data) != item["sha256"]:
            corrupted.append(item["key"])
    return {
        "object_count": manifest["object_count"],
        "missing": missing,
        "corrupted": corrupted,
        "ok": not missing and not corrupted,
    }


async def verify_restored_tree(src: str | Path) -> dict[str, Any]:
    """Kiểm tra toàn vẹn **sau khi phục hồi**: không chỉ hash từng object mà cả tính đầy đủ.

    `verify_backup` trả lời "object trong manifest có khớp không"; hàm này trả lời thêm
    "bản phục hồi có đúng là bản backup đó không": manifest tự nhất quán (object_count,
    total_bytes), không thiếu/hỏng/thừa file, tổng byte trên đĩa khớp manifest. File thừa
    bị coi là lỗi vì nó che giấu việc tải nhầm bản hoặc lẫn dữ liệu của bản khác.
    """
    root = Path(src).resolve()
    manifest = load_manifest(root)
    declared: dict[str, dict[str, Any]] = {item["key"]: item for item in manifest["objects"]}
    missing: list[str] = []
    corrupted: list[str] = []
    for key, item in declared.items():
        path = _target_path(root, key)
        if not path.is_file():
            missing.append(key)
            continue
        data = path.read_bytes()
        if len(data) != item["size"] or _sha256(data) != item["sha256"]:
            corrupted.append(key)

    on_disk = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != MANIFEST_NAME
    }
    unexpected = sorted(on_disk - set(declared))

    declared_bytes = sum(int(item["size"]) for item in declared.values())
    # Không tính manifest: manifest không tự khai báo chính nó.
    actual_bytes = sum((root / key).stat().st_size for key in on_disk)
    manifest_consistent = (
        int(manifest["object_count"]) == len(declared) and int(manifest["total_bytes"]) == declared_bytes
    )
    ok = (
        manifest_consistent
        and not missing
        and not corrupted
        and not unexpected
        and actual_bytes == declared_bytes
    )
    report = {
        "ok": ok,
        "object_count": len(declared),
        "declared_bytes": declared_bytes,
        "actual_bytes": actual_bytes,
        "missing": missing,
        "corrupted": corrupted,
        "unexpected": unexpected,
        "manifest_consistent": manifest_consistent,
    }
    logger.info(
        "storage.restore_verify",
        extra={
            "ok": ok,
            "objects": len(declared),
            "missing": len(missing),
            "corrupted": len(corrupted),
            "unexpected": len(unexpected),
        },
    )
    return report


async def restore_storage(
    backend: StorageBackend, src: str | Path, *, verify_only: bool = False
) -> dict[str, Any]:
    """Phục hồi object từ backup; mặc định kiểm tra toàn vẹn trước khi ghi."""
    root = Path(src).resolve()
    report = await verify_backup(root)
    if not report["ok"]:
        raise StorageError(
            f"backup không toàn vẹn: thiếu {len(report['missing'])}, hỏng {len(report['corrupted'])}"
        )
    if verify_only:
        return report

    manifest = load_manifest(root)
    restored = 0
    for item in manifest["objects"]:
        data = _target_path(root, item["key"]).read_bytes()
        await backend.save(item["key"], data)
        restored += 1
    logger.info("storage.restore", extra={"objects": restored, "src": str(root)})
    return {**report, "restored": restored}
