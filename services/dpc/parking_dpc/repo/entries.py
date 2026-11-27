"""SQL of the barrier entries: requests, the garage occupancy, the entries themselves, the effects of lab 3.

The table booking belongs to Web; DPC only reads it (decision B2).
"""

from datetime import datetime
from typing import Any

from psycopg import AsyncConnection


async def close_lost(conn: AsyncConnection) -> int:
    cur = await conn.execute(
        """UPDATE entry_request SET state = 'failed', reason = 'lost-on-restart',
               detail = 'the process stopped before processing it', finished_at = now()
           WHERE state IN ('queued', 'processing')"""
    )
    return cur.rowcount


async def mark_processing(conn: AsyncConnection, request_id: str) -> None:
    await conn.execute("UPDATE entry_request SET state = 'processing', started_at = now() WHERE id = %s", (request_id,))


async def finish(conn: AsyncConnection, request_id: str, final: str, reason: str | None, detail: str | None) -> None:
    await conn.execute(
        "UPDATE entry_request SET state = %s, reason = %s, detail = %s, finished_at = now() WHERE id = %s",
        (final, reason, detail, request_id),
    )


async def lock_garage(conn: AsyncConnection, garage_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT spots, occupied FROM garage_state WHERE garage_id = %s FOR UPDATE", (garage_id,))
    return await cur.fetchone()


async def read_garage(conn: AsyncConnection, garage_id: str) -> dict[str, Any] | None:
    """Without a lock: the unsafe mode of O1.4 only."""
    cur = await conn.execute("SELECT spots, occupied FROM garage_state WHERE garage_id = %s", (garage_id,))
    return await cur.fetchone()


async def garage_exists(conn: AsyncConnection, garage_id: str) -> bool:
    cur = await conn.execute("SELECT 1 FROM garage_state WHERE garage_id = %s", (garage_id,))
    return await cur.fetchone() is not None


async def add_occupied(conn: AsyncConnection, garage_id: str, delta: int) -> None:
    await conn.execute("UPDATE garage_state SET occupied = occupied + %s WHERE garage_id = %s", (delta, garage_id))


async def set_occupied(conn: AsyncConnection, garage_id: str, value: int) -> None:
    """The unsafe mode of O1.4: writes a value computed in the application."""
    await conn.execute("UPDATE garage_state SET occupied = %s WHERE garage_id = %s", (value, garage_id))


async def insert_entry(conn: AsyncConnection, event_id: str, request_id: str, garage_id: str, plate: str,
                       direction: str, booking_id: str | None, event_time: datetime) -> None:
    await conn.execute(
        """INSERT INTO entry (event_id, request_id, garage_id, plate, direction, booking_id, event_time)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (event_id, request_id, garage_id, plate, direction, booking_id, event_time),
    )


async def inside(conn: AsyncConnection, garage_id: str, plate: str) -> int:
    """Entries minus exits of the plate in the garage."""
    cur = await conn.execute(
        """SELECT count(*) FILTER (WHERE direction = 'in') - count(*) FILTER (WHERE direction = 'out') AS n
           FROM entry WHERE garage_id = %s AND plate = %s""",
        (garage_id, plate),
    )
    return (await cur.fetchone())["n"]


async def booking(conn: AsyncConnection, booking_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        """SELECT bk.status, bk.plate, bk.from_hour, bk.expires_at, l.garage_id, l.id AS level_id
           FROM booking bk JOIN level l ON l.id = bk.level_id WHERE bk.id = %s""",
        (booking_id,),
    )
    return await cur.fetchone()


async def booking_entered(conn: AsyncConnection, booking_id: str) -> bool:
    cur = await conn.execute("SELECT 1 FROM entry WHERE booking_id = %s AND direction = 'in'", (booking_id,))
    return await cur.fetchone() is not None


RESERVED_SQL = """
    SELECT count(*) AS n
    FROM booking bk JOIN level l ON l.id = bk.level_id
    WHERE l.garage_id = %(garage)s AND NOT (l.id = ANY(%(excluded)s))
      AND bk.status = 'confirmed' AND bk.from_hour <= %(t)s AND %(t)s < bk.expires_at
      AND NOT EXISTS (SELECT 1 FROM entry e WHERE e.booking_id = bk.id AND e.direction = 'in')
"""


async def reserved(conn: AsyncConnection, garage_id: str, t: datetime, excluded: list[str]) -> int:
    """Unused bookings: confirmed bookings of the garage levels whose interval holds t, without an
    accepted entry."""
    cur = await conn.execute(RESERVED_SQL, {"garage": garage_id, "excluded": excluded, "t": t})
    return (await cur.fetchone())["n"]


async def effect_decision(conn: AsyncConnection, effect_key: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT decision, reason FROM effect WHERE effect_key = %s", (effect_key,))
    return await cur.fetchone()


async def insert_effect(conn: AsyncConnection, effect_key: str, request_id: str) -> bool:
    """True if this delivery stored the key first (ON CONFLICT DO NOTHING)."""
    cur = await conn.execute(
        """INSERT INTO effect (effect_key, request_id, decision) VALUES (%s, %s, 'accepted')
           ON CONFLICT (effect_key) DO NOTHING RETURNING effect_key""",
        (effect_key, request_id),
    )
    return await cur.fetchone() is not None


async def reject_effect(conn: AsyncConnection, effect_key: str, reason: str | None) -> None:
    await conn.execute(
        "UPDATE effect SET decision = 'rejected', reason = %s WHERE effect_key = %s", (reason, effect_key)
    )


async def request_event_id(conn: AsyncConnection, request_id: str) -> str | None:
    cur = await conn.execute("SELECT event_id FROM entry_request WHERE id = %s", (request_id,))
    row = await cur.fetchone()
    return row["event_id"] if row else None


async def insert_request(conn: AsyncConnection, request_id: str, event_id: str, garage_id: str, plate: str,
                         direction: str, event_time: datetime, booking_id: str | None) -> dict[str, Any] | None:
    """The new queued request, or None if the event_id is known already."""
    cur = await conn.execute(
        """INSERT INTO entry_request (id, event_id, garage_id, plate, direction, event_time, booking_id, state)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
           ON CONFLICT (event_id) DO NOTHING
           RETURNING *""",
        (request_id, event_id, garage_id, plate, direction, event_time, booking_id),
    )
    return await cur.fetchone()


async def request_by_event(conn: AsyncConnection, event_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM entry_request WHERE event_id = %s", (event_id,))
    return await cur.fetchone()


async def request(conn: AsyncConnection, request_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM entry_request WHERE id = %s", (request_id,))
    return await cur.fetchone()


async def latest_requests(conn: AsyncConnection, garage_id: str | None, limit: int) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT * FROM entry_request WHERE (%(g)s::text IS NULL OR garage_id = %(g)s)
           ORDER BY received_at DESC, id LIMIT %(n)s""",
        {"g": garage_id, "n": limit},
    )
    return await cur.fetchall()


async def garage_snapshot(conn: AsyncConnection, garage_id: str) -> dict[str, Any] | None:
    """spots, occupied and inside in one REPEATABLE READ snapshot (the caller's transaction)."""
    await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    cur = await conn.execute(
        """SELECT gs.spots, gs.occupied,
                  (SELECT count(*) FILTER (WHERE direction = 'in') - count(*) FILTER (WHERE direction = 'out')
                   FROM entry e WHERE e.garage_id = gs.garage_id) AS inside
           FROM garage_state gs WHERE gs.garage_id = %s""",
        (garage_id,),
    )
    return await cur.fetchone()
