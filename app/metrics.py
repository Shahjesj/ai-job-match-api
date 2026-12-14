"""Dependency-light production metrics for the AI Job-Match API.

In-process registry rendered in Prometheus text exposition format at
``GET /metrics``:

- ``http_requests_total{method,route,status}`` — request counter
- ``http_request_duration_seconds`` — latency histogram (plus ``_sum``/``_count``)
- ``app_uptime_seconds`` — seconds since process start
- ``app_info{version,service}`` — build identity (always 1)

No third-party metrics library: a dict, a lock, and string formatting.
Counts are per-process, so on serverless they reset on cold start — that
is documented in the README rather than hidden.
"""

import threading
import time
from collections import defaultdict

SERVICE = "ai-job-match-api"
VERSION = "1.0.0"

# Histogram buckets in seconds (Prometheus convention, cumulative).
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

_STARTED_AT = time.monotonic()
_LOCK = threading.Lock()
_REQUESTS: dict[tuple[str, str, str], int] = defaultdict(int)
_LATENCY_SUM: dict[tuple[str, str], float] = defaultdict(float)
_LATENCY_COUNT: dict[tuple[str, str], int] = defaultdict(int)
_HISTOGRAM: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0] * len(BUCKETS))


def uptime_seconds() -> float:
    return time.monotonic() - _STARTED_AT


def record(method: str, route: str, status: int, duration_seconds: float) -> None:
    """Record one completed HTTP request."""
    key = (method, route, str(status))
    lat_key = (method, route)
    with _LOCK:
        _REQUESTS[key] += 1
        _LATENCY_SUM[lat_key] += duration_seconds
        _LATENCY_COUNT[lat_key] += 1
        buckets = _HISTOGRAM[lat_key]
        for i, bound in enumerate(BUCKETS):
            if duration_seconds <= bound:
                buckets[i] += 1


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render_prometheus() -> str:
    """Render the registry in Prometheus text exposition format."""
    with _LOCK:
        requests = dict(_REQUESTS)
        latency_sum = dict(_LATENCY_SUM)
        latency_count = dict(_LATENCY_COUNT)
        histogram = {k: list(v) for k, v in _HISTOGRAM.items()}

    lines: list[str] = []
    lines.append("# HELP app_info Build identity of the running service.")
    lines.append("# TYPE app_info gauge")
    lines.append(f'app_info{{service="{SERVICE}",version="{VERSION}"}} 1')
    lines.append("# HELP app_uptime_seconds Seconds since the process started.")
    lines.append("# TYPE app_uptime_seconds gauge")
    lines.append(f"app_uptime_seconds {uptime_seconds():.3f}")

    lines.append("# HELP http_requests_total Total HTTP requests by method, route and status.")
    lines.append("# TYPE http_requests_total counter")
    for (method, route, status), count in sorted(requests.items()):
        lines.append(
            f'http_requests_total{{method="{_escape(method)}",'
            f'route="{_escape(route)}",status="{status}"}} {count}'
        )

    lines.append("# HELP http_request_duration_seconds HTTP request latency in seconds.")
    lines.append("# TYPE http_request_duration_seconds histogram")
    for (method, route) in sorted(latency_count):
        labels = f'method="{_escape(method)}",route="{_escape(route)}"'
        # record() increments every bucket the duration fits in, so each
        # stored bucket count is already cumulative (Prometheus style).
        for bound, cumulative in zip(BUCKETS, histogram[(method, route)]):
            lines.append(
                f'http_request_duration_seconds_bucket{{{labels},le="{bound}"}} {cumulative}'
            )
        lines.append(
            f'http_request_duration_seconds_bucket{{{labels},le="+Inf"}} '
            f"{latency_count[(method, route)]}"
        )
        lines.append(
            f"http_request_duration_seconds_sum{{{labels}}} "
            f"{latency_sum[(method, route)]:.6f}"
        )
        lines.append(
            f"http_request_duration_seconds_count{{{labels}}} "
            f"{latency_count[(method, route)]}"
        )

    return "\n".join(lines) + "\n"
