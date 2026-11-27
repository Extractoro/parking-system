"""EXECUTION=ray (DPC lab 3): the dispatcher of the queue submits Ray tasks (ray_tasks/entry.py).

A worker takes a free slot of the dispatcher (at most IN_FLIGHT_LIMIT unfinished Ray tasks), then a request,
and submits the task; the task recognizes the plate and POSTs the result to /internal/effects, where the
receiver runs the transaction. Results are taken as they become ready (one awaiting coroutine per task), not
in the order of submission. While all slots are busy the requests wait in the queue, which answers 429.
"""

import asyncio
from typing import Any

from parking_common.jsonlog import log

from .. import config
from ..application import entries
from ..ray_tasks import entry as tasks
from . import state as queue


async def connect_ray() -> None:
    """ray.init(address=RAY_ADDRESS) in a thread, repeated until the cluster answers: the api starts
    and answers /health even while ray-head is still starting; the workers wait for ray_ready."""
    import ray

    st = queue.get()
    while True:
        try:
            await asyncio.to_thread(ray.init, address=config.RAY_ADDRESS, log_to_driver=False, namespace="dpc")
            st.ray_ready.set()
            log("ray.connected", address=config.RAY_ADDRESS, in_flight_limit=config.IN_FLIGHT_LIMIT)
            return
        except Exception as exc:  # noqa: BLE001 - the cluster may still be starting
            log("ray.connect_failed", address=config.RAY_ADDRESS, error=type(exc).__name__)
            try:
                await asyncio.to_thread(ray.shutdown)
            except Exception as down:  # noqa: BLE001 - nothing to shut down after a failed connect
                log("ray.shutdown_failed", error=type(down).__name__)
            await asyncio.sleep(2)


async def worker(n: int) -> None:
    """A worker of the queue in EXECUTION=ray: first a free slot of the dispatcher, then a request. While
    IN_FLIGHT_LIMIT tasks are unfinished no worker takes a request, so they stay in the bounded queue
    (and the queue answers 429 when it is full): a slow execution does not submit tasks without limit."""
    st = queue.get()
    await st.ray_ready.wait()
    while True:
        await st.slots.acquire()
        try:
            job = await st.queue.get()
        except BaseException:
            st.slots.release()
            raise
        try:
            await _submit(job)
        except Exception as exc:  # noqa: BLE001 - the task was not submitted: the request ends as failed
            st.slots.release()
            log("entry.submit_error", id=job.id, error=type(exc).__name__)
            await entries.finish(job.id, "failed", "submit-failed", type(exc).__name__)
            queue.record(job, "failed", "submit-failed")
            st.queue.task_done()


async def _submit(job: queue.Job) -> None:
    st = queue.get()
    await entries.mark_processing(job.id)
    e = job.entry
    request = {"request_id": job.id, "event_id": e.event_id, "garage_id": e.garage_id, "plate": e.plate,
               "direction": e.direction, "booking_id": e.booking_id, "event_time": e.event_time}
    ref = await asyncio.to_thread(tasks.process_entry.remote, request)
    st.ray_in_flight += 1
    st.ray_in_flight_max = max(st.ray_in_flight_max, st.ray_in_flight)
    t = asyncio.create_task(_await_result(job, ref), name=f"ray-{job.id}")
    st.awaiting.add(t)
    t.add_done_callback(st.awaiting.discard)


async def _await_result(job: queue.Job, ref: Any) -> None:
    """One coroutine per submitted task, so each result is handled as soon as IT is ready, whatever
    the order of submission. The receiver has already stored the request state; here only the slot
    is freed and the end is recorded."""
    st = queue.get()
    try:
        try:
            result = await asyncio.wrap_future(ref.future())
            final = "done" if result["decision"] == "accepted" else "rejected"
            reason = result["reason"]
        except Exception as exc:  # noqa: BLE001 - the task failed after all its retries
            final, reason = await entries.settle_failed(job.id, job.entry.event_id, exc)
    finally:
        st.ray_in_flight -= 1
        st.slots.release()
    queue.record(job, final, reason)
    st.queue.task_done()
