"""SQL of the transactional outbox: insert in the caller's transaction, take a batch, mark it published."""

from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb


async def insert(conn: AsyncConnection, event: dict[str, Any], topic: str) -> None:
    """A ready envelope (key = subject) inside the caller's transaction."""
    await conn.execute(
        "INSERT INTO outbox (id, topic, msg_key, type, payload) VALUES (%s, %s, %s, %s, %s)",
        (event["id"], topic, event["subject"], event["type"], Jsonb(event)),
    )


async def lock_unpublished(conn: AsyncConnection, limit: int) -> list[dict[str, Any]]:
    """The oldest unpublished rows; SKIP LOCKED lets a second publisher take other rows instead of waiting."""
    cur = await conn.execute(
        """SELECT id, topic, msg_key, type, payload FROM outbox
           WHERE published_at IS NULL ORDER BY seq LIMIT %s FOR UPDATE SKIP LOCKED""",
        (limit,),
    )
    return await cur.fetchall()


async def mark_published(conn: AsyncConnection, ids: list[str]) -> None:
    await conn.execute("UPDATE outbox SET published_at = now() WHERE id = ANY(%s)", (ids,))
