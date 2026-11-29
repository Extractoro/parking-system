"""Admission of POST /v1/entries (O1.2): the outermost ASGI layer refuses a request with a full queue (or
while draining) before FastAPI routing, validation and the other middleware.

Under a flood of refused requests each 429 then costs a few dozen microseconds instead of ~1.5 ms, so the
event loop stays free for /health and for the accepted requests. The route repeats the same check for the
requests that pass this one (application/entries.py, `refusal`).
"""

import json
import time
from typing import Any

from parking_common.middleware import request_id_of
from parking_common.problems import MEDIA_TYPE, Problem

from .. import config, metrics
from . import state as queue


class Admission:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"] == "/v1/entries" and queue.state:
            st = queue.state
            if st.draining:
                st.rejected_draining += 1
                return await _refuse(scope, send, 503, "shutting-down", "The service is shutting down",
                                     str(config.DRAIN_RETRY_AFTER_S))
            if st.queue.qsize() + st.reserving >= config.QUEUE_CAPACITY:
                st.rejected_overload += 1
                return await _refuse(scope, send, 429, "queue-full", "The queue is full", "1")
        await self.app(scope, receive, send)


async def _refuse(scope: dict, send: Any, status: int, slug: str, title: str, retry_after: str) -> None:
    started = time.perf_counter()
    metrics.request_started()
    body = json.dumps(Problem(status, slug, title, "The request was not accepted; repeat it later")
                      .body("/v1/entries")).encode()
    headers = [(b"content-type", MEDIA_TYPE.encode()), (b"content-length", str(len(body)).encode()),
               (b"retry-after", retry_after.encode()), (b"x-instance", config.INSTANCE.encode())]
    request_headers = dict(scope["headers"])
    # the same X-Request-ID rule as the middleware this fast path runs before
    headers.append((b"x-request-id", request_id_of(request_headers.get(b"x-request-id", b"").decode("latin-1")).encode()))
    origin = request_headers.get(b"origin")
    if origin is not None and origin.decode() == config.CLIENT_ORIGIN:  # the Barrier page must see the 429
        headers += [(b"access-control-allow-origin", origin),
                    (b"access-control-expose-headers", b"Location, Retry-After, X-Request-ID")]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
    # counted in /metrics (responses, latency); no JSON log line per refusal: the counters are the record
    metrics.request_finished(status, (time.perf_counter() - started) * 1000)
