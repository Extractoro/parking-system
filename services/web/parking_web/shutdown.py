"""Graceful shutdown (Web lab 6, O6.3) of app-a/app-b and of the gateways, installed from their lifespan.

The processes stay `uvicorn parking_web.main:app` / `uvicorn parking_web.gateway.app:app ... --timeout-graceful-shutdown 25`,
so compose.yaml starts version N (tag web-lr5) and N+1 with the same command. uvicorn sets its SIGTERM
handler before the lifespan starts; `install` puts this one in front of it:

SIGTERM, the first one:
  1. lifecycle.start_draining(): GET /ready answers 503; every new HTTP request except /health, /ready,
     /metrics gets 503 Retry-After: 1, Connection: close (app/middleware.py), so nginx sends it to the other
     instance (proxy_next_upstream http_503) and counts this one failed for fail_timeout (2 s). A new
     WebSocket handshake gets the same 503 (app/gateway.py), and nginx tries the other gateway.
  2. The gateway only: `drain` closes the open WebSocket connections with 1012 (service restart) in portions
     of WS_CLOSE_SHARE (20 %) every WS_CLOSE_EVERY_S (2 s); the clients reconnect through nginx to the other
     gateway and read what they missed from the feed (O5.3).
  3. After DRAIN_DELAY_S (app 1 s, gateway 0) uvicorn's own handler runs: the listening socket is closed (a
     new connection is refused, nginx tries the other instance), the requests that already started are
     finished and answered, at most --timeout-graceful-shutdown 25 s (stop_grace_period of the service is
     30 s), then the lifespan closes the pool. A request still running after 25 s is cancelled by uvicorn.
A second SIGTERM goes straight to uvicorn. The readiness flag alone closes nothing: steps 2 and 3 do.
"""

import asyncio
import signal
import time
from collections.abc import Awaitable, Callable

from parking_common import lifecycle
from parking_common.jsonlog import log

from . import config

_term_at = 0.0


def install(drain: Callable[[], Awaitable[None]] | None = None, delay_s: float = 0.0) -> None:
    """Called in the lifespan startup, inside the event loop of uvicorn."""
    uvicorn_handler = signal.getsignal(signal.SIGTERM)
    if not callable(uvicorn_handler):  # not run by uvicorn (an import in a test): leave the default
        return
    loop = asyncio.get_running_loop()

    async def run_drain() -> None:
        log("shutdown.draining", in_flight=lifecycle.in_flight(), delay_s=delay_s)
        if drain is not None:
            await drain()
        await asyncio.sleep(delay_s)
        log("shutdown.closing_listener", in_flight=lifecycle.in_flight(),
            graceful_timeout_s=config.GRACEFUL_TIMEOUT_S)
        uvicorn_handler(signal.SIGTERM, None)  # uvicorn: close the listener, finish the started requests

    def on_sigterm(sig: int, frame) -> None:
        global _term_at
        if lifecycle.is_draining():  # the second one: stop now
            uvicorn_handler(sig, frame)
            return
        lifecycle.start_draining()
        _term_at = time.monotonic()
        loop.call_soon_threadsafe(lambda: loop.create_task(run_drain()))

    signal.signal(signal.SIGTERM, on_sigterm)


def report_stopped() -> None:
    """Called at the end of the lifespan shutdown: everything started has finished."""
    if _term_at:
        log("shutdown.done", seconds=round(time.monotonic() - _term_at, 2), in_flight=lifecycle.in_flight())
