"""Chặn commit làm hỏng workflow CI: YAML sai khiến GitHub tạo run không có job nào."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflow_parses_and_has_jobs(path: Path) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} không phải mapping"
    assert data.get("jobs"), f"{path.name} không khai báo job nào"
    for name, job in data["jobs"].items():
        steps = job.get("steps")
        assert steps, f"{path.name}:{name} không có step"
        for step in steps:
            assert "uses" in step or "run" in step, f"{path.name}:{name} có step rỗng: {step}"


def test_lock_verification_is_deterministic() -> None:
    data = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    steps = data["jobs"]["backend"]["steps"]
    step = next(s for s in steps if s.get("name") == "Verify lock files are in sync")
    assert step["env"]["LOCK_CUTOFF"], "thiếu LOCK_CUTOFF: bước diff sẽ đỏ mỗi lần PyPI ra bản vá"
    assert "--exclude-newer" in step["run"]
    assert "--upgrade" in step["run"], "thiếu --upgrade thì uv giữ pin cũ và không phát hiện lệch"
