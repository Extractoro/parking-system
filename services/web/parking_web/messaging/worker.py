"""Event handler (O4.3), a separate process: `python -m parking_web.messaging.worker` (service worker, GROUP_ID=worker).

Reads domain-events in the group `worker`; handles entry.requested, skips the other types.
For one event:
  1. (worker, event id) already in processed_message -> skip (a repeated delivery).
  2. operation pending -> running, version + 1 (a short transaction).
  3. POST {EXTERNAL_URL}/open with Idempotency-Key = operation id and a timeout of EXTERNAL_TIMEOUT_S.
     The simulator does the external action (opens the barrier); no local transaction spans it.
     200 accepted / rejected is final. 503, a timeout or a network error is temporary: nothing is
     committed, a pause (1, 2, 4, 8, 8 ... s, at least Retry-After) and the same call again with the
     same key, until the simulator answers. The simulator keeps the final result by key, so a repeat
     after a crash returns it and opens nothing twice.
  4. fault("after_external_before_commit").
  5. ONE transaction: processed_message (worker, event id), the operation succeeded (result: opened_at,
     effect_id) or failed (error: the reason), the notification of the user, and for an opened barrier
     the event entry.opened in the outbox. COMMIT, then the offset is committed (broker.consume).

Lab 5: once per ENDING_CHECK_S (60 s) the same process looks for confirmed bookings that end within
ENDING_WINDOW_MIN (15) minutes and adds «Бронювання закінчується за 15 хвилин» to each, one transaction per
booking, source event = booking id + ':ending' (so the next rounds and a second worker add nothing).
`python -m parking_web.messaging.worker --ending-once [minutes]` runs one round and exits (used by the tests).
"""

import asyncio
import sys
from datetime import datetime
from typing import Any

import httpx
import psycopg

from parking_common import db
from parking_common.faults import fault
from parking_common.jsonlog import log

from .. import config
from ..application import notifications
from ..domain import booking, events
from ..domain import notifications as kinds
from ..domain.timefmt import local_short
from ..repo import bookings, operations
from . import background, outbox
from .retrying import Stopping, consume_until_stopped, decode, pause_s, sleep_or_stop

CONSUMER = "worker"


async def _processed(event_id: str) -> bool:
    async with db.connection() as conn:
        return await operations.is_processed(conn, CONSUMER, event_id)


async def _mark_running(op_id: str) -> dict[str, Any] | None:
    async with db.connection() as conn, conn.transaction():
        op = await operations.mark_running(conn, op_id)
        if op is None:  # running already (a restart after a crash) or final
            op = await operations.get(conn, op_id)
    return op


async def _open_barrier(client: httpx.AsyncClient, op: dict[str, Any], data: dict[str, Any],
                        stop: asyncio.Event) -> dict[str, Any]:
    """The final answer of the simulator (accepted / rejected); temporary failures are retried."""
    url = config.EXTERNAL_URL + config.EXTERNAL_ROUTE
    body = {"booking_id": op["booking_id"], "garage_id": data.get("garage_id"), "plate": data.get("plate")}
    attempt = 0
    while True:
        attempt += 1
        retry_after = None
        try:
            r = await client.post(url, json=body, headers={"Idempotency-Key": op["id"]})
            answer = r.json() if r.status_code == 200 else {}
            if answer.get("status") in ("accepted", "rejected"):
                return answer
            reason, retry_after = f"http-{r.status_code}", r.headers.get("Retry-After")
        except httpx.TimeoutException:
            reason = "timeout"
        except httpx.TransportError as exc:
            reason = type(exc).__name__
        pause = pause_s(attempt, retry_after)
        log("worker.external_retry", operation_id=op["id"], attempt=attempt, reason=reason, pause_s=pause)
        await sleep_or_stop(stop, pause)


def _opened_at(result: dict[str, Any]) -> str:
    """The moment of the effect from the simulator (kept by key, so the same on every repeat)."""
    return events.utc_ms(datetime.fromisoformat(result["done_at"]))


