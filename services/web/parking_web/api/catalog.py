"""Routes of the catalog: GET /v1/garages, GET /v1/levels/{id}/hours (public), close / open a level (staff)."""

import re
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BeforeValidator

from ..application import catalog
from .deps import StaffUser

router = APIRouter(prefix="/v1")

_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _iso_day(v: object) -> object:
    """The contract says string, format date: only YYYY-MM-DD. Without this check pydantic would also take
    a number of seconds since 1970 (day=0 is 1970-01-01) or a date-time."""
    if not isinstance(v, str) or not _DAY.fullmatch(v):
        raise ValueError("must be a date YYYY-MM-DD")
    return v


Day = Annotated[date, BeforeValidator(_iso_day), Query(description="Local date in the garage zone")]


@router.get("/garages")
async def list_garages() -> dict[str, Any]:
    return await catalog.garages()


@router.get("/levels/{level_id}/hours")
async def level_hours(level_id: str, day: Day) -> dict[str, Any]:
    return await catalog.level_hours(level_id, day)


@router.post("/levels/{level_id}/close")
async def close_level(level_id: str, _: StaffUser) -> dict[str, Any]:
    return await catalog.set_closed(level_id, True)


@router.post("/levels/{level_id}/open")
async def open_level(level_id: str, _: StaffUser) -> dict[str, Any]:
    return await catalog.set_closed(level_id, False)
