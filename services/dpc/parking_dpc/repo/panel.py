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
