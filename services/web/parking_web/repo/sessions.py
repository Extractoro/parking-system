"""SQL of users and login sessions (only sha256 of a token is stored)."""

from typing import Any

from psycopg import AsyncConnection


async def user_by_login(conn: AsyncConnection, login: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT id, login, role, password_hash FROM app_user WHERE login = %s", (login,))
    return await cur.fetchone()


async def create(conn: AsyncConnection, token_hash: str, user_id: str, ttl_h: float):
    """The new session row; returns its expires_at (now() + ttl_h hours, the database clock)."""
    cur = await conn.execute(
        """
        INSERT INTO session (token_hash, user_id, expires_at)
        VALUES (%s, %s, now() + %s * interval '1 hour')
        RETURNING expires_at
        """,
        (token_hash, user_id, ttl_h),
    )
    return (await cur.fetchone())["expires_at"]


async def delete(conn: AsyncConnection, token_hash: str) -> str | None:
    """Deletes the session; returns its user id, or None if there was none."""
    cur = await conn.execute("DELETE FROM session WHERE token_hash = %s RETURNING user_id", (token_hash,))
    row = await cur.fetchone()
    return row["user_id"] if row else None


async def user_of_live_session(conn: AsyncConnection, token_hash: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        """
        SELECT u.id, u.login, u.role
        FROM session s JOIN app_user u ON u.id = s.user_id
        WHERE s.token_hash = %s AND s.expires_at > now()
        """,
        (token_hash,),
    )
    return await cur.fetchone()


async def delete_expired(conn: AsyncConnection, batch: int) -> int:
    cur = await conn.execute(
        """
        DELETE FROM session WHERE ctid IN (
            SELECT ctid FROM session WHERE expires_at <= now() LIMIT %s
        )
        """,
        (batch,),
    )
    return cur.rowcount
