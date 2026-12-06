"""Routes of bookings: POST /v1/bookings (Idempotency-Key), the list with a cursor, one booking,
PATCH of the plate with If-Match, POST .../cancel. The work is in application/bookings.py."""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from parking_common.problems import Problem

from ..application import bookings, flags, idempotency
from ..application.idempotency import Outcome
from ..domain.booking import MAX_HOURS
from . import outcomes
from .deps import CurrentUser

router = APIRouter(prefix="/v1/bookings")

EARLIEST = datetime(1970, 1, 1, tzinfo=UTC)
LATEST = datetime(9998, 12, 31, tzinfo=UTC)


def _strip(v: object) -> object:
    return v.strip() if isinstance(v, str) else v


class BookingCreate(BaseModel):
    level_id: str = Field(min_length=1, max_length=64)
    # ISO 8601 with an offset; must be the start of an hour (in UTC and so in any whole-hour zone).
    # Optional: without it the booking starts at the current hour (the joint scenario of checks.yaml).
    from_hour: AwareDatetime | None = None
    hours: int = Field(ge=1, le=MAX_HOURS, strict=True)
    plate: str = Field(min_length=2, max_length=12)
    # lab 6: optional; a client of version N does not send it and books a regular spot.
    # "ev" (a spot with a charger) only while the flag ev-booking is on, otherwise 422.
    spot_type: Literal["regular", "ev"] = "regular"

    @field_validator("from_hour")
    @classmethod
    def _start_of_hour(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return v
        # checked on the instant, not on the wall clock: 10:00+05:30 is 04:30 UTC, not an hour start
        try:
            utc = v.astimezone(UTC)
        except OverflowError:  # 0001-01-01T00:00+14:00 is before year 1 in UTC
            raise ValueError("is out of the supported range") from None
        if utc.minute or utc.second or utc.microsecond:
            raise ValueError("must be the start of an hour (minutes and seconds = 0)")
        # technical range: the interval end (+24 h) and the local day must stay representable
        if not (EARLIEST <= utc <= LATEST):
            raise ValueError("is out of the supported range")
        return v

    @field_validator("plate", mode="before")
    @classmethod
    def _strip_plate(cls, v: object) -> object:
        return _strip(v)


class BookingPatch(BaseModel):
    """Only the plate may change. Any other field (status, version, user_id, level_id, from_hour,
    hours, ...) is refused with 422 by extra="forbid"."""

    model_config = ConfigDict(extra="forbid")
    plate: str = Field(min_length=2, max_length=12)

    @field_validator("plate", mode="before")
    @classmethod
    def _strip_plate(cls, v: object) -> object:
        return _strip(v)


def _with_etag(row: dict[str, Any]) -> JSONResponse:
    return JSONResponse(bookings.to_json(row), headers={"ETag": bookings.etag(row["version"])})


@router.post("", status_code=201)
async def create_booking(
    request: Request,
    body: BookingCreate,
    user: CurrentUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    key = idempotency.require_key(idempotency_key)
    # the hash is of the body AS SENT (canonical JSON), not of the parsed model
    req_hash = idempotency.request_hash("POST", "/v1/bookings", await request.json())

    # the flag is read before the key's transaction (no network wait while holding rows); a replay of a
    # stored key returns the stored answer whatever the flag is now
    ev_allowed = body.spot_type != "ev" or await flags.enabled(flags.EV_BOOKING)

    async def book(conn: AsyncConnection) -> Outcome:
        return await bookings.create(conn, body.level_id, body.from_hour, body.hours, body.plate, body.spot_type,
                                     user.id, ev_allowed)

    outcome = await idempotency.execute(user.id, "create-booking", key, req_hash, request.url.path, book)
    return outcomes.response(outcome)


@router.get("")
async def list_bookings(
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor_param: Annotated[str | None, Query(alias="cursor")] = None,
) -> dict[str, Any]:
    """Own bookings, newest first: ORDER BY created_at DESC, id DESC, keyset pagination."""
    return await bookings.page(user.id, cursor_param, limit)


@router.get("/{booking_id}")
async def get_booking(booking_id: str, user: CurrentUser) -> JSONResponse:
    """A full id or the short one (the first 8 hex digits). ETag is the version: PATCH sends it back
    in If-Match."""
    return _with_etag(await bookings.get_own(booking_id, user.id))


_IF_MATCH = re.compile(r'^\s*(?:W/)?"(\d{1,9})"\s*$')


@router.patch("/{booking_id}")
async def update_booking(
    booking_id: str,
    body: BookingPatch,
    user: CurrentUser,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> JSONResponse:
    """Conditional change of the plate. No If-Match -> 428; the rest in application/bookings.py."""
    if if_match is None:
        raise Problem(428, "precondition-required", "If-Match is required",
                      "Read the booking first and send its ETag in If-Match")
    m = _IF_MATCH.match(if_match)
    version = int(m.group(1)) if m else 0  # an ETag that is not ours matches no version (they start at 1)
    return _with_etag(await bookings.change_plate(booking_id, user.id, body.plate, version))


@router.post("/{booking_id}/cancel")
async def cancel_booking(booking_id: str, user: CurrentUser) -> JSONResponse:
    return _with_etag(await bookings.cancel(booking_id, user.id))
