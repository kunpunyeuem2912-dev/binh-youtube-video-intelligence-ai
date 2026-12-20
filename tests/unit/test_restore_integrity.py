"""Kiểm tra toàn vẹn sau restore: hash, kích thước, file thừa, manifest tự nhất quán.

Không mock: ghi file thật + manifest thật rồi để `verify_restored_tree` đọc lại từ đĩa.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from app.services.storage_backup import MANIFEST_NAME, verify_restored_tree

pytestmark = pytest.mark.asyncio

TENANT = "tenants/11111111-1111-1111-1111-111111111111/reports"


def _write_backup(root: Path, contents: dict[str, bytes]) -> dict[str, object]:
    objects = []
    for key, data in contents.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        objects.append({"key": key, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "created_at": "2026-12-20T00:00:00+00:00",
        "prefix": "tenants/",
        "object_count": len(objects),
        "total_bytes": sum(int(item["size"]) for item in objects),
        "objects": objects,
    }
    (root / MANIFEST_NAME).write_text(json.dumps(manifest), "utf-8")
    return manifest


@pytest.fixture
def backup_dir(tmp_path: Path) -> Path:
    root = tmp_path / "restored"
    root.mkdir()
    _write_backup(
        root,
        {
            f"{TENANT}/a.md": b"# bao cao a\n",
            f"{TENANT}/b.md": b"# bao cao b\n",
        },
    )
    return root


async def test_ok_when_tree_matches_manifest(backup_dir: Path):
    report = await verify_restored_tree(backup_dir)

    assert report["ok"] is True
    assert report["object_count"] == 2
    assert report["declared_bytes"] == report["actual_bytes"]
    assert report["missing"] == [] and report["corrupted"] == [] and report["unexpected"] == []
    assert report["manifest_consistent"] is True


async def test_detects_missing_object(backup_dir: Path):
    (backup_dir / TENANT / "a.md").unlink()

    report = await verify_restored_tree(backup_dir)

    assert report["ok"] is False
    assert report["missing"] == [f"{TENANT}/a.md"]


async def test_detects_corrupted_object(backup_dir: Path):
    (backup_dir / TENANT / "b.md").write_bytes(b"# noi dung bi sua")

    report = await verify_restored_tree(backup_dir)

    assert report["ok"] is False
    assert report["corrupted"] == [f"{TENANT}/b.md"]
    assert report["actual_bytes"] != report["declared_bytes"]


async def test_detects_unexpected_extra_file(backup_dir: Path):
    extra = backup_dir / TENANT / "c.md"
    extra.write_bytes(b"# file la\n")

    report = await verify_restored_tree(backup_dir)

    assert report["ok"] is False
    assert report["unexpected"] == [f"{TENANT}/c.md"]


async def test_detects_inconsistent_manifest(backup_dir: Path):
    manifest_path = backup_dir / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["total_bytes"] = int(manifest["total_bytes"]) + 1
    manifest_path.write_text(json.dumps(manifest), "utf-8")

    report = await verify_restored_tree(backup_dir)

    assert report["ok"] is False
    assert report["manifest_consistent"] is False
    # File vẫn khớp từng object; cái sai là manifest tự khai báo tổng byte không đúng.
    assert report["declared_bytes"] == report["actual_bytes"]
