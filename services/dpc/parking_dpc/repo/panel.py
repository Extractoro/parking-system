"""SQL of the panel of the streaming job (DPC lab 5): the run settings and its finalized windows."""

from typing import Any

from psycopg import AsyncConnection


async def run(conn: AsyncConnection, run_id: str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM panel_run WHERE run_id = %s", (run_id,))
    return await cur.fetchone()


async def windows(conn: AsyncConnection, run_id: str) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT garage_id, window_start, window_end, entries, exits, batch_id, written_at
             FROM panel_window WHERE run_id = %s ORDER BY window_start, garage_id""",
        (run_id,),
    )
    return await cur.fetchall()


async def runs(conn: AsyncConnection, limit: int) -> list[dict[str, Any]]:
    """The runs of the streaming job, newest first, with the number of their finalized windows."""
    cur = await conn.execute(
        """SELECT r.run_id, r.topic, r.events_file, r.window_minutes, r.watermark_minutes, r.started_at,
                  count(w.run_id) AS windows
             FROM panel_run r LEFT JOIN panel_window w ON w.run_id = r.run_id
            GROUP BY r.run_id ORDER BY r.started_at DESC, r.run_id LIMIT %s""",
        (limit,),
    )
    return await cur.fetchall()
