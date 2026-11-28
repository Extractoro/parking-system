"""Routes of the catalog: GET /v1/garages, GET /v1/levels/{id}/hours (public), close / open a level (staff)."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from ..application import catalog
from .deps import StaffUser

router = APIRouter(prefix="/v1")


@router.get("/garages")
async def list_garages() -> dict[str, Any]:
    return await catalog.garages()


@router.get("/levels/{level_id}/hours")
async def level_hours(level_id: str, day: Annotated[date, Query(description="Local date in the garage zone")]) -> dict[str, Any]:
    return await catalog.level_hours(level_id, day)


@router.post("/levels/{level_id}/close")
async def close_level(level_id: str, _: StaffUser) -> dict[str, Any]:
    return await catalog.set_closed(level_id, True)


@router.post("/levels/{level_id}/open")
async def open_level(level_id: str, _: StaffUser) -> dict[str, Any]:
    return await catalog.set_closed(level_id, False)
