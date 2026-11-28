"""Feature flags (Web lab 6, O6.1): read from flagd (service `flags`) over OFREP, cached for a few seconds.

    POST {FLAGS_URL}/ofrep/v1/evaluate/flags/<key>  {"context": {}}  -> 200 {"key", "value", "variant", "reason"}

The file infra/flags/flags.json is the source; flagd rereads it when it changes. Each process keeps
the answer FLAGS_CACHE_S seconds (5), so a switch reaches every instance within that time and a request
does not wait for flagd. flagd unreachable, a timeout, an unknown flag or a value that is not a boolean ->
the flag counts as OFF (the safe value: the new behaviour stays off, the old one keeps working); the
failure is logged once per cache period (decision M44).
"""

import time

import httpx

from parking_common.jsonlog import log

from .. import config

EV_BOOKING = "ev-booking"

_cache: dict[str, tuple[bool, float]] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=config.FLAGS_TIMEOUT_S)
    return _client


async def _evaluate(key: str) -> bool:
    try:
        r = await _http().post(f"{config.FLAGS_URL}/ofrep/v1/evaluate/flags/{key}", json={"context": {}})
    except httpx.HTTPError as exc:
        log("flags.unavailable", flag=key, error=type(exc).__name__, value=False)
        return False
    value = r.json().get("value") if r.status_code == 200 else None
    if not isinstance(value, bool):
        log("flags.unavailable", flag=key, status=r.status_code, value=False)
        return False
    return value


async def enabled(key: str) -> bool:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and hit[1] > now:
        return hit[0]
    value = await _evaluate(key)
    if hit is None or hit[0] != value:
        log("flags.changed", flag=key, value=value)
    _cache[key] = (value, now + config.FLAGS_CACHE_S)
    return value


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
