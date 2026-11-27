"""Routes of the barrier entries of C09 (DPC labs 1 and 3).

POST /v1/entries        -> 202 + Location; full queue -> 429 Retry-After: 1 (not stored); draining -> 503
GET  /v1/entries/{id}   -> state, reason, time marks of the request (O1.5)
GET  /v1/entries        -> the last requests (the Barrier page of the client)
GET  /v1/garage/{id}    -> spots, occupied, inside, invariant_ok (O1.4), execution mode
POST /internal/effects  -> the effect receiver of lab 3 (O3.3), called by the Ray tasks only
"""

import time
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..application import entries
from ..domain.admission import Entry, normalize_plate
from . import deps

# ISO 8601 UTC with Z and milliseconds (guide DPC 1.5), fixed in contracts/dpc.openapi.yaml
EVENT_TIME_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"


class EntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=100)
    garage_id: str = Field(min_length=1, max_length=64)
    plate: str = Field(min_length=2, max_length=16)
    direction: Literal["in", "out"]
    event_time: str = Field(pattern=EVENT_TIME_RE)
    booking_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("plate")
    @classmethod
    def plate_ok(cls, v: str) -> str:
        p = normalize_plate(v)
        if not 2 <= len(p) <= 12:
            raise ValueError("plate must have 2 to 12 characters without spaces and hyphens")
        return p

    @field_validator("event_time")
    @classmethod
    def time_ok(cls, v: str) -> str:
        datetime.fromisoformat(v)  # 2027-02-30T... is not a date
        return v

    def entry(self) -> Entry:
        return Entry(self.event_id, self.garage_id, self.plate, self.direction, self.event_time, self.booking_id)


class EffectIn(BaseModel):
    """The result of a Ray task: what to admit, under the key of the effect (= event_id of the request)."""

    model_config = ConfigDict(extra="forbid")

    effect_key: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=1, max_length=64)
    garage_id: str = Field(min_length=1, max_length=64)
    plate: str = Field(min_length=2, max_length=16)
    direction: Literal["in", "out"]
    event_time: str = Field(pattern=EVENT_TIME_RE)
    booking_id: str | None = Field(default=None, min_length=1, max_length=64)

    def entry(self) -> Entry:
        # validated as an entry: the plate is normalized as in POST /v1/entries
        return EntryCreate(event_id=self.effect_key, garage_id=self.garage_id, plate=self.plate,
                           direction=self.direction, event_time=self.event_time,
                           booking_id=self.booking_id).entry()


internal_router = APIRouter(prefix="/internal", dependencies=[Depends(deps.require_token)])


@internal_router.post("/effects")
async def receive_effect(body: EffectIn) -> dict[str, Any]:
    return await entries.receive_effect(body.effect_key, body.request_id, body.entry())


router = APIRouter(prefix="/v1", dependencies=[Depends(deps.require_token)])


@router.post("/entries", status_code=202)
async def create_entry(body: EntryCreate, response: Response) -> dict[str, Any]:
    received = time.monotonic_ns()
    view, headers = await entries.accept(body.entry(), received)
    response.headers.update(headers)
    return view


@router.get("/entries/{request_id}")
async def get_entry(request_id: str) -> dict[str, Any]:
    return await entries.get(request_id)


@router.get("/entries")
async def list_entries(
    garage_id: str | None = None, limit: int = Query(20, ge=1, le=100)
) -> dict[str, Any]:
    return await entries.latest(garage_id, limit)


@router.get("/garage/{garage_id}")
async def get_garage(garage_id: str) -> dict[str, Any]:
    return await entries.garage(garage_id)
