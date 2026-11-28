"""SQL of long operations (the barrier, lab 4) and of the deduplication table of the consumers."""

from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb


async def live_entry(conn: AsyncConnection, booking_id: str) -> dict[str, Any] | None:
    """The entry operation of the booking that is not failed (pending, running or succeeded), if any."""
    cur = await conn.execute(
        "SELECT id, state FROM operation WHERE booking_id = %s AND kind = 'entry' AND state <> 'failed'",
        (booking_id,),
    )
    return await cur.fetchone()


async def insert_entry(conn: AsyncConnection, op_id: str, user_id: str, booking_id: str) -> dict[str, Any]:
    cur = await conn.execute(
        """INSERT INTO operation (id, user_id, kind, booking_id, state) VALUES (%s, %s, 'entry', %s, 'pending')
           RETURNING *""",
        (op_id, user_id, booking_id),
    )
    return await cur.fetchone()


async def get_own(conn: AsyncConnection, op_id: str, user_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM operation WHERE id = %s AND user_id = %s", (op_id, user_id))
    return await cur.fetchone()


async def get(conn: AsyncConnection, op_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM operation WHERE id = %s", (op_id,))
    return await cur.fetchone()


async def mark_running(conn: AsyncConnection, op_id: str) -> dict[str, Any] | None:
    """pending -> running; None if it is running already or final."""
    cur = await conn.execute(
        """UPDATE operation SET state = 'running', version = version + 1, updated_at = now()
           WHERE id = %s AND state = 'pending' RETURNING *""",
        (op_id,),
    )
    return await cur.fetchone()


async def mark_succeeded(conn: AsyncConnection, op_id: str, result: dict[str, Any]) -> None:
    await conn.execute(
        """UPDATE operation SET state = 'succeeded', version = version + 1, updated_at = now(), result = %s
           WHERE id = %s AND state IN ('pending', 'running')""",
        (Jsonb(result), op_id),
    )


async def mark_failed(conn: AsyncConnection, op_id: str, reason: str) -> None:
    await conn.execute(
        """UPDATE operation SET state = 'failed', version = version + 1, updated_at = now(), error = %s
           WHERE id = %s AND state IN ('pending', 'running')""",
        (reason, op_id),
    )


async def is_processed(conn: AsyncConnection, consumer: str, event_id: str) -> bool:
    cur = await conn.execute(
        "SELECT 1 FROM processed_message WHERE consumer = %s AND event_id = %s", (consumer, event_id)
    )
    return await cur.fetchone() is not None


async def mark_processed(conn: AsyncConnection, consumer: str, event_id: str) -> bool:
    """True if this delivery is the first to commit the event (the row was inserted now)."""
    cur = await conn.execute(
        "INSERT INTO processed_message (consumer, event_id) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING 1",
        (consumer, event_id),
    )
    return await cur.fetchone() is not None
