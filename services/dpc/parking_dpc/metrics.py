"""Request metrics for GET /metrics: latency percentiles, requests in flight, answers by status.

The middleware records every request. Values that only this part knows - the queue length,
busy workers, rejected requests - are added with `gauge("queue_length", lambda: queue.qsize())`
(item O1.5 asks for the queue length and the number of refusals). The counters are
parking_common.metrics.LatencyWindow and Gauges.
"""

from parking_common.metrics import Gauges, LatencyWindow

_window = LatencyWindow(2000)  # the last 2000 latencies: percentiles follow the current load
_gauges = Gauges()

gauge = _gauges.add
request_started = _window.request_started
request_finished = _window.request_finished


def snapshot() -> dict[str, object]:
    # "http_in_flight": HTTP requests being answered; the gauge "in_flight" is the requests in the worker pool
    return {**_window.snapshot(), **_gauges.read()}


def prometheus() -> str:
    """The same numbers in the Prometheus text format (GET /metrics/prom, read by Prometheus)."""
    snap = snapshot()
    lines = [f"uptime_seconds {snap['uptime_s']}", f"http_in_flight {snap['http_in_flight']}"]

    for q, value in snap["latency_ms"].items():
        if value is not None:
            lines.append(f'latency_ms{{quantile="{q}"}} {value}')
    for status, count in snap["responses"].items():
        lines.append(f'responses_total{{status="{status}"}} {count}')
    for name in _gauges.names():
        value = snap.get(name)
        if isinstance(value, int | float):
            lines.append(f"{name} {value}")

    return "\n".join(lines) + "\n"