async def _commit(event: dict[str, Any], op: dict[str, Any], result: dict[str, Any]) -> str:
    data = event["data"]
    async with db.connection() as conn, conn.transaction():
        if not await operations.mark_processed(conn, CONSUMER, event["id"]):
            return "duplicate"  # handled by another delivery that committed first: nothing else is written
        if result["status"] == "accepted":
            opened_at = _opened_at(result)
            await operations.mark_succeeded(conn, op["id"], {"opened_at": opened_at, "effect_id": result["effect_id"]})
            # schema 1 and 2 of entry.requested: without spot_type the booking was a regular spot
            await notifications.add_notification(conn, op["user_id"], kinds.ENTRY_OPENED, {
                "text": booking.opened_text(events.spot_type(data)), "operation_id": op["id"], "booking_id": op["booking_id"],
                "opened_at": opened_at,
            }, event["id"])
            await outbox.add_event(conn, events.ENTRY_OPENED, op["booking_id"], data["entity_version"], {
                "operation_id": op["id"], "user_id": op["user_id"], "garage_id": data["garage_id"],
                "plate": data["plate"], "opened_at": opened_at, "effect_id": result["effect_id"],
            })
            return "succeeded"
        reason = result.get("reason") or "rejected"
        await operations.mark_failed(conn, op["id"], reason)
        await notifications.add_notification(conn, op["user_id"], kinds.ENTRY_FAILED, {
            "text": booking.failed_text(reason), "operation_id": op["id"], "booking_id": op["booking_id"],
        }, event["id"])
        return "failed"


def handler(client: httpx.AsyncClient, stop: asyncio.Event):
    async def handle(record) -> None:
        event = decode(record)
        if event is None or event.get("type") != events.ENTRY_REQUESTED:
            return
        op_id = event["data"]["operation_id"]
        if await _processed(event["id"]):
            log("worker.duplicate", event_id=event["id"], operation_id=op_id)
            return
        op = await _mark_running(op_id)
        if op is None:
            log("worker.unknown_operation", event_id=event["id"], operation_id=op_id)
            return
        log("worker.started", event_id=event["id"], operation_id=op_id, booking_id=op["booking_id"],
            schema_version=events.schema_version(event["data"]), spot_type=events.spot_type(event["data"]))
        result = await _open_barrier(client, op, event["data"], stop)
        fault("after_external_before_commit")  # the barrier is open, the result is not committed yet
        outcome = await _commit(event, op, result)
        log("worker.done", event_id=event["id"], operation_id=op_id, outcome=outcome,
            external=result["status"], reason=result.get("reason"))

    return handle


async def ending_round(window_min: int) -> int:
    """«Бронювання закінчується за 15 хвилин» for every confirmed booking that ends within window_min minutes
    and has no such notification yet; returns how many were added."""
    async with db.connection() as conn:
        rows = await bookings.ending_soon(conn, window_min)
    added = 0
    for b in rows:
        async with db.connection() as conn, conn.transaction():
            position = await notifications.add_notification(conn, b["user_id"], kinds.BOOKING_ENDING, {
                "text": booking.ending_text(local_short(b["expires_at"], b["tz"]), b["garage_name"],
                                            b["level_name"], b["plate"]),
                "booking_id": b["id"],
            }, b["id"] + ":ending")
        if position is not None:
            added += 1
            log("notification.ending", booking_id=b["id"], user_id=b["user_id"], position=position)
    return added


async def ending_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await ending_round(config.ENDING_WINDOW_MIN)
        except (psycopg.Error, OSError) as exc:  # database down: the next round tries again
            log("notification.ending_failed", error=type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=config.ENDING_CHECK_S)
        except TimeoutError:
            pass


async def main(stop: asyncio.Event) -> None:
    await db.open_pool(size=3)
    ending = asyncio.create_task(ending_loop(stop))
    try:
        async with httpx.AsyncClient(timeout=config.EXTERNAL_TIMEOUT_S) as client:
            await consume_until_stopped(events.DOMAIN_TOPIC, config.GROUP_ID, handler(client, stop), stop)
    except Stopping:
        pass
    finally:
        stop.set()
        await ending
        await db.close_pool()


async def ending_once(window_min: int) -> None:
    await db.open_pool(size=1)
    try:
        log("notification.ending_round", added=await ending_round(window_min), window_min=window_min)
    finally:
        await db.close_pool()


if __name__ == "__main__":
    if "--ending-once" in sys.argv:
        rest = sys.argv[sys.argv.index("--ending-once") + 1:]
        asyncio.run(ending_once(int(rest[0]) if rest else config.ENDING_WINDOW_MIN))
    else:
        background.run(main)
