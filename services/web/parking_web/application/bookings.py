"""Bookings of C09: create (inside the transaction of the idempotency key), list, one booking, the plate
change with a version, the cancellation.

Invariants (card C09):
  1) in every hour the bookings of a level do not exceed its spots;
  2) a booking of N hours takes all N hours or none.
Both hold because checking and changing every hour and inserting the booking happen in ONE
transaction, and the answer 201 is sent only after COMMIT. A retry with the same Idempotency-Key
gets the stored answer and books nothing again (application/idempotency.py).
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from parking_common import db
from parking_common.problems import Problem

from .. import config
from ..domain import booking, cursor, events, rules
from ..domain import notifications as kinds
from ..domain.timefmt import local_iso, local_short
from ..messaging import outbox
from ..repo import bookings as repo
from . import notifications
from .idempotency import Outcome


def to_json(row: dict[str, Any]) -> dict[str, Any]:
    tz = row["tz"]
    return {
        "id": row["id"],
        "level_id": row["level_id"],
        "garage_id": row["garage_id"],
        "plate": row["plate"],
        "from_hour": local_iso(row["from_hour"], tz),
        "to_hour": local_iso(row["expires_at"], tz),
        "hours": row["hours"],
        "spot_type": row["spot_type"],
        "tariff_minor_per_hour": row["tariff_minor_per_hour"],
        "price_minor": row["price_minor"],
        "currency": row["currency"],
        "status": booking.status(row["status"], row["entered_at"]),
        "version": row["version"],
        "created_at": local_iso(row["created_at"], tz),
        "expires_at": local_iso(row["expires_at"], tz),
    }


def etag(version: int) -> str:
    return f'"{version}"'


def not_found() -> Problem:
    # the id is not echoed back: it is user input of any length
    return Problem(404, "booking-not-found", "Booking not found", "No booking with this id for this user")


def _no_free_spots(hour: datetime, tz: str, spot_type: str = "regular") -> Problem:
    at = local_iso(hour, tz)
    what = "No free EV spots" if spot_type == "ev" else "No free spots"
    return Problem(409, "no-free-spots", "No free spots", f"{what} at {at}", hour=at, spot_type=spot_type)


def _invalid(field: str, message: str) -> Problem:
    return Problem(422, "invalid-request", "Invalid request data", errors=[{"field": field, "message": message}])


async def _reserve_hours(conn: AsyncConnection, level_id: str, start: datetime, end: datetime, hours: int, tz: str,
                         spot_type: str = "regular") -> None:
    """Take one spot of `spot_type` in every hour of [start, end) or raise 409; the caller's transaction
    rolls back. The same algorithm for both pools, each in its own table."""
    await repo.add_missing_hours(conn, spot_type, level_id, start, end)

    # the mode without protection touches only the test level of the experiment (migration 902)
    if config.INVARIANT_MODE == "unprotected" and level_id == config.UNPROTECTED_LEVEL and spot_type == "regular":
        await _reserve_unprotected(conn, level_id, start, end, tz)
        return

    rows = await repo.lock_hours(conn, spot_type, level_id, start, end)
    full = next((r["hour"] for r in rows if r["free"] == 0), None)
    if full is not None:
        raise _no_free_spots(full, tz, spot_type)

    taken = await repo.take_hours(conn, spot_type, level_id, start, end)
    if taken != hours:  # all hours or none (invariant 2): never commit a partial change
        raise RuntimeError(f"reserved {taken} of {hours} hours")


async def _reserve_unprotected(conn: AsyncConnection, level_id: str, start: datetime, end: datetime, tz: str) -> None:
    """INVARIANT_MODE=unprotected - for the comparison experiment only, on the test level.
    Read without a lock, then write back a value computed in the application (lost update):
    two concurrent requests both see free = 1 and both write 0, so a 1-spot hour gets two bookings."""
    rows = await repo.read_hours_unlocked(conn, level_id, start, end)
    full = next((r["hour"] for r in rows if r["free"] == 0), None)
    if full is not None:
        raise _no_free_spots(full, tz)
    await asyncio.sleep(0.05)  # widens the window between the check and the write
    for r in rows:
        await repo.write_hour_free(conn, level_id, r["hour"], r["free"] - 1)


async def create(conn: AsyncConnection, level_id: str, from_hour: datetime | None, hours: int, plate: str,
                 spot_type: str, user_id: str, ev_allowed: bool = False) -> Outcome:
    """The operation itself; runs inside the transaction of the idempotency key. Without from_hour the booking
    starts at the current hour (whole-hour zones: the same instant in the zone of the garage)."""
    if spot_type == "ev" and not ev_allowed:
        raise _invalid("body.spot_type", "EV spots cannot be booked yet (the feature is turned off)")
    start = (from_hour or rules.current_hour(datetime.now(UTC))).astimezone(UTC)
    end = start + timedelta(hours=hours)
    booking_id = str(uuid.uuid4())

    # the time rule is a pure function; the server clock is its parameter
    reason = rules.booking_start_error(start, datetime.now(UTC))
    if reason:
        raise _invalid("body.from_hour", reason)

    level = await repo.level_for_booking(conn, level_id)
    if level is None:
        raise Problem(404, "level-not-found", "Level not found", f"No level {level_id!r}")
    if level["closed"]:
        raise Problem(409, "level-closed", "Level is closed", "The level takes no new bookings")

    await _reserve_hours(conn, level_id, start, end, hours, level["tz"], spot_type)

    tariff = level["minor_per_hour"]  # the tariff at booking time is kept in the booking
    await repo.insert(conn, booking_id, user_id, level_id, plate, start, hours, tariff,
                      booking.price_minor(tariff, hours), level["currency"], end, spot_type)
    # the event in the same transaction (transactional outbox); the publisher sends it to domain-events
    # schema 2 (lab 6): + schema_version, spot_type; a handler of schema 1 ignores both
    await outbox.add_event(conn, events.BOOKING_CREATED, booking_id, 1, {
        "schema_version": events.SCHEMA_VERSION,
        "user_id": user_id,
        "level_id": level_id,
        "from_hour": events.utc_ms(start),
        "hours": hours,
        "spot_type": spot_type,
    })
    # lab 5: «Місце підтверджено» in the same transaction (source event = the booking, so a replay of the
    # idempotency key, which does not run this function again, gives no second notification either)
    await notifications.add_notification(conn, user_id, kinds.BOOKING_CONFIRMED, {
        "text": booking.confirmed_text(spot_type, level["garage_name"], level["level_name"],
                                       local_short(start, level["tz"]), hours, plate),
        "booking_id": booking_id,
    }, booking_id)
    row = await repo.get(conn, booking_id)
    # 201 leaves the server only after the COMMIT in idempotency.execute
    return Outcome(201, to_json(row), {"Location": f"/v1/bookings/{booking_id}", "ETag": etag(row["version"])})


async def page(user_id: str, cursor_value: str | None, limit: int) -> dict[str, Any]:
    """Own bookings, newest first; `cursor_value` is next_cursor of the previous page."""
    try:
        after = cursor.decode(cursor_value) if cursor_value is not None else None
    except cursor.InvalidCursor:
        raise Problem(400, "invalid-cursor", "Invalid cursor", "Use next_cursor of the previous page as is") from None
    async with db.connection() as conn, conn.transaction():
        rows = await repo.list_own(conn, user_id, after, limit + 1)
    items, more = rows[:limit], len(rows) > limit
    last = items[-1] if items else None
    return {
        "items": [to_json(r) for r in items],
        "next_cursor": cursor.encode(last["created_at"], last["id"]) if more and last else None,
    }


async def get_own(booking_id: str, user_id: str) -> dict[str, Any]:
    """Someone else's booking and a missing one give the same 404: the owner is part of the query.
    The id may also be the short id (the first 8 hex digits of the uuid, as the client shows it):
    it is looked up among the OWN bookings only, and two own bookings with the same short id (a chance
    of about 1 in 4 billion) give 404 too rather than a guess."""
    short = booking.short_id(booking_id)
    async with db.connection() as conn, conn.transaction():
        if short:
            rows = await repo.find_own_by_short_id(conn, short, user_id)
            row = rows[0] if len(rows) == 1 else None
        else:
            row = await repo.get_own(conn, booking_id, user_id)
    if row is None:
        raise not_found()
    return row


async def change_plate(booking_id: str, user_id: str, plate: str, version: int) -> dict[str, Any]:
    """ONE UPDATE with the version from If-Match; another version -> 412; not 'confirmed' -> 409;
    missing or foreign -> 404."""
    async with db.connection() as conn, conn.transaction():
        changed = await repo.update_plate(conn, booking_id, user_id, plate, version)
        row = await repo.get_own(conn, booking_id, user_id)

    if changed:
        return row
    # 0 rows changed: the reason is found from the current state
    if row is None:
        raise not_found()
    if row["version"] != version:
        raise Problem(412, "version-mismatch", "Booking has changed",
                      "The booking was changed after you read it; read it again",
                      headers={"ETag": etag(row["version"])})
    raise Problem(409, "booking-not-modifiable", "Booking cannot be changed",
                  f"Only a confirmed booking can be changed; this one is {row['status']}")


async def cancel(booking_id: str, user_id: str) -> dict[str, Any]:
    """Cancel is safe to repeat: a cancelled booking answers 200 with its state and frees nothing.
    One transaction: lock the booking row, then the hour rows in hour order (as booking does)."""
    async with db.connection() as conn, conn.transaction():
        b = await repo.lock_own_for_cancel(conn, booking_id, user_id)
        if b is None:
            raise not_found()
        if b["status"] == "confirmed":
            if not b["not_started"]:
                raise Problem(409, "booking-started", "Booking has already started",
                              "Only a booking whose interval has not started yet can be cancelled")
            # the hours go back to the pool they were taken from
            await repo.give_back_hours(conn, b["spot_type"], b["level_id"], b["from_hour"], b["expires_at"])
            await repo.mark_cancelled(conn, booking_id)
        elif b["status"] != "cancelled":
            raise Problem(409, "booking-not-cancellable", "Booking cannot be cancelled", f"The booking is {b['status']}")
        # cancelled before: nothing is freed again, the answer is the current state
        return await repo.get(conn, booking_id)
