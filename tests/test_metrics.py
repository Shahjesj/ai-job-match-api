"""Tests for /health and /metrics. Run: pytest -v"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Isolated DB if this module is run on its own (test_api.py sets its own).
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///" + str(Path(__file__).resolve().parent.parent / "metrics_test.db"),
)

from fastapi.testclient import TestClient  # noqa: E402

from app.database import init_db  # noqa: E402
from app.main import app  # noqa: E402

init_db()
client = TestClient(app)


def _counter(body: str, route: str, status: str = "200") -> int:
    m = re.search(
        rf'http_requests_total\{{method="GET",route="{re.escape(route)}",'
        rf'status="{status}"\}} (\d+)',
        body,
    )
    assert m, f"no counter for {route} in:\n{body}"
    return int(m.group(1))


def test_health_reports_version_and_uptime():
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["service"] == "ai-job-match-api"
    assert data["version"]
    assert data["uptime_seconds"] >= 0


def test_metrics_prometheus_format():
    client.get("/health")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert "# TYPE http_requests_total counter" in body
    assert "# TYPE http_request_duration_seconds histogram" in body
    assert 'app_info{service="ai-job-match-api",version="' in body
    assert re.search(r"app_uptime_seconds [0-9.]+", body)
    assert _counter(body, "/health") >= 1
    # Latency histogram lines exist for a route we just hit.
    assert 'http_request_duration_seconds_bucket{method="GET",route="/health",le="+Inf"}' in body
    assert 'http_request_duration_seconds_count{method="GET",route="/health"}' in body


def test_metrics_counter_increments():
    before = _counter(client.get("/metrics").text, "/health")
    client.get("/health")
    client.get("/health")
    after = _counter(client.get("/metrics").text, "/health")
    assert after == before + 2


def test_metrics_uses_route_template_not_raw_path():
    client.get("/jobs/999999")  # 404, but label must be the template
    body = client.get("/metrics").text
    assert 'route="/jobs/{job_id}"' in body
    assert 'route="/jobs/999999"' not in body
