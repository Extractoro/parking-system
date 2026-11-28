"""SQL of idempotency keys: the advisory lock of a key, the stored answer, the cleanup."""

from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb


async def try_lock(conn: AsyncConnection, name: str) -> bool:
    """pg_try_advisory_xact_lock: held until the end of the transaction, released by a crash too."""
    cur = await conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS taken", (name,))
    return (await cur.fetchone())["taken"]


async def stored(conn: AsyncConnection, user_id: str, operation: str, key: str) -> dict[str, Any] | None:
    cur = await conn.execute(
        """
            SELECT request_hash, response_status, response_body, response_headers
            FROM idempotency_key
            WHERE user_id = %s AND operation = %s AND key = %s AND expires_at > now()
            """,
        (user_id, operation, key),
    )
    return await cur.fetchone()


async def store(conn: AsyncConnection, user_id: str, operation: str, key: str, req_hash: str, status: int,
                body: dict[str, Any], headers: dict[str, str], ttl_h: int) -> None:
    """An expired row of the same key (not deleted yet) is replaced."""
    await conn.execute(
        """
            INSERT INTO idempotency_key (user_id, operation, key, request_hash, state, response_status,
                                         response_body, response_headers, expires_at)
            VALUES (%s, %s, %s, %s, 'completed', %s, %s, %s, now() + make_interval(hours => %s))
            ON CONFLICT (user_id, operation, key) DO UPDATE SET
                request_hash = EXCLUDED.request_hash, state = EXCLUDED.state,
                response_status = EXCLUDED.response_status, response_body = EXCLUDED.response_body,
                response_headers = EXCLUDED.response_headers, created_at = now(),
                expires_at = EXCLUDED.expires_at
            """,
        (user_id, operation, key, req_hash, status, Jsonb(body), Jsonb(headers), ttl_h),
    )


async def delete_expired(conn: AsyncConnection, batch: int) -> int:
    cur = await conn.execute(
        """
        DELETE FROM idempotency_key WHERE ctid IN (
            SELECT ctid FROM idempotency_key WHERE expires_at < now() LIMIT %s
        )
        """,
        (batch,),
    )
    return cur.rowcount
