"""Registry metrics HTTP trong tiến trình: counter, histogram cộng dồn, chặn cardinality."""

from __future__ import annotations

import pytest
from app.services import request_metrics


@pytest.fixture(autouse=True)
def _clean() -> None:
    request_metrics.reset()


def test_counter_groups_by_method_route_status() -> None:
    request_metrics.observe("GET", "/api/v1/analyses/{analysis_id}", 200, 0.02)
    request_metrics.observe("GET", "/api/v1/analyses/{analysis_id}", 200, 0.03)
    request_metrics.observe("GET", "/api/v1/analyses/{analysis_id}", 404, 0.01)

    requests, _ = request_metrics.snapshot()
    by_status = {(item.status): item.count for item in requests}
    assert by_status == {"200": 2, "404": 1}


def test_unknown_method_is_normalized() -> None:
    request_metrics.observe("TRACE", "/x", 405, 0.001)

    requests, _ = request_metrics.snapshot()
    assert requests[0].method == "OTHER"


def test_empty_route_becomes_unmatched() -> None:
    request_metrics.observe("GET", "", 404, 0.001)

    requests, _ = request_metrics.snapshot()
    assert requests[0].route == "unmatched"


def test_histogram_buckets_are_cumulative_and_include_all_observations() -> None:
    request_metrics.observe("GET", "/api/v1/health", 200, 0.003)
    request_metrics.observe("GET", "/api/v1/health", 200, 0.08)
    request_metrics.observe("GET", "/api/v1/health", 200, 30.0)

    _, durations = request_metrics.snapshot()
    series = durations[0]
    assert series.total == 3
    # 0.003 nằm trong mọi bucket >= 0.005
    assert series.buckets[0] == 1
    # 0.08 chỉ tính từ bucket 0.1
    assert series.buckets[request_metrics.BUCKETS.index(0.1)] == 2
    # 30s vượt bucket lớn nhất nên chỉ có trong +Inf
    assert series.buckets[-1] == 2
    assert series.sum_seconds == pytest.approx(30.083, abs=1e-6)


def test_cardinality_cap_folds_extra_series_into_other() -> None:
    for index in range(request_metrics.MAX_SERIES):
        request_metrics.observe("GET", f"/route-{index}", 200, 0.001)

    request_metrics.observe("GET", "/route-moi", 200, 0.001)

    requests, _ = request_metrics.snapshot()
    routes = {item.route for item in requests}
    assert "/route-moi" not in routes
    assert request_metrics.OTHER_ROUTE in routes
    assert request_metrics.overflow_series() == 1
    assert len(routes) == request_metrics.MAX_SERIES + 1


def test_in_flight_tracks_enter_and_exit() -> None:
    assert request_metrics.in_flight() == 0
    request_metrics.inc_in_flight()
    request_metrics.inc_in_flight()
    assert request_metrics.in_flight() == 2
    request_metrics.dec_in_flight()
    request_metrics.dec_in_flight()
    # Không được âm khi lệch cặp
    request_metrics.dec_in_flight()
    assert request_metrics.in_flight() == 0


def test_reset_clears_everything() -> None:
    request_metrics.observe("GET", "/api/v1/health", 200, 0.01)
    request_metrics.inc_in_flight()
    request_metrics.reset()

    requests, durations = request_metrics.snapshot()
    assert requests == []
    assert durations == []
    assert request_metrics.in_flight() == 0


def test_http_samples_respects_disabled_switch(monkeypatch):
    """Khi tắt series HTTP (nhiều worker), /metrics chỉ còn cờ trạng thái, không có số liệu sai."""
    from app.core.config import Settings, get_settings
    from app.services import metrics, request_metrics

    request_metrics.reset()
    request_metrics.observe("GET", "/api/v1/health", 200, 0.01)
    monkeypatch.setattr(
        metrics, "get_settings", lambda: Settings(SECRET_KEY="x" * 48, METRICS_HTTP_SERIES=False)
    )
    get_settings.cache_clear()
    samples = metrics._http_samples()
    names = {sample.name for sample in samples}
    assert names == {"byvia_http_metrics_enabled"}
    assert samples[0].value == 0.0
    get_settings.cache_clear()
