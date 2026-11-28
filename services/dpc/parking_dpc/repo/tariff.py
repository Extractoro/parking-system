"""SQL of the tariff resource (DPC lab 6): fence rows, tariffs, the history and its check."""

from typing import Any

from psycopg import AsyncConnection


def resource(garage_id: str) -> str:
    return f"tariff/{garage_id}"


async def has_tariff(conn: AsyncConnection, garage_id: str) -> bool:
    cur = await conn.execute("SELECT 1 FROM tariff WHERE garage_id = %s", (garage_id,))
    return await cur.fetchone() is not None


async def lock_fence(conn: AsyncConnection, garage_id: str) -> dict[str, Any]:
    """The fence row of the garage's tariff, created on first use, then locked FOR UPDATE."""
    await conn.execute("INSERT INTO fence (resource) VALUES (%s) ON CONFLICT DO NOTHING", (resource(garage_id),))
    cur = await conn.execute("SELECT generation, owner FROM fence WHERE resource = %s FOR UPDATE",
                             (resource(garage_id),))
    return await cur.fetchone()


async def register(conn: AsyncConnection, garage_id: str, generation: int, owner: str) -> None:
    await conn.execute("UPDATE fence SET generation = %s, owner = %s, updated_at = now() WHERE resource = %s",
                       (generation, owner, resource(garage_id)))


async def set_tariff(conn: AsyncConnection, garage_id: str, minor_per_hour: int, generation: int, owner: str) -> None:
    await conn.execute(
        """UPDATE tariff SET minor_per_hour = %s, generation = %s, owner = %s, updated_at = now()
           WHERE garage_id = %s""",
        (minor_per_hour, generation, owner, garage_id),
    )


async def add_history(conn: AsyncConnection, garage_id: str, minor: int | None, owner: str, generation: int,
                      accepted: bool, reason: str) -> int:
    cur = await conn.execute(
        """INSERT INTO tariff_history (garage_id, minor_per_hour, owner, generation, accepted, reason)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (garage_id, minor, owner, generation, accepted, reason),
    )
    return (await cur.fetchone())["id"]


async def tariffs(conn: AsyncConnection) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT t.garage_id, g.name, t.minor_per_hour, t.currency, t.generation, t.owner, t.updated_at,
                  f.generation AS registered_generation, f.owner AS registered_owner
           FROM tariff t JOIN garage g ON g.id = t.garage_id
           LEFT JOIN fence f ON f.resource = 'tariff/' || t.garage_id
           WHERE t.garage_id !~ '^t-'
           ORDER BY t.garage_id"""
    )
    return await cur.fetchall()


async def fences(conn: AsyncConnection) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT substr(resource, 8) AS garage_id, generation, owner, updated_at FROM fence
           WHERE resource LIKE 'tariff/%' AND resource !~ '^tariff/t-' ORDER BY resource"""
    )
    return await cur.fetchall()


async def history(conn: AsyncConnection, garage_id: str | None, limit: int) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT id, garage_id, minor_per_hour, owner, generation, accepted, reason, created_at
           FROM tariff_history
           WHERE %(g)s::text IS NULL OR garage_id = %(g)s
           ORDER BY id DESC LIMIT %(n)s""",
        {"g": garage_id, "n": limit},
    )
    return await cur.fetchall()


async def stale_accepted(conn: AsyncConnection, garage_id: str | None) -> list[dict[str, Any]]:
    """Accepted writes whose generation is below a generation registered for the same garage BEFORE them
    (by id: the order of the fence lock)."""
    cur = await conn.execute(
        """WITH h AS (
               SELECT *, max(generation) FILTER (WHERE reason = 'registered')
                         OVER (PARTITION BY garage_id ORDER BY id
                               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS registered
               FROM tariff_history WHERE %(g)s::text IS NULL OR garage_id = %(g)s)
           SELECT id, garage_id, minor_per_hour, owner, generation, reason, registered, created_at FROM h
           WHERE accepted AND reason <> 'registered' AND generation < registered
           ORDER BY id""",
        {"g": garage_id},
    )
    return await cur.fetchall()


async def last_accepted_with_tariff(conn: AsyncConnection, garage_id: str | None) -> list[dict[str, Any]]:
    """The last accepted write of every garage next to its current tariff."""
    cur = await conn.execute(
        """SELECT DISTINCT ON (h.garage_id) h.garage_id, h.id, h.minor_per_hour, h.owner, h.generation,
                  t.minor_per_hour AS t_minor, t.owner AS t_owner, t.generation AS t_generation
           FROM tariff_history h JOIN tariff t ON t.garage_id = h.garage_id
           WHERE h.accepted AND h.reason <> 'registered' AND (%(g)s::text IS NULL OR h.garage_id = %(g)s)
           ORDER BY h.garage_id, h.id DESC""",
        {"g": garage_id},
    )
    return await cur.fetchall()


async def history_counts(conn: AsyncConnection, garage_id: str | None) -> dict[str, Any]:
    cur = await conn.execute(
        """SELECT count(*) FILTER (WHERE reason <> 'registered') AS writes,
                  count(*) FILTER (WHERE NOT accepted) AS rejected,
                  count(*) FILTER (WHERE reason = 'registered') AS registrations
           FROM tariff_history WHERE %(g)s::text IS NULL OR garage_id = %(g)s""",
        {"g": garage_id},
    )
    return await cur.fetchone()
