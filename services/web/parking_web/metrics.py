"""The request metrics of a Web process (Prometheus text format, GET /metrics in api/service.py).

Prometheus (infra/prometheus) reads it; Grafana shows the dashboard "Web project".
The counters and the format are parking_common.metrics.RouteHistogram.
"""

from parking_common.metrics import RouteHistogram

_requests = RouteHistogram()
observe = _requests.observe
render = _requests.render
