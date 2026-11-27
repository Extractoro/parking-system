"""GET /metrics in the Prometheus text format: requests by route and status, response time.

Prometheus (infra/prometheus) reads it; Grafana shows the dashboard "Web project".
The counters and the format are parking_common.metrics.RouteHistogram.
"""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from parking_common.metrics import RouteHistogram

_requests = RouteHistogram()
observe = _requests.observe

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(_requests.render(), media_type="text/plain; version=0.0.4")
