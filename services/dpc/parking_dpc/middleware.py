"""DPC hooks of the common request middleware (parking_common.middleware): the request metrics.

/health and /metrics are not counted in the latencies: under load they would hide the
latency of the real requests (they are still logged).
"""

from fastapi import FastAPI, Request

from parking_common import middleware as common

from . import metrics

_SERVICE = {"/health", "/metrics", "/metrics/prom"}


def _on_finish(request: Request, route: str, status: int, elapsed_ms: float) -> None:
    metrics.request_finished(status, elapsed_ms, count_latency=route not in _SERVICE)


def install(app: FastAPI) -> None:
    common.install(app, on_start=metrics.request_started, on_finish=_on_finish)
