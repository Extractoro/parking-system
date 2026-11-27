"""SQL of bookings and of the free spots per hour (level_hour, level_hour_ev). No decisions here."""

from datetime import datetime
from typing import Any

from psycopg import AsyncConnection

BOOKING_SELECT = """
    SELECT b.id, b.user_id, b.level_id, l.garage_id, g.tz, b.plate, b.from_hour, b.hours,
           b.tariff_minor_per_hour, b.price_minor, b.currency, b.status, b.version, b.created_at, b.expires_at,
           COALESCE(b.spot_type, 'regular') AS spot_type, e.event_time AS entered_at
    FROM booking b JOIN level l ON l.id = b.level_id JOIN garage g ON g.id = l.garage_id
    LEFT JOIN entry e ON e.booking_id = b.id AND e.direction = 'in'
"""
# entered (decision B3): an accepted entry of DPC by this booking, read from its table `entry`, never
# written by Web. entry has at most one 'in' row per booking (unique index), so the LEFT JOIN does not
# multiply rows and the list order and cursor stay the same.
# spot_type (lab 6): a row inserted by version N before the backfill has NULL; it was a regular spot.

# lab 6: the pool of each spot type - the table of free spots per hour and the capacity column of level.
# Regular spots keep level_hour / level.spots unchanged; EV spots have their own level_hour_ev / level.ev_spots.
# Fixed strings, never user input, so they may go into the SQL text.
POOLS = {"regular": ("level_hour", "spots"), "ev": ("level_hour_ev", "ev_spots")}


async def level_for_booking(conn: AsyncConnection, level_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        """
        SELECT l.id, l.closed, t.minor_per_hour, t.currency, g.tz, g.name AS garage_name, l.name AS level_name
        FROM level l JOIN garage g ON g.id = l.garage_id JOIN tariff t ON t.garage_id = l.garage_id
        WHERE l.id = %s
        """,
        (level_id,),
    )
    return await cur.fetchone()


async def add_missing_hours(conn: AsyncConnection, spot_type: str, level_id: str, start: datetime,
                            end: datetime) -> None:
    """Rows of hours nobody booked yet: free = spots (ev_spots) of the level."""
    table, capacity = POOLS[spot_type]
    await conn.execute(
        f"""
        INSERT INTO {table} (level_id, hour, free)
        SELECT l.id, h, l.{capacity}
        FROM level l, generate_series(%(start)s::timestamptz, %(end)s::timestamptz - interval '1 hour', interval '1 hour') h
        WHERE l.id = %(level)s
        ON CONFLICT (level_id, hour) DO NOTHING
        """,
        {"level": level_id, "start": start, "end": end},
    )


async def lock_hours(conn: AsyncConnection, spot_type: str, level_id: str, start: datetime,
                     end: datetime) -> list[dict[str, Any]]:
    """Lock the rows in ONE fixed order (by hour): two overlapping multi-hour bookings never wait
    for each other crosswise, so there is no deadlock. Other bookings of these hours wait here."""
    table = POOLS[spot_type][0]
    cur = await conn.execute(
        f"""
        SELECT hour, free FROM {table}
        WHERE level_id = %s AND hour >= %s AND hour < %s
        ORDER BY hour
        FOR UPDATE
        """,
        (level_id, start, end),
    )
    return await cur.fetchall()


async def take_hours(conn: AsyncConnection, spot_type: str, level_id: str, start: datetime, end: datetime) -> int:
    """free - 1 in every hour that still has a free spot; returns the number of hours changed."""
    table = POOLS[spot_type][0]
    cur = await conn.execute(
        f"UPDATE {table} SET free = free - 1 WHERE level_id = %s AND hour >= %s AND hour < %s AND free > 0",
        (level_id, start, end),
    )
    return cur.rowcount


async def read_hours_unlocked(conn: AsyncConnection, level_id: str, start: datetime,
                              end: datetime) -> list[dict[str, Any]]:
    """INVARIANT_MODE=unprotected only: the regular hours read without a lock."""
    cur = await conn.execute(
        "SELECT hour, free FROM level_hour WHERE level_id = %s AND hour >= %s AND hour < %s ORDER BY hour",
        (level_id, start, end),
    )
    return await cur.fetchall()


async def write_hour_free(conn: AsyncConnection, level_id: str, hour: datetime, free: int) -> None:
    """INVARIANT_MODE=unprotected only: writes a value computed in the application (lost update)."""
    await conn.execute("UPDATE level_hour SET free = %s WHERE level_id = %s AND hour = %s", (free, level_id, hour))


async def insert(conn: AsyncConnection, booking_id: str, user_id: str, level_id: str, plate: str, start: datetime,
                 hours: int, tariff: int, price: int, currency: str, end: datetime, spot_type: str) -> None:
    await conn.execute(
        """
        INSERT INTO booking (id, user_id, level_id, plate, from_hour, hours, tariff_minor_per_hour,
                             price_minor, currency, status, expires_at, spot_type)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'confirmed', %s, %s)
        """,
        (booking_id, user_id, level_id, plate, start, hours, tariff, price, currency, end, spot_type),
    )


