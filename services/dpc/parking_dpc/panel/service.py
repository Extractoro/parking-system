"""DPC lab 5: the panel of the streaming job (O5.2, O5.4) and the same windows without Spark (O5.5).

`runs()`: the runs of the streaming job (the Panel page picks one); `windows(run)`: finalized windows written by the streaming job (panel_window); `batch(run)`: domain/panel.py over
the JSONL file the run was fed from (panel_run.events_file, else PANEL_BATCH_FILE), with the window and the
watermark of that run. Windows are sorted by (window_start, garage_id); keys of the comparison: garage_id,
window_start.
"""

import asyncio
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from parking_common import db
from parking_common.problems import Problem

from .. import config
from ..domain.panel import compute, iso
from ..repo import panel as repo


@lru_cache(maxsize=16)
def _compute_file(path: str, _mtime_ns: int, _size: int, window_minutes: int, watermark_minutes: int) -> dict[str, Any]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return compute(lines, window_minutes, watermark_minutes)


def compute_file(path: str, window_minutes: int, watermark_minutes: int) -> dict[str, Any]:
    """compute() over a file; cached by name, size and modification time."""
    stat = os.stat(path)
    return _compute_file(path, stat.st_mtime_ns, stat.st_size, window_minutes, watermark_minutes)


async def runs(limit: int) -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await repo.runs(conn, limit)
    return {"items": [{**r, "started_at": iso(r["started_at"])} for r in rows]}


async def windows(run: str) -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await repo.windows(conn, run)
    return {
        "run": run,
        "windows": [
            {
                "garage_id": r["garage_id"],
                "window_start": iso(r["window_start"]),
                "window_end": iso(r["window_end"]),
                "entries": r["entries"],
                "exits": r["exits"],
                "batch_id": str(r["batch_id"]),
                "written_at": iso(r["written_at"]),
            }
            for r in rows
        ],
    }


async def batch(run: str) -> dict[str, Any]:
    async with db.connection() as conn:
        meta = await repo.run(conn, run)
    path = (meta and meta["events_file"]) or config.PANEL_BATCH_FILE
    window = meta["window_minutes"] if meta else config.PANEL_WINDOW_MINUTES
    watermark = meta["watermark_minutes"] if meta else config.PANEL_WATERMARK_MINUTES
    try:
        result = await asyncio.to_thread(compute_file, path, window, watermark)
    except FileNotFoundError:
        raise Problem(404, "no-events-file", "No event file for the batch calculation",
                      f"{path} not found; generate the sets (README, DPC lab 5)") from None
    return {"run": run, "file": path, "window_minutes": window, "watermark_minutes": watermark, **result}
