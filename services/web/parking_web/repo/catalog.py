"""SQL of the catalog: garages with levels and tariff, free spots of the hours of a local day, closing a level."""

from datetime import date
from typing import Any

from psycopg import AsyncConnection


async def garages_with_levels(conn: AsyncConnection) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """
        SELECT g.id, g.name, g.tz, t.minor_per_hour, t.currency,
               l.id AS level_id, l.name AS level_name, l.spots, l.ev_spots, l.closed
        FROM garage g
        JOIN tariff t ON t.garage_id = g.id
        LEFT JOIN level l ON l.garage_id = g.id
        ORDER BY g.id, l.id
        """
    )
    return await cur.fetchall()


async def level(conn: AsyncConnection, level_id: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        "SELECT l.id, l.garage_id, l.spots, l.ev_spots, l.closed, g.tz FROM level l JOIN garage g ON g.id = l.garage_id WHERE l.id = %s",
        (level_id,),
    )
    return await cur.fetchone()


async def day_hours(conn: AsyncConnection, level: dict[str, Any], day: date) -> list[dict[str, Any]]:
    """Every hour of the local `day` in the zone of the level's garage (23 or 25 on clock changes);
    an hour without a row has free = spots (ev_spots)."""
    cur = await conn.execute(
        """
        SELECT h.hour, COALESCE(lh.free, %(spots)s) AS free, COALESCE(ev.free, %(ev_spots)s) AS ev_free
        FROM generate_series(
                 (%(day)s::date)::timestamp AT TIME ZONE %(tz)s,
                 ((%(day)s::date + 1)::timestamp AT TIME ZONE %(tz)s) - interval '1 hour',
                 interval '1 hour') AS h(hour)
        LEFT JOIN level_hour lh ON lh.level_id = %(level)s AND lh.hour = h.hour
        LEFT JOIN level_hour_ev ev ON ev.level_id = %(level)s AND ev.hour = h.hour
        ORDER BY h.hour
        """,
        {"spots": level["spots"], "ev_spots": level["ev_spots"], "day": day, "tz": level["tz"], "level": level["id"]},
    )
    return await cur.fetchall()


async def set_level_closed(conn: AsyncConnection, level_id: str, closed: bool) -> dict[str, Any] | None:
    cur = await conn.execute(
        "UPDATE level SET closed = %s WHERE id = %s RETURNING id, garage_id, name, spots, ev_spots, closed",
        (closed, level_id),
    )
    return await cur.fetchone()
