"""Request id, one JSON log line per request, and hooks of the part around every request.

X-Request-ID: taken from the request when it looks sane, otherwise a new one; returned in the response.
X-Instance tells the client which instance answered. The log line has the route TEMPLATE
(/v1/bookings/{id}), not the path with ids. What each part adds goes through the hooks:

  before(request)    a Response to answer at once (Web: 503 while draining), or None to go on
  on_start()         a request begins (counters of requests in flight)
  on_finish(request, route, status, elapsed_ms)   metrics of the part

A path with the NUL character (%00) names no resource: PostgreSQL text cannot hold U+0000, so no id
contains it. Such a request gets 404 at once, before the route sends the id to the database.
"""

import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint

from . import config, problems
from .jsonlog import log

_SANE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def request_id_of(incoming: str) -> str:
    """X-Request-ID of the request when it looks sane, otherwise a new one."""
    return incoming if _SANE_ID.match(incoming) else str(uuid.uuid4())

Before = Callable[[Request], Awaitable[Response | None]]
OnFinish = Callable[[Request, str, int, float], None]


def install(
    app: FastAPI,
    *,
    before: Before | None = None,
    on_start: Callable[[], None] | None = None,
    on_finish: OnFinish | None = None,
    server_timing: bool = False,
) -> None:
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request_id_of(request.headers.get("x-request-id", ""))
        request.state.request_id = request_id

        started = time.perf_counter()
        status = 500
        if on_start:
            on_start()
        try:
            try:
                if "\x00" in request.url.path:
                    response = problems.Problem(404, "not-found", "Not Found").response(request.url.path)
                else:
                    response = await before(request) if before else None
                if response is None:
                    response = await call_next(request)
            except Exception as exc:  # noqa: BLE001 - the answer is built here, so it gets the headers below
                response = problems.crash(request, exc)
            status = response.status_code
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            route = getattr(request.scope.get("route"), "path", "unmatched")
            if on_finish:
                on_finish(request, route, status, elapsed_ms)
            log(
                "http.request",
                request_id=request_id,
                method=request.method,
                route=route,
                status=status,
                duration_ms=round(elapsed_ms, 1),
            )

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Instance"] = config.INSTANCE
        if server_timing:
            response.headers["Server-Timing"] = f"app;dur={elapsed_ms:.1f}"
        return response

    app.middleware("http")(observe)
