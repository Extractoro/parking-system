"""EXECUTION=local (DPC lab 1): exactly WORKERS workers take requests from the bounded queue.

A worker waits for the plate recognition (the slow call of the card) OUTSIDE the critical section, then
runs the transaction itself (application/entries.py, `apply`).
"""

import asyncio

from parking_common.jsonlog import log

from .. import config
from ..application import entries
from . import state as queue


async def worker(n: int) -> None:
    st = queue.get()
    while True:
        job = await st.queue.get()  # an idle worker sleeps here without CPU
        st.busy += 1
        try:
            await _process(job)
        except Exception as exc:  # noqa: BLE001 - one bad request must not stop the worker
            log("entry.worker_error", id=job.id, error=type(exc).__name__)
        finally:
            st.busy -= 1
            st.queue.task_done()


async def _process(job: queue.Job) -> None:
    st = queue.get()
    await entries.mark_processing(job.id)

    # the slow call of the card, OUTSIDE the critical section: other workers go on meanwhile
    await asyncio.sleep(st.rng.uniform(config.RECOGNITION_MIN_MS, config.RECOGNITION_MAX_MS) / 1000)

    final, reason, _ = await entries.apply(job.id, job.entry)
    queue.record(job, final, reason)
