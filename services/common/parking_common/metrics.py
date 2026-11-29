"""Request metrics and the Prometheus text format, shared by Web and DPC.

RouteHistogram  requests by method, route and status and a latency histogram by route (Web: GET /metrics)
LatencyWindow   percentiles of the last N latencies, answers by status, requests in flight (DPC: GET /metrics)
Gauges          values only the part knows (queue length, refusals), read at every scrape
"""

import statistics
import threading
import time
from collections import Counter, deque
from collections.abc import Callable

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def label(value: object) -> str:
    """A label value of the Prometheus text format."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


class RouteHistogram:
    def __init__(self, buckets: tuple[float, ...] = BUCKETS) -> None:
        self.buckets = buckets
        self._lock = threading.Lock()
        self._requests: Counter[tuple[str, str, int]] = Counter()
        self._buckets: Counter[tuple[str, float]] = Counter()
        self._sum: Counter[str] = Counter()
        self._count: Counter[str] = Counter()

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        with self._lock:
            self._requests[(method, route, status)] += 1
            self._sum[route] += seconds
            self._count[route] += 1
            for bound in self.buckets:
                if seconds <= bound:
                    self._buckets[(route, bound)] += 1

    def render(self) -> str:
        lines = ["# TYPE http_requests_total counter"]
        with self._lock:
            for (method, route, status), n in sorted(self._requests.items()):
                lines.append(f'http_requests_total{{method="{method}",route="{label(route)}",status="{status}"}} {n}')

            lines.append("# TYPE http_request_duration_seconds histogram")
            for route in sorted(self._count):
                r = label(route)
                for bound in self.buckets:
                    n = self._buckets[(route, bound)]
                    lines.append(f'http_request_duration_seconds_bucket{{route="{r}",le="{bound}"}} {n}')
                lines.append(f'http_request_duration_seconds_bucket{{route="{r}",le="+Inf"}} {self._count[route]}')
                lines.append(f'http_request_duration_seconds_sum{{route="{r}"}} {self._sum[route]:.6f}')
                lines.append(f'http_request_duration_seconds_count{{route="{r}"}} {self._count[route]}')

        return "\n".join(lines) + "\n"


def _percentiles(values: list[float], *qs: int) -> list[float | None]:
    """The q-th percentiles of `values`, sorted once."""
    if not values:
        return [None for _ in qs]
    if len(values) == 1:
        return [round(values[0], 1) for _ in qs]
    cuts = statistics.quantiles(values, n=100, method="inclusive")
    return [round(cuts[q - 1], 1) for q in qs]


class LatencyWindow:
    """The last `window` latencies: percentiles follow the current load, not the whole run."""

    def __init__(self, window: int = 2000) -> None:
        self._lock = threading.Lock()
        self._latencies_ms: deque[float] = deque(maxlen=window)
        self._statuses: Counter[int] = Counter()
        self._in_flight = 0
        self._started = time.time()

    def request_started(self) -> None:
        with self._lock:
            self._in_flight += 1

    def request_finished(self, status: int, duration_ms: float, *, count_latency: bool = True) -> None:
        with self._lock:
            self._in_flight -= 1
            self._statuses[status] += 1
            if count_latency:
                self._latencies_ms.append(duration_ms)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            values = list(self._latencies_ms)
            statuses = {str(code): count for code, count in sorted(self._statuses.items())}
            in_flight = self._in_flight
        return {
            "uptime_s": round(time.time() - self._started, 1),
            "latency_ms": dict(zip(("p50", "p95", "p99"), _percentiles(values, 50, 95, 99), strict=True)),
            "http_in_flight": in_flight,
            "responses": statuses,
        }


class Gauges:
    """Values read at every scrape, e.g. `gauges.add("queue_length", queue.qsize)`."""

    def __init__(self) -> None:
        self._read: dict[str, Callable[[], float | int]] = {}

    def add(self, name: str, read: Callable[[], float | int]) -> None:
        self._read[name] = read

    def names(self) -> list[str]:
        return list(self._read)

    def read(self) -> dict[str, float | int]:
        return {name: read() for name, read in self._read.items()}
