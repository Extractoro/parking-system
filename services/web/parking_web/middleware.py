"""Web hooks of the common request middleware (parking_common.middleware): drain, debug delay, metrics.

The log line, X-Request-ID and X-Instance come from the common middleware; Web adds Server-Timing.
"""

import asyncio

from fastapi import FastAPI, Request, Response

from parking_common import lifecycle, problems
from parking_common import middleware as common

from . import config, metrics

SERVICE_PATHS = ("/health", "/ready", "/metrics")


def _draining(request: Request) -> Response:
    """O6.3: after SIGTERM a new request is not started. 503 + Retry-After, the connection is closed; nginx
    sends the request to the other instance (proxy_next_upstream http_503), a client retries with the same key."""
    problem = problems.Problem(503, "shutting-down", "Instance is shutting down",
                               "This instance is being stopped; repeat the request",
                               headers={"Retry-After": "1", "Connection": "close"})
    return problem.response(request.url.path)


async def _debug_delay(request: Request) -> None:
    """?debug_delay_ms=N (only with FAULTS=on, at most DEBUG_DELAY_MAX_MS): the request is accepted and then
    waits N ms before it is handled - a "long request" for the shutdown experiment of O6.3."""
    raw = request.query_params.get("debug_delay_ms")
    if config.FAULTS and raw and raw.isdigit():
        await asyncio.sleep(min(int(raw), config.DEBUG_DELAY_MAX_MS) / 1000)


async def _before(request: Request) -> Response | None:
    if lifecycle.is_draining() and request.url.path not in SERVICE_PATHS:
        return _draining(request)
    await _debug_delay(request)
    return None


def _on_finish(request: Request, route: str, status: int, elapsed_ms: float) -> None:
    lifecycle.request_finished()
    metrics.observe(request.method, route, status, elapsed_ms / 1000)


def install(app: FastAPI) -> None:
    common.install(app, before=_before, on_start=lifecycle.request_started, on_finish=_on_finish,
                   server_timing=True)