async def get(conn: AsyncConnection, booking_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(BOOKING_SELECT + " WHERE b.id = %s", (booking_id,))
    return await cur.fetchone()


async def get_own(conn: AsyncConnection, booking_id: str, user_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(BOOKING_SELECT + " WHERE b.id = %s AND b.user_id = %s", (booking_id, user_id))
    return await cur.fetchone()


async def find_own_by_short_id(conn: AsyncConnection, short: str, user_id: str) -> list[dict[str, Any]]:
    """At most 2 own bookings whose id starts with the 8 hex digits `short`."""
    cur = await conn.execute(
        BOOKING_SELECT + " WHERE b.id LIKE %s AND b.user_id = %s LIMIT 2",
        (short + "-%", user_id),
    )
    return await cur.fetchall()


async def list_own(conn: AsyncConnection, user_id: str, after: tuple[datetime, str] | None,
                   n: int) -> list[dict[str, Any]]:
    """Own bookings, newest first: ORDER BY created_at DESC, id DESC, keyset pagination after `after`."""
    query = BOOKING_SELECT + " WHERE b.user_id = %(user)s"
    params: dict[str, Any] = {"user": user_id, "n": n}
    if after is not None:
        query += " AND (b.created_at, b.id) < (%(t)s, %(id)s)"
        params.update(t=after[0], id=after[1])
    query += " ORDER BY b.created_at DESC, b.id DESC LIMIT %(n)s"
    cur = await conn.execute(query, params)
    return await cur.fetchall()


async def update_plate(conn: AsyncConnection, booking_id: str, user_id: str, plate: str, version: int) -> bool:
    """ONE conditional UPDATE: own, this version, still confirmed. True if a row changed."""
    cur = await conn.execute(
        """
        UPDATE booking SET plate = %s, version = version + 1
        WHERE id = %s AND user_id = %s AND version = %s AND status = 'confirmed'
        RETURNING id
        """,
        (plate, booking_id, user_id, version),
    )
    return await cur.fetchone() is not None


async def lock_own_for_cancel(conn: AsyncConnection, booking_id: str, user_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        """
        SELECT level_id, from_hour, expires_at, status, from_hour > now() AS not_started,
               COALESCE(spot_type, 'regular') AS spot_type
        FROM booking WHERE id = %s AND user_id = %s
        FOR UPDATE
        """,
        (booking_id, user_id),
    )
    return await cur.fetchone()


async def give_back_hours(conn: AsyncConnection, spot_type: str, level_id: str, start: datetime,
                          end: datetime) -> None:
    """free + 1 in every hour of the interval, in the pool the hours were taken from; rows locked in hour order."""
    table = POOLS[spot_type][0]
    hours = (level_id, start, end)
    await conn.execute(
        f"SELECT hour FROM {table} WHERE level_id = %s AND hour >= %s AND hour < %s ORDER BY hour FOR UPDATE",
        hours,
    )
    await conn.execute(f"UPDATE {table} SET free = free + 1 WHERE level_id = %s AND hour >= %s AND hour < %s", hours)


async def mark_cancelled(conn: AsyncConnection, booking_id: str) -> None:
    await conn.execute("UPDATE booking SET status = 'cancelled', version = version + 1 WHERE id = %s", (booking_id,))


async def lock_own_for_entry(conn: AsyncConnection, booking_id: str, user_id: str) -> dict[str, Any] | None:
    """The booking row of the barrier operation, locked (FOR UPDATE OF b), with whether DPC has its entry."""
    cur = await conn.execute(
        """
        SELECT b.id, b.version, b.status, b.plate, b.from_hour, b.hours, l.garage_id,
               COALESCE(b.spot_type, 'regular') AS spot_type,
               EXISTS (SELECT 1 FROM entry e WHERE e.booking_id = b.id AND e.direction = 'in') AS entered
        FROM booking b JOIN level l ON l.id = b.level_id
        WHERE b.id = %s AND b.user_id = %s
        FOR UPDATE OF b
        """,
        (booking_id, user_id),
    )
    return await cur.fetchone()


async def ending_soon(conn: AsyncConnection, window_min: int) -> list[dict[str, Any]]:
    """Confirmed bookings that end within window_min minutes and have no «ends soon» notification yet."""
    cur = await conn.execute(
        """SELECT b.id, b.user_id, b.plate, b.expires_at, g.tz, g.name AS garage_name, l.name AS level_name
           FROM booking b JOIN level l ON l.id = b.level_id JOIN garage g ON g.id = l.garage_id
           WHERE b.status = 'confirmed' AND b.expires_at > now()
             AND b.expires_at <= now() + %s * interval '1 minute'
             AND NOT EXISTS (SELECT 1 FROM notification n
                             WHERE n.user_id = b.user_id AND n.source_event_id = b.id || ':ending')
           ORDER BY b.expires_at LIMIT 500""",
        (window_min,),
    )
    return await cur.fetchall()
