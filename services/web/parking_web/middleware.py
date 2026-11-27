"""Request id and one JSON log line per request.

X-Request-ID: taken from the request when it looks sane, otherwise a new one; returned in
the response. X-Instance tells the client which instance answered (useful in lab 1 and 2).
The log line has the route TEMPLATE (/v1/items/{id}), not the path with ids.
"""

import asyncio
import re
import time
import uuid

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint

from . import config, lifecycle, metrics, problems
from .jsonlog import log

_SANE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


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


async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _SANE_ID.match(incoming) else str(uuid.uuid4())
    request.state.request_id = request_id

    started = time.perf_counter()
    status = 500
    lifecycle.request_started()
    try:
        try:
            if lifecycle.is_draining() and request.url.path not in SERVICE_PATHS:
                response = _draining(request)
            else:
                await _debug_delay(request)
                response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - the answer is built here, so it gets the headers below
            response = problems.crash(request, exc)
        status = response.status_code
    finally:
        lifecycle.request_finished()
        elapsed_ms = (time.perf_counter() - started) * 1000
        metrics.observe(request.method, _route_template(request), status, elapsed_ms / 1000)
        log(
            "http.request",
            request_id=request_id,
            method=request.method,
            route=_route_template(request),
            status=status,
            duration_ms=round(elapsed_ms, 1),
        )

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Instance"] = config.INSTANCE
    response.headers["Server-Timing"] = f"app;dur={elapsed_ms:.1f}"
    return response


def install(app: FastAPI) -> None:
    app.middleware("http")(observe)
