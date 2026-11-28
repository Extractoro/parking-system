"""State of the bounded queue of entries in this process (DPC labs 1 and 3): the queue, the counters,
the time marks of the requests and the slots of the Ray dispatcher.

The queue is asyncio.Queue(maxsize=QUEUE_CAPACITY): a worker waits in `await queue.get()` on a future of
the event loop (Condition-like wait), so an idle worker takes no CPU.
"""

import asyncio
import random
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from parking_common.jsonlog import log

from .. import config, metrics
from ..domain.admission import FINAL, Entry

TIMING_KEEP = 100_000  # time marks of the last N requests are kept in memory


@dataclass
class Job:
    id: str
    entry: Entry


@dataclass
class Marks:
    """Monotonic marks of one request (time.monotonic_ns, this process only)."""

    received: int
    started: int | None = None
    finished: int | None = None
    delivered: int | None = None  # the first GET that returned the final state


@dataclass
class State:
    queue: asyncio.Queue[Job] = field(default_factory=lambda: asyncio.Queue(maxsize=config.QUEUE_CAPACITY))
    reserving: int = 0  # POSTs between the capacity check and put_nowait (they await the INSERT)
    busy: int = 0  # requests inside workers
    draining: bool = False
    rejected_overload: int = 0  # 429
    rejected_draining: int = 0  # 503
    rejected_rule: int = 0
    finished: dict[str, int] = field(default_factory=lambda: {s: 0 for s in FINAL})
    marks: OrderedDict[str, Marks] = field(default_factory=OrderedDict)
    workers: list[asyncio.Task[None]] = field(default_factory=list)
    rng: random.Random = field(default_factory=lambda: random.Random(config.SEED))
    # EXECUTION=ray: free slots of the dispatcher, unfinished Ray tasks, the coroutines awaiting them
    slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(config.IN_FLIGHT_LIMIT))
    ray_in_flight: int = 0
    ray_in_flight_max: int = 0
    ray_ready: asyncio.Event = field(default_factory=asyncio.Event)
    awaiting: set[asyncio.Task[None]] = field(default_factory=set)
    effects_accepted: int = 0  # first deliveries to the receiver
    effects_repeated: int = 0  # repeated deliveries answered with the stored decision


state: State | None = None


def get() -> State:
    if state is None:
        raise RuntimeError("entries are not started")
    return state


def ray_mode() -> bool:
    return config.EXECUTION == "ray"


def create() -> State:
    global state
    state = State()
    metrics.gauge("queue_length", lambda: get().queue.qsize())
    # local: requests inside workers; ray: unfinished Ray tasks (O3.2), at most IN_FLIGHT_LIMIT
    metrics.gauge("in_flight", lambda: get().ray_in_flight if ray_mode() else get().busy)
    metrics.gauge("in_flight_max", lambda: get().ray_in_flight_max)
    metrics.gauge("in_flight_limit", lambda: config.IN_FLIGHT_LIMIT)
    metrics.gauge("execution", lambda: config.EXECUTION)  # JSON only; /metrics/prom keeps the numbers
    metrics.gauge("effects_accepted", lambda: get().effects_accepted)
    metrics.gauge("effects_repeated", lambda: get().effects_repeated)
    metrics.gauge("rejected", lambda: get().rejected_overload)
    metrics.gauge("rejected_rule", lambda: get().rejected_rule)
    metrics.gauge("rejected_draining", lambda: get().rejected_draining)
    metrics.gauge("queue_capacity", lambda: config.QUEUE_CAPACITY)
    metrics.gauge("workers", lambda: config.WORKERS)
    for s in FINAL:
        metrics.gauge(f"finished_{s}", lambda s=s: get().finished[s])
    return state


def ms(a: int | None, b: int | None) -> float | None:
    return None if a is None or b is None else round((b - a) / 1e6, 3)


def received(request_id: str, at: int) -> None:
    st = get()
    st.marks[request_id] = Marks(received=at)
    while len(st.marks) > TIMING_KEEP:
        st.marks.popitem(last=False)


def started(request_id: str) -> None:
    m = get().marks.get(request_id)
    if m is not None:
        m.started = time.monotonic_ns()


def committed(request_id: str) -> None:
    """Ray: the request is final from the commit of the receiver on (GET sees it); the full execution ends
    here, not when the task is acknowledged (a retried task acknowledges later, the result is the same)."""
    m = get().marks.get(request_id)
    if m is not None and m.finished is None:
        m.finished = time.monotonic_ns()


def delivered(request_id: str, final: bool) -> None:
    """The first read of the final result; reads before the end do not set it."""
    m = get().marks.get(request_id)
    if m is not None and final and m.delivered is None:
        m.delivered = max(time.monotonic_ns(), m.finished or 0)


def record(job: Job, final: str, reason: str | None) -> None:
    """The end of a request in this process: the finish mark, the counters, one log line."""
    st = get()
    m = st.marks.get(job.id)
    if m is not None and m.finished is None:  # ray: already set when the receiver committed the effect
        m.finished = time.monotonic_ns()
    st.finished[final] += 1
    if final == "rejected":
        st.rejected_rule += 1
    log("entry.finished", id=job.id, garage_id=job.entry.garage_id, direction=job.entry.direction,
        state=final, reason=reason, execution=config.EXECUTION,
        total_ms=ms(m.received, m.finished) if m else None)
