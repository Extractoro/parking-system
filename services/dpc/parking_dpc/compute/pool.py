"""The process pool of DPC lab 2: the parts of the integral (domain/integral.py) run in `workers` processes.

A new pool per call (its start is part of the measured time), context forkserver with this module and
numpy preloaded; the shared sum of the none / lock modes is a multiprocessing.Value set in each process
by `_init`. Called from a thread of api (compute/jobs.py), never on the event loop.
"""

import multiprocessing as mp
import os
import time
from collections.abc import Callable
from typing import Any

from ..domain.integral import BLOCK, OMAX, SHARED_BLOCK, Task, block_sum, coefficient, end_terms, reference, split

# the shared double of the none / lock modes and the start barrier of the parts; set in each pool
# process by _init (inherited, not pickled)
_total: Any = None
_barrier: Any = None
BARRIER_TIMEOUT_S = 120.0  # a lost process must not hang the parts forever: BrokenBarrierError fails the job


def _init(total: Any, nice: int, barrier: Any = None) -> None:
    global _total, _barrier
    _total = total
    _barrier = barrier
    if nice:
        os.nice(nice)  # the event loop of api keeps priority over the computation (/health stays fast)


def part_sum(task: Task) -> tuple[float, float, float, int]:
    """Body of one part: (local sum or 0.0, start, end, pid). Times are time.monotonic(), comparable
    between processes of one Linux host.

    PC-12: a part first waits on the barrier of `workers` parties. A process that holds a part blocks
    there until every other part has been taken, so it cannot take a second part: each of the `workers`
    parts runs in its own process (processes == workers). The wait is before `started`, so compute_s
    and parts_s do not include it."""
    if _barrier is not None:
        _barrier.wait(BARRIER_TIMEOUT_S)
    started = time.monotonic()
    starts = list(range(task.lo, task.hi, task.block))
    if task.order == "reverse":
        starts.reverse()
    local = 0.0
    for s in starts:
        v = block_sum(task, s, min(s + task.block, task.hi))
        if task.mode == "local":
            local += v
        elif task.mode == "lock":
            with _total.get_lock():
                _total.value += v
        else:  # none: read-modify-write without synchronization, updates of other processes get lost
            _total.value += v
    extra = end_terms(task)
    if extra:
        if task.mode == "local":
            local += extra
        elif task.mode == "lock":
            with _total.get_lock():
                _total.value += extra
        else:
            _total.value += extra
    return local, started, time.monotonic(), os.getpid()


def context() -> Any:
    """forkserver (the default of Python 3.14 on Linux): children are forked from a clean server that has
    numpy and this module preloaded, not from the api process with its threads and sockets."""
    ctx = mp.get_context("forkserver")
    ctx.set_forkserver_preload(["parking_dpc.compute.pool"])
    return ctx


def run(
    a: float,
    b: float,
    n: int,
    workers: int,
    method: str = "midpoint",
    order: str = "forward",
    mode: str = "local",
    block: int | None = None,
    omax: float = OMAX,
    nice: int = 0,
    on_part: Callable[[], None] | None = None,
    on_pool: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    """Blocking: a new pool of `workers` processes per call (its start is part of the measured time).
    Called from a thread of api (run_in_executor), never on the event loop."""
    block = block or (BLOCK if mode == "local" else SHARED_BLOCK)
    ctx = context()
    t0 = time.monotonic()
    total = None
    if mode == "none":
        total = ctx.Value("d", 0.0, lock=False)
    elif mode == "lock":
        total = ctx.Value("d", 0.0)
    ranges = split(n, workers)
    tasks = [Task(a, b, n, method, lo, hi, block, order, mode, k == workers - 1) for k, (lo, hi) in enumerate(ranges)]

    barrier = ctx.Barrier(workers) if workers > 1 else None  # PC-12: one part per process
    pool = ctx.Pool(workers, initializer=_init, initargs=(total, nice, barrier))
    t_pool = time.monotonic()
    if on_pool:
        on_pool(pool)
    try:
        callback = (lambda _: on_part()) if on_part else None
        pending = [pool.apply_async(part_sum, (t,), callback=callback) for t in tasks]
        parts = [p.get() for p in pending]
        sums = [p[0] for p in parts]
        if order == "reverse":
            sums.reverse()
        raw = sum(sums) if mode == "local" else total.value
        h = (b - a) / n
        value = coefficient(omax) * (h / 3 if method == "simpson" else h) * raw
        t_done = time.monotonic()
    finally:
        pool.terminate()
        pool.join()
    t_closed = time.monotonic()

    ref = reference(a, b, omax)
    first_start, last_start = min(p[1] for p in parts), max(p[1] for p in parts)
    last_end = max(p[2] for p in parts)
    return {
        "value": value,
        "reference": ref,
        "abs_error": abs(value - ref),
        "rel_error": abs(value - ref) / abs(ref) if ref else abs(value - ref),
        "seconds": t_done - t0,
        "pool_start_seconds": t_pool - t0,
        "workers": workers,
        "method": method,
        "n": n,
        "mode": mode,
        "order": order,
        "block": block,
        "omax": omax,
        "timing": {
            # the composition of `seconds`: pool start + dispatch + compute + combine
            "pool_start_s": t_pool - t0,
            "dispatch_s": max(last_start - t_pool, 0.0),  # pickling the tasks, the first task of each process
            "compute_s": max(p[2] - p[1] for p in parts),  # the longest part
            "parts_s": [round(p[2] - p[1], 6) for p in parts],
            "first_part_start_s": first_start - t0,
            "combine_s": max(t_done - last_end, 0.0),  # results back to the main process and their sum
            "shutdown_s": t_closed - t_done,  # pool teardown, not in `seconds`
            "processes": len({p[3] for p in parts}),
        },
    }
