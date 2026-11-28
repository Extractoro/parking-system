"""SQL of the notification feed: the per-user counter notification_seq and the rows of notification."""

from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb


async def lock_counter(conn: AsyncConnection, user_id: str) -> None:
    """Create the counter row if needed and lock it: positions of one user are taken one after another."""
    await conn.execute(
        "INSERT INTO notification_seq (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING", (user_id,)
    )
    await conn.execute("SELECT last_position FROM notification_seq WHERE user_id = %s FOR UPDATE", (user_id,))


async def has_source(conn: AsyncConnection, user_id: str, source_event_id: str) -> bool:
    cur = await conn.execute(
        "SELECT position FROM notification WHERE user_id = %s AND source_event_id = %s", (user_id, source_event_id)
    )
    return await cur.fetchone() is not None


async def next_position(conn: AsyncConnection, user_id: str) -> int:
    cur = await conn.execute(
        "UPDATE notification_seq SET last_position = last_position + 1 WHERE user_id = %s RETURNING last_position",
        (user_id,),
    )
    return (await cur.fetchone())["last_position"]


async def insert(conn: AsyncConnection, user_id: str, position: int, notification_id: str, type_: str,
                 payload: dict[str, Any], source_event_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        """INSERT INTO notification (user_id, position, id, type, payload, source_event_id)
           VALUES (%s, %s, %s, %s, %s, %s)
           RETURNING id, position, type, payload, created_at""",
        (user_id, position, notification_id, type_, Jsonb(payload), source_event_id),
    )
    return await cur.fetchone()


async def after(conn: AsyncConnection, user_id: str, position: int, n: int) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT id, position, type, payload, created_at FROM notification
           WHERE user_id = %s AND position > %s ORDER BY position LIMIT %s""",
        (user_id, position, n),
    )
    return await cur.fetchall()


async def head(conn: AsyncConnection, user_id: str) -> int:
    cur = await conn.execute("SELECT last_position FROM notification_seq WHERE user_id = %s", (user_id,))
    row = await cur.fetchone()
    return row["last_position"] if row else 0
