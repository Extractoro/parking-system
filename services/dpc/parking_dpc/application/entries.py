"""Barrier entries of C09 (DPC labs 1 and 3): the operations behind the routes and the queue.

The admission rule and the change of the garage are one function, `admit`, called inside one PostgreSQL
transaction that holds `SELECT ... FOR UPDATE` of the garage row, in both modes:

EXECUTION=local (lab 1): a worker of queue/workers.py takes a request, waits for the plate recognition
  (outside the critical section) and runs the transaction itself (`apply`).
EXECUTION=ray (lab 3): the dispatcher of queue/dispatcher.py submits the Ray task ray_tasks/entry.py; the
  task recognizes the plate and POSTs the result to /internal/effects. The RECEIVER (`receive_effect`)
  runs the transaction: the key event_id in `effect` (ON CONFLICT DO NOTHING) + `admit` + the stored
  decision. A repeated delivery returns the stored decision.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from psycopg import AsyncConnection

from parking_common import db
from parking_common.jsonlog import log
from parking_common.problems import Problem

from .. import config
from ..domain import admission
from ..domain.admission import FINAL, Entry, Verdict
from ..queue import state as queue
from ..repo import entries as repo

Outcome = tuple[str, str | None, str | None]  # (done | rejected | failed, reason, detail)


def _iso(v: datetime | None) -> str | None:
    return None if v is None else v.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def view(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "event_id": row["event_id"],
        "state": row["state"],
        "reason": row["reason"],
        "detail": row["detail"],
        "garage_id": row["garage_id"],
        "plate": row["plate"],
        "direction": row["direction"],
        "event_time": _iso(row["event_time"]),
        "booking_id": row["booking_id"],
        "received_at": _iso(row["received_at"]),
        "finished_at": _iso(row["finished_at"]),
    }
    m = queue.get().marks.get(row["id"]) if queue.state else None
    if m is not None:
        ms = queue.ms
        out["queue_wait_ms"] = ms(m.received, m.started)
        out["processing_ms"] = ms(m.started, m.finished)
        out["total_ms"] = ms(m.received, m.finished)
        out["delivery_wait_ms"] = ms(m.finished, m.delivered)
        out["marks_ms"] = {  # offsets from receiving: 0 <= started <= finished <= delivered
            "received": 0.0,
            "started": ms(m.received, m.started),
            "finished": ms(m.received, m.finished),
            "delivered": ms(m.received, m.delivered),
        }
    return out


# ------------------------------------------------------------------ the critical section of both modes


async def _check_rule(conn: AsyncConnection, e: Entry, spots: int, occupied: int) -> Verdict:
    """None if the entry/exit is allowed, else (reason, detail). Runs inside the critical section."""
    if e.direction == "out":
        return admission.exit_verdict(e, await repo.inside(conn, e.garage_id, e.plate))

    verdict = admission.already_inside(e, await repo.inside(conn, e.garage_id, e.plate))
    if verdict is not None:
        return verdict

    if e.booking_id is not None:
        verdict = admission.booking_verdict(e, await repo.booking(conn, e.booking_id), config.EXCLUDED_LEVELS)
        if verdict is not None:
            return verdict
        if await repo.booking_entered(conn, e.booking_id):
            return admission.booking_used()
        return admission.booking_full(occupied, spots)

    held = await repo.reserved(conn, e.garage_id, e.moment(), list(config.EXCLUDED_LEVELS))
    return admission.walk_in_verdict(occupied, held, spots)


async def _write_effect(conn: AsyncConnection, request_id: str, e: Entry) -> None:
    await repo.insert_entry(conn, e.event_id, request_id, e.garage_id, e.plate, e.direction,
                            e.booking_id if e.direction == "in" else None, e.moment())


async def admit(conn: AsyncConnection, request_id: str, e: Entry) -> Outcome:
    """The critical section of BOTH modes, inside the caller's transaction: lock the garage row, check
    the rule, write the entry and the occupancy, put the request into its final state.
    Returns (done | rejected, reason, detail)."""
    g = await repo.lock_garage(conn, e.garage_id)
    if g is None:
        await repo.finish(conn, request_id, "rejected", "unknown-garage", None)
        return "rejected", "unknown-garage", None

    verdict = await _check_rule(conn, e, g["spots"], g["occupied"])
    if verdict is not None:
        await repo.finish(conn, request_id, "rejected", *verdict)
        return "rejected", *verdict

    await _write_effect(conn, request_id, e)
    await repo.add_occupied(conn, e.garage_id, admission.delta(e.direction))
    await repo.finish(conn, request_id, "done", None, None)
    return "done", None, None


async def _apply_locked(request_id: str, e: Entry) -> Outcome:
    """EXECUTION=local: the worker runs the critical section itself, one transaction."""
    async with db.connection() as conn, conn.transaction():
        return await admit(conn, request_id, e)


async def _apply_unsafe(request_id: str, e: Entry) -> Outcome:
    """O1.4 without synchronization (test garage only): read without a lock, wait, write the value
    computed in the application. Two workers that read the same value lose one update."""
    async with db.connection() as conn:
        g = await repo.read_garage(conn, e.garage_id)
        verdict = await _check_rule(conn, e, g["spots"], g["occupied"])
        await conn.commit()
        if verdict is not None:
            async with conn.transaction():
                await repo.finish(conn, request_id, "rejected", *verdict)
            return "rejected", *verdict

        await asyncio.sleep(config.UNSAFE_GAP_MS / 1000)  # the gap between the check and the write
        new = g["occupied"] + admission.delta(e.direction)
        async with conn.transaction():
            await _write_effect(conn, request_id, e)
            await repo.set_occupied(conn, e.garage_id, new)
            await repo.finish(conn, request_id, "done", None, None)
    return "done", None, None


async def mark_processing(request_id: str) -> None:
    queue.started(request_id)
    async with db.connection() as conn, conn.transaction():
        await repo.mark_processing(conn, request_id)


async def finish(request_id: str, final: str, reason: str | None, detail: str | None) -> None:
    async with db.connection() as conn, conn.transaction():
        await repo.finish(conn, request_id, final, reason, detail)


async def apply(request_id: str, e: Entry) -> Outcome:
    """EXECUTION=local: the effect of one request; a failure ends it as failed (the effect rolled back)."""
    try:
        if config.RESOURCE_MODE in ("unsafe", "unprotected") and e.garage_id == config.UNSAFE_GARAGE:
            return await _apply_unsafe(request_id, e)
        return await _apply_locked(request_id, e)
    except Exception as exc:  # noqa: BLE001 - the request ends as failed, the effect was rolled back
        final, reason, detail = "failed", "error", type(exc).__name__
        await finish(request_id, final, reason, detail)
        return final, reason, detail


async def settle_failed(request_id: str, effect_key: str, exc: BaseException) -> tuple[str, str | None]:
    """The Ray task failed for good. If the receiver accepted the effect before the failure, the stored
    decision stands; otherwise the request ends as failed (no effect, nothing to undo)."""
    log("entry.task_failed", id=request_id, error=type(exc).__name__, detail=str(exc)[:300])
    async with db.connection() as conn, conn.transaction():
        e = await repo.effect_decision(conn, effect_key)
        if e is not None:
            return ("done" if e["decision"] == "accepted" else "rejected"), e["reason"]
        await repo.finish(conn, request_id, "failed", "task-failed", type(exc).__name__)
    return "failed", "task-failed"


# ------------------------------------------------------------------ the effect receiver (O3.3)


async def receive_effect(effect_key: str, request_id: str, e: Entry) -> dict[str, Any]:
    """One transaction: protection from the repeat (the key), the change of the garage (`admit`) and the
    decision. A repeated delivery of the same key returns the stored decision and changes nothing."""
    st = queue.get()
    if config.RECEIVER_DELAY_MS:
        await asyncio.sleep(config.RECEIVER_DELAY_MS / 1000)  # O3.2 experiment: a slow receiver
    async with db.connection() as conn, conn.transaction():
        event_id = await repo.request_event_id(conn, request_id)
        if event_id is None:
            raise Problem(404, "entry-not-found", "Entry request not found")
        if event_id != effect_key:
            raise Problem(409, "effect-key-mismatch", "effect_key is not the event_id of the request")

        if not await repo.insert_effect(conn, effect_key, request_id):  # a repeat (or a concurrent twin)
            stored = await repo.effect_decision(conn, effect_key)
            st.effects_repeated += 1
            log("effect.repeated", effect_key=effect_key, request_id=request_id, decision=stored["decision"])
            return {"effect_key": effect_key, "request_id": request_id, "decision": stored["decision"],
                    "reason": stored["reason"], "repeated": True}

        final, reason, _ = await admit(conn, request_id, e)
        if final == "rejected":
            await repo.reject_effect(conn, effect_key, reason)
    st.effects_accepted += 1
    queue.committed(request_id)
    decision = "accepted" if final == "done" else "rejected"
    log("effect.accepted", effect_key=effect_key, request_id=request_id, decision=decision, reason=reason)
    return {"effect_key": effect_key, "request_id": request_id, "decision": decision,
            "reason": reason, "repeated": False}


# ------------------------------------------------------------------ the routes of the requests


def _same_request(row: dict[str, Any], e: Entry) -> bool:
    return (
        row["garage_id"] == e.garage_id
        and row["plate"] == e.plate
        and row["direction"] == e.direction
        and row["booking_id"] == e.booking_id
        and row["event_time"] == e.moment()
    )


def refusal() -> Problem | None:
    """503 while draining, 429 when the queue is full (the route repeats the check of queue/admission.py)."""
    st = queue.get()
    if st.draining:
        st.rejected_draining += 1
        return Problem(503, "shutting-down", "The service is shutting down",
                       "Accepted requests are being finished; send this one again later",
                       headers={"Retry-After": str(config.DRAIN_RETRY_AFTER_S)})
    if st.queue.qsize() + st.reserving >= config.QUEUE_CAPACITY:
        st.rejected_overload += 1
        return Problem(429, "queue-full", "The queue is full", "The request was not accepted; repeat it later",
                       headers={"Retry-After": "1"})
    return None


async def accept(e: Entry, received: int) -> tuple[dict[str, Any], dict[str, str]]:
    """Store the request and put it into the queue; the same event_id again is the same request.
    Returns (the request, headers of the answer)."""
    problem = refusal()
    if problem is not None:
        raise problem

    st = queue.get()
    st.reserving += 1  # holds a place in the queue while the row is inserted
    try:
        request_id = str(uuid.uuid4())
        async with db.connection() as conn, conn.transaction():
            if not await repo.garage_exists(conn, e.garage_id):
                raise Problem(404, "garage-not-found", "Garage not found", f"no garage {e.garage_id}")
            row = await repo.insert_request(conn, request_id, e.event_id, e.garage_id, e.plate, e.direction,
                                            e.moment(), e.booking_id)
            if row is None:  # the same event_id again: the same request, nothing is queued twice
                row = await repo.request_by_event(conn, e.event_id)
                if not _same_request(row, e):
                    raise Problem(409, "event-id-reused", "event_id belongs to another request",
                                  "The same event_id was sent with other fields")
                return view(row), {"Location": f"/v1/entries/{row['id']}", "Repeated-Request": "true"}

        queue.received(request_id, received)
        st.queue.put_nowait(queue.Job(request_id, e))  # a place was held: never QueueFull here
    finally:
        st.reserving -= 1

    return view(row), {"Location": f"/v1/entries/{request_id}"}


async def get(request_id: str) -> dict[str, Any]:
    async with db.connection() as conn:
        row = await repo.request(conn, request_id)
    if row is None:
        raise Problem(404, "entry-not-found", "Entry request not found")
    queue.delivered(request_id, row["state"] in FINAL)
    return view(row)


async def latest(garage_id: str | None, limit: int) -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await repo.latest_requests(conn, garage_id, limit)
    return {"items": [view(r) for r in rows]}


async def garage(garage_id: str) -> dict[str, Any]:
    async with db.connection() as conn, conn.transaction():
        # one snapshot: occupied and inside are read in the same REPEATABLE READ transaction
        g = await repo.garage_snapshot(conn, garage_id)
        if g is None:
            raise Problem(404, "garage-not-found", "Garage not found")
        held = await repo.reserved(conn, garage_id, datetime.now(UTC), list(config.EXCLUDED_LEVELS))
    return {
        "garage_id": garage_id,
        "spots": g["spots"],
        "occupied": g["occupied"],
        "inside": g["inside"],
        "reserved": held,
        "free_walk_in": max(0, g["spots"] - g["occupied"] - held),
        "invariant_ok": admission.invariant_ok(g["occupied"], g["inside"], g["spots"]),
        "mode": "unsafe" if config.RESOURCE_MODE in ("unsafe", "unprotected") and garage_id == config.UNSAFE_GARAGE
        and not queue.ray_mode() else "locked",
        "execution": config.EXECUTION,
    }
