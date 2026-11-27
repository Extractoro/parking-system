"""Long operation of C09 (Web lab 4): open the barrier by a booking.

The request only records the intent: ONE transaction inserts the operation (pending) and the event
entry.requested into the outbox, and 202 leaves after COMMIT. The publisher sends the event to Kafka,
the worker calls the barrier simulator and commits the result (succeeded / failed), the relay passes
an opened barrier to DPC as an entry. The route never calls the simulator nor the broker.

Checks, in this order, inside the transaction that holds the booking row (FOR UPDATE, so two keys of
one booking and a cancellation are serialised): own booking (else 404, as any foreign booking),
status confirmed (409 booking-not-active), no accepted entry in DPC and no succeeded operation
(409 already-entered), no operation in progress (409 entry-in-progress), now inside
[from_hour, from_hour + hours) - the pure rule rules.can_enter with the server clock (409 outside-interval).
A retry with the same key returns the stored 202 with the same operation (application/idempotency.py).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from psycopg import AsyncConnection

from parking_common import db
from parking_common.problems import Problem

from ..domain import events, rules
from ..messaging import outbox
from ..repo import bookings
from ..repo import operations as repo
from .idempotency import Outcome

RETRY_AFTER_S = 2
FINAL = ("succeeded", "failed")


def view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "booking_id": row["booking_id"],
        "state": row["state"],
        "status": row["state"],  # the same value under the name of the kit contract (PC-13)
        "version": row["version"],
        "result": row["result"],
        "error": row["error"],
        "created_at": events.utc_ms(row["created_at"]),
        "updated_at": events.utc_ms(row["updated_at"]),
    }


async def start_entry(conn: AsyncConnection, booking_id: str, user_id: str) -> Outcome:
    b = await bookings.lock_own_for_entry(conn, booking_id, user_id)
    if b is None:
        raise Problem(404, "booking-not-found", "Booking not found", "No booking with this id for this user")
    if b["status"] != "confirmed":
        raise Problem(409, "booking-not-active", "Booking is not active", f"The booking is {b['status']}")

    live = await repo.live_entry(conn, booking_id)
    if b["entered"] or (live and live["state"] == "succeeded"):
        raise Problem(409, "already-entered", "Already entered", "The barrier was already opened for this booking")
    if live is not None:
        raise Problem(409, "entry-in-progress", "Entry is in progress",
                      "The barrier is being opened for this booking; follow the operation",
                      headers={"Location": f"/v1/operations/{live['id']}"}, operation_id=live["id"])
    if not rules.can_enter(b["from_hour"], b["hours"], datetime.now(UTC)):
        raise Problem(409, "outside-interval", "Outside the booked interval",
                      "Entry is possible only inside the booked hours")

    op_id = str(uuid.uuid4())
    op = await repo.insert_entry(conn, op_id, user_id, booking_id)
    # schema 2 (lab 6): + schema_version, spot_type (the worker of schema 1 ignores them)
    await outbox.add_event(conn, events.ENTRY_REQUESTED, booking_id, b["version"], {
        "schema_version": events.SCHEMA_VERSION,
        "operation_id": op_id,
        "user_id": user_id,
        "garage_id": b["garage_id"],
        "plate": b["plate"],
        "spot_type": b["spot_type"],
    })
    # 202 leaves the server only after the COMMIT in idempotency.execute
    return Outcome(202, view(op), {"Location": f"/v1/operations/{op_id}", "Retry-After": str(RETRY_AFTER_S)})


async def get_own(op_id: str, user_id: str) -> dict[str, Any]:
    """Only the owner: a foreign operation and a missing one give the same 404."""
    async with db.connection() as conn, conn.transaction():
        row = await repo.get_own(conn, op_id, user_id)
    if row is None:
        raise Problem(404, "operation-not-found", "Operation not found", "No operation with this id for this user")
    return row
