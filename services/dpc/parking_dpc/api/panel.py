"""Routes of DPC lab 5.

  GET /v1/panel?run=main        -> {run, windows}: finalized windows written by the streaming job
  GET /v1/panel/batch?run=main  -> {run, file, watermark, windows, ...}: the same windows without Spark
"""

from typing import Any

from fastapi import APIRouter, Depends, Query

from ..panel import service
from . import deps

router = APIRouter(prefix="/v1/panel", dependencies=[Depends(deps.require_token)])

RUN = Query("main", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


@router.get("")
async def get_panel(run: str = RUN) -> dict[str, Any]:
    return await service.windows(run)


@router.get("/batch")
async def get_panel_batch(run: str = RUN) -> dict[str, Any]:
    return await service.batch(run)
