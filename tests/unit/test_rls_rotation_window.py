"""Cửa sổ bảo trì cho xoay khoá: parser và quyết định chặn.

Kiểm bằng thời điểm cụ thể (không phụ thuộc đồng hồ máy chạy test).
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "rls_rotate.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("rls_rotate_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["rls_rotate_tool"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


tool = _load_tool()
MONDAY_0230 = datetime(2026, 12, 21, 2, 30, tzinfo=UTC)  # thứ Hai


def test_empty_spec_always_allows():
    inside, description = tool.window_open("", MONDAY_0230)
    assert inside is True
    assert "không đặt" in description


def test_daily_window_inside():
    inside, description = tool.window_open("daily 02:00-04:00", MONDAY_0230)
    assert inside is True
    assert "trong" in description


def test_daily_window_outside():
    inside, _ = tool.window_open("daily 02:00-04:00", MONDAY_0230.replace(hour=5))
    assert inside is False


def test_window_over_midnight_matches_after_midnight():
    inside, _ = tool.window_open("daily 23:00-01:00", datetime(2026, 12, 21, 0, 30, tzinfo=UTC))
    assert inside is True


def test_window_over_midnight_matches_before_midnight():
    inside, _ = tool.window_open("daily 23:00-01:00", datetime(2026, 12, 21, 23, 30, tzinfo=UTC))
    assert inside is True


def test_window_over_midnight_rejects_midday():
    inside, _ = tool.window_open("daily 23:00-01:00", datetime(2026, 12, 21, 12, 0, tzinfo=UTC))
    assert inside is False


def test_named_day_matches():
    inside, _ = tool.window_open("Mon 02:00-04:00", MONDAY_0230)
    assert inside is True


def test_named_day_mismatch_blocks():
    inside, description = tool.window_open("Sun 02:00-04:00", MONDAY_0230)
    assert inside is False
    assert "sun" in description.lower()


def test_invalid_spec_fails_loudly():
    with pytest.raises(SystemExit):
        tool.window_open("cuoi tuan", MONDAY_0230)


def test_fingerprint_is_stable_and_short():
    first = tool.fingerprint("khoa-bi-mat")
    assert first == tool.fingerprint("khoa-bi-mat")
    assert first != tool.fingerprint("khoa-khac")
    assert len(first) == 12
