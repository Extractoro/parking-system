"""Readiness state of the process, shared by /ready, the middleware and parking_web/shutdown.py (O6.3).

The flag alone stops nothing: what happens on SIGTERM is in parking_web/shutdown.py - new requests get 503 (the
middleware), then the listening socket closes, the started requests finish (uvicorn waits for them up to
GRACEFUL_TIMEOUT_S), the gateway closes its WebSocket connections with 1012 in portions.
"""

_draining = False
_in_flight = 0


def start_draining() -> None:
    """Called by parking_web/shutdown.py on SIGTERM, before the process stops serving."""
    global _draining
    _draining = True


def is_draining() -> bool:
    return _draining


def request_started() -> None:
    global _in_flight
    _in_flight += 1


def request_finished() -> None:
    global _in_flight
    _in_flight -= 1


def in_flight() -> int:
    """HTTP requests being processed now (the middleware counts them)."""
    return _in_flight
