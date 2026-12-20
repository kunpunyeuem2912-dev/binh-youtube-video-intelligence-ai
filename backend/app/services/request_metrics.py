"""Metrics HTTP ghi trong tiến trình (counter + histogram độ trễ).

Số liệu phải cộng dồn theo thời gian nên không thể tính từ database như các metric vận hành khác:
mỗi request được ghi vào registry trong bộ nhớ, `/metrics` đọc snapshot khi Prometheus scrape.

Ràng buộc đã xử lý:

- Nhãn `route` lấy từ template của router (`/api/v1/analyses/{analysis_id}`), không lấy URL thật,
  để không nổ cardinality theo từng id.
- Số series bị chặn ở `MAX_SERIES`; series vượt ngưỡng gộp vào `route="__other__"` và đếm ở
  `overflow_series()` để biết đã chạm trần.
- Registry chỉ đúng trong **một** tiến trình. API chạy một uvicorn worker (xem `Dockerfile`);
  nếu tăng `--workers`, mỗi worker có counter riêng và Prometheus chỉ thấy worker được scrape.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from threading import Lock

BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
MAX_SERIES = 400
OTHER_ROUTE = "__other__"
KNOWN_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})

_lock = Lock()
_requests: Counter[tuple[str, str, str]] = Counter()
_durations: dict[tuple[str, str], list[int]] = {}
_duration_sums: dict[tuple[str, str], float] = {}
_duration_counts: Counter[tuple[str, str]] = Counter()
_series: set[tuple[str, str]] = set()
_in_flight = 0
_overflow = 0


@dataclass(frozen=True)
class RequestSeries:
    method: str
    route: str
    status: str
    count: int


@dataclass(frozen=True)
class DurationSeries:
    method: str
    route: str
    buckets: tuple[int, ...]
    total: int
    sum_seconds: float


def reset() -> None:
    """Xoá registry (dùng cho test)."""
    global _in_flight, _overflow
    with _lock:
        _requests.clear()
        _durations.clear()
        _duration_sums.clear()
        _duration_counts.clear()
        _series.clear()
        _in_flight = 0
        _overflow = 0


def _labels(method: str, route: str) -> tuple[str, str]:
    global _overflow
    method = method.upper()
    if method not in KNOWN_METHODS:
        method = "OTHER"
    route = route or "unmatched"
    key = (method, route)
    if key not in _series:
        if len(_series) >= MAX_SERIES:
            _overflow += 1
            return method, OTHER_ROUTE
        _series.add(key)
    return method, route


def observe(method: str, route: str, status_code: int, seconds: float) -> None:
    """Ghi một request đã hoàn tất."""
    with _lock:
        method, route = _labels(method, route)
        _requests[(method, route, str(status_code))] += 1
        key = (method, route)
        counts = _durations.get(key)
        if counts is None:
            counts = [0] * len(BUCKETS)
            _durations[key] = counts
        # Chỉ tăng bucket nhỏ nhất chứa giá trị; `snapshot()` cộng dồn khi render.
        for index, bound in enumerate(BUCKETS):
            if seconds <= bound:
                counts[index] += 1
                break
        _duration_sums[key] = _duration_sums.get(key, 0.0) + seconds
        _duration_counts[key] += 1


def inc_in_flight() -> None:
    global _in_flight
    with _lock:
        _in_flight += 1


def dec_in_flight() -> None:
    global _in_flight
    with _lock:
        if _in_flight > 0:
            _in_flight -= 1


def in_flight() -> int:
    with _lock:
        return _in_flight


def overflow_series() -> int:
    with _lock:
        return _overflow


def snapshot() -> tuple[list[RequestSeries], list[DurationSeries]]:
    """Sao chép số liệu hiện tại; bucket trả về đã cộng dồn (cumulative) theo chuẩn Prometheus."""
    with _lock:
        requests = [
            RequestSeries(method=method, route=route, status=status, count=count)
            for (method, route, status), count in sorted(_requests.items())
        ]
        durations: list[DurationSeries] = []
        for (method, route), counts in sorted(_durations.items()):
            cumulative: list[int] = []
            running = 0
            for value in counts:
                running += value
                cumulative.append(running)
            # `total` là tổng mọi quan sát (kể cả vượt bucket lớn nhất) để `_count` = bucket `+Inf`.
            durations.append(
                DurationSeries(
                    method=method,
                    route=route,
                    buckets=tuple(cumulative),
                    total=int(_duration_counts[(method, route)]),
                    sum_seconds=_duration_sums.get((method, route), 0.0),
                )
            )
        return requests, durations


__all__ = [
    "BUCKETS",
    "DurationSeries",
    "RequestSeries",
    "dec_in_flight",
    "in_flight",
    "inc_in_flight",
    "observe",
    "overflow_series",
    "reset",
    "snapshot",
]
