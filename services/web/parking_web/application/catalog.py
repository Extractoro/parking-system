"""Catalog of C09: garages with levels and the current tariff, free spots per hour of a local day.

The catalog is public (no login, decision M10). Closing and opening a level is the staff function of
the card (lab 3): only the role staff, checked by the API before anything else (403 for others)."""

from datetime import date
from typing import Any

from parking_common import db
from parking_common.problems import Problem

from ..domain.timefmt import local_iso
from ..repo import catalog as repo
from . import flags


def _level_not_found() -> Problem:
    return Problem(404, "level-not-found", "Level not found", "No level with this id")


async def garages() -> dict[str, Any]:
    """Lab 6: + ev_spots of every level and garage, and `features.ev_booking` (the flag ev-booking): the client
    offers the choice of the spot type only while it is true. Fields of version N are unchanged."""
    async with db.connection() as conn, conn.transaction():
        rows = await repo.garages_with_levels(conn)

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        g = result.setdefault(
            r["id"],
            {
                "id": r["id"],
                "name": r["name"],
                "tz": r["tz"],
                "tariff_minor_per_hour": r["minor_per_hour"],
                "currency": r["currency"],
                "spots": 0,
                "ev_spots": 0,
                "levels": [],
            },
        )
        if r["level_id"] is not None:
            g["levels"].append({"id": r["level_id"], "name": r["level_name"], "spots": r["spots"],
                                "ev_spots": r["ev_spots"], "closed": r["closed"]})
            g["spots"] += r["spots"]  # garage.spots = sum of level.spots (decision B7); EV spots apart
            g["ev_spots"] += r["ev_spots"]
    return {"items": list(result.values()), "features": {"ev_booking": await flags.enabled(flags.EV_BOOKING)}}


async def level_hours(level_id: str, day: date) -> dict[str, Any]:
    """All hours of the local day `day` in the zone of the garage: 23 or 25 of them on the days the
    clock changes. An hour without a level_hour row has not been booked yet: free = spots."""
    if not (date(1970, 1, 1) <= day <= date(9998, 12, 30)):  # the local day must convert to a moment
        raise Problem(
            422, "invalid-request", "Invalid request data", errors=[{"field": "query.day", "message": "is out of the supported range"}]
        )
    async with db.connection() as conn, conn.transaction():
        level = await repo.level(conn, level_id)
        if level is None:
            raise _level_not_found()
        hours = await repo.day_hours(conn, level, day)

    tz = level["tz"]
    return {
        "level_id": level["id"],
        "garage_id": level["garage_id"],
        "day": day.isoformat(),
        "tz": tz,
        "spots": level["spots"],
        "ev_spots": level["ev_spots"],
        "closed": level["closed"],
        # free / spots - regular spots as in version N; ev_free / ev_spots - spots with a charger (lab 6)
        "hours": [{"hour": local_iso(h["hour"], tz), "free": h["free"], "spots": level["spots"],
                   "ev_free": h["ev_free"], "ev_spots": level["ev_spots"]} for h in hours],
    }


async def set_closed(level_id: str, closed: bool) -> dict[str, Any]:
    """One UPDATE; a repeat finds the level already in this state and answers 200 the same way.
    Closing refuses only NEW bookings (409 level-closed in POST /v1/bookings, read in its transaction);
    confirmed bookings of the level stay valid (decision B8), their hours are not touched."""
    async with db.connection() as conn, conn.transaction():
        row = await repo.set_level_closed(conn, level_id, closed)
    if row is None:
        raise _level_not_found()
    return dict(row)
