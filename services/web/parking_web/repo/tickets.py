"""SQL of one-time WebSocket tickets (lab 5): create, redeem (one UPDATE), clean up."""

from typing import Any

from psycopg import AsyncConnection


async def insert(conn: AsyncConnection, ticket_hash: str, user_id: str, session_hash: str, ttl_s: int):
    """The new ticket; returns its expires_at (now() + ttl_s seconds, the database clock)."""
    cur = await conn.execute(
        """INSERT INTO ws_ticket (ticket_hash, user_id, session_token_hash, expires_at)
           VALUES (%s, %s, %s, now() + %s * interval '1 second') RETURNING expires_at""",
        (ticket_hash, user_id, session_hash, ttl_s),
    )
    return (await cur.fetchone())["expires_at"]


async def redeem(conn: AsyncConnection, ticket_hash: str) -> dict[str, Any] | None:
    """Marks a valid unused ticket of a live session used; returns the user, the session and its end."""
    cur = await conn.execute(
        """UPDATE ws_ticket t SET used_at = now()
           FROM session s
           WHERE t.ticket_hash = %s AND t.used_at IS NULL AND t.expires_at > now()
             AND s.token_hash = t.session_token_hash AND s.expires_at > now()
           RETURNING t.user_id, t.session_token_hash, s.expires_at AS session_expires_at""",
        (ticket_hash,),
    )
    return await cur.fetchone()


async def delete_expired(conn: AsyncConnection, batch: int) -> int:
    cur = await conn.execute(
        """DELETE FROM ws_ticket WHERE ticket_hash IN (
               SELECT ticket_hash FROM ws_ticket WHERE expires_at <= now() - interval '1 minute' LIMIT %s
           )""",
        (batch,),
    )
    return cur.rowcount
