"""Start and stop of the queue of entries (lifespan of main.py) and the drain on SIGTERM (D1.4)."""

import asyncio
import signal
import time
from typing import Any

from parking_common import db
from parking_common.jsonlog import log

from .. import config
from ..repo import entries as repo
from . import dispatcher, workers
from . import state as queue


async def start() -> None:
    st = queue.create()
    await _close_lost_requests()
    worker = dispatcher.worker if queue.ray_mode() else workers.worker
    st.workers = [asyncio.create_task(worker(n), name=f"worker-{n}") for n in range(config.WORKERS)]
    if queue.ray_mode():
        st.workers.append(asyncio.create_task(dispatcher.connect_ray(), name="ray-connect"))
    _install_sigterm()
    log("entries.started", workers=config.WORKERS, queue_capacity=config.QUEUE_CAPACITY, mode=config.RESOURCE_MODE,
        execution=config.EXECUTION, in_flight_limit=config.IN_FLIGHT_LIMIT if queue.ray_mode() else None)


async def stop() -> None:
    st = queue.get()
    for t in [*st.workers, *st.awaiting]:
        t.cancel()
    await asyncio.gather(*st.workers, *st.awaiting, return_exceptions=True)


async def _close_lost_requests() -> None:
    """The queue lives in memory: requests that a crashed process had accepted are lost. On start
    they are closed as failed, so every stored request ends in a final state."""
    try:
        async with db.connection() as conn, conn.transaction():
            count = await repo.close_lost(conn)
            if count:
                log("entries.lost_on_restart", count=count)
    except Exception as exc:  # noqa: BLE001 - the database may still be starting; the service starts anyway
        log("entries.lost_check_failed", error=type(exc).__name__)


def _install_sigterm() -> None:
    """D1.4: SIGTERM -> draining (new POST -> 503), workers finish everything accepted, then the
    handler of uvicorn starts its normal shutdown (lifespan shutdown stops workers, closes the pool)."""
    loop = asyncio.get_running_loop()
    uvicorn_handler = signal.getsignal(signal.SIGTERM)

    def on_term(sig: int, frame: Any) -> None:
        st = queue.get()
        if st.draining:
            return
        st.draining = True
        loop.call_soon_threadsafe(lambda: loop.create_task(_drain_then_exit(uvicorn_handler, sig, frame)))

    signal.signal(signal.SIGTERM, on_term)


async def _drain_then_exit(handler: Any, sig: int, frame: Any) -> None:
    st = queue.get()
    queued, busy = st.queue.qsize(), st.busy
    before = sum(st.finished.values())
    log("api.draining", queued=queued, processing=busy)
    started = time.monotonic()
    await st.queue.join()  # every accepted request reached a final state
    log("api.drained", count=sum(st.finished.values()) - before, seconds=round(time.monotonic() - started, 2))
    if callable(handler):
        handler(sig, frame)
