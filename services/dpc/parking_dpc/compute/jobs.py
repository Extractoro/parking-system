"""Computations of DPC lab 2 (O2.1-O2.4): the jobs, one at a time, and their state (routes in api/compute.py).

The integral itself is in domain/integral.py, its process pool in compute/pool.py. One computation at a time: a new process pool per job takes
all CPUs of the container, a second pool would only slow both down (and dozens of pools would exhaust
memory). The pool is created and awaited in a thread of the default executor (run_in_executor), so the
event loop keeps serving /health and the queue of lab 1 while the processes compute. Jobs live in
memory (the last COMPUTE_KEEP); a restart loses them, the computation is deterministic and repeatable.
"""

import asyncio
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from parking_common.jsonlog import log
from parking_common.problems import Problem

from .. import config, metrics
from ..domain import integral
from . import pool


@dataclass
class Job:
    id: str
    params: dict[str, Any]
    created: datetime
    state: str = "running"
    active_parts: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    finished: datetime | None = None
    pool: Any = None


@dataclass
class State:
    jobs: OrderedDict[str, Job] = field(default_factory=OrderedDict)
    running: Job | None = None
    done: int = 0
    rejected: int = 0
    tasks: set[asyncio.Task[None]] = field(default_factory=set)


state = State()


def _iso(v: datetime | None) -> str | None:
    return v.isoformat(timespec="milliseconds").replace("+00:00", "Z") if v else None


def view(job: Job) -> dict[str, Any]:
    result = None
    if job.result is not None:
        result = dict(job.result)
        result["within_tolerance"] = result["rel_error"] <= config.COMPUTE_TOLERANCE
        result["tolerance"] = config.COMPUTE_TOLERANCE
    return {
        "id": job.id,
        "state": job.state,
        "active_parts": job.active_parts,
        "params": job.params,
        "result": result,
        "error": job.error,
        "created_at": _iso(job.created),
        "finished_at": _iso(job.finished),
    }


def start() -> None:
    metrics.gauge("compute_running", lambda: 1 if state.running else 0)
    metrics.gauge("compute_done", lambda: state.done)
    metrics.gauge("compute_rejected", lambda: state.rejected)


async def stop() -> None:
    """Shutdown: a running computation is not drained, its processes are terminated."""
    job = state.running
    if job and job.pool is not None:
        job.pool.terminate()
    for t in list(state.tasks):
        t.cancel()
    await asyncio.gather(*state.tasks, return_exceptions=True)


async def _run(job: Job) -> None:
    loop = asyncio.get_running_loop()

    def part_done() -> None:  # called in the result thread of the pool
        job.active_parts -= 1

    def keep_pool(pool: Any) -> None:
        job.pool = pool

    p = job.params
    started = time.monotonic()
    try:
        job.result = await loop.run_in_executor(
            None,
            lambda: pool.run(
                p["a"], p["b"], p["n"], p["workers"], p["method"], p["order"], p["mode"], p["block"], p["omax"],
                nice=config.COMPUTE_NICE, on_part=part_done, on_pool=keep_pool,
            ),
        )
        job.state = "done"
        r = job.result
        log("compute.done", id=job.id, workers=r["workers"], n=r["n"], method=r["method"], mode=r["mode"],
            seconds=round(r["seconds"], 4), rel_error=r["rel_error"])
    except Exception as exc:  # noqa: BLE001 - the job records the failure, the service goes on
        job.state = "failed"
        job.error = type(exc).__name__
        log("compute.failed", id=job.id, error=type(exc).__name__, seconds=round(time.monotonic() - started, 3))
    finally:
        job.active_parts = 0
        job.pool = None
        job.finished = datetime.now(UTC)
        state.done += 1
        state.running = None


def submit(params: dict[str, Any], workers: int) -> Job:
    """Start a computation; 429 while another one runs (check and set without an await in between:
    atomic on the event loop)."""
    if state.running is not None:
        state.rejected += 1
        raise Problem(429, "compute-busy", "A computation is already running",
                      "One computation at a time; repeat after the current one ends",
                      headers={"Retry-After": str(config.COMPUTE_RETRY_AFTER_S)}, running=state.running.id)
    params["block"] = params["block"] or (integral.BLOCK if params["mode"] == "local" else integral.SHARED_BLOCK)
    job = Job(id=str(uuid.uuid4()), params=params, created=datetime.now(UTC), active_parts=workers)
    state.running = job
    state.jobs[job.id] = job
    while len(state.jobs) > config.COMPUTE_KEEP:
        state.jobs.popitem(last=False)
    task = asyncio.create_task(_run(job), name=f"compute-{job.id}")
    state.tasks.add(task)
    task.add_done_callback(state.tasks.discard)
    log("compute.started", id=job.id, workers=workers, n=params["n"], method=params["method"], mode=params["mode"])
    return job


def get(job_id: str) -> Job:
    job = state.jobs.get(job_id)
    if job is None:
        raise Problem(404, "not-found", "No such computation", f"computation {job_id} not found")
    return job


def latest(limit: int) -> list[Job]:
    jobs = list(state.jobs.values())[-limit:]
    jobs.reverse()
    return jobs
