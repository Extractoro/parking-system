"""Routes of the long operation (Web lab 4): open the barrier by a booking.

POST /v1/bookings/{id}/entries  (Idempotency-Key)  -> 202, Location: /v1/operations/{op}, Retry-After: 2
GET  /v1/operations/{op}                           -> {id, kind, booking_id, state, version, result, error}
                                                      (+ status = state, the field name of the kit contract)
"""

from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection

from ..application import idempotency, operations
from ..application.idempotency import Outcome
from . import outcomes
from .deps import CurrentUser

router = APIRouter(prefix="/v1")


@router.post("/bookings/{booking_id}/entries", status_code=202)
async def create_entry(
    request: Request,
    booking_id: str,
    user: CurrentUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    key = idempotency.require_key(idempotency_key)
    # no body: the request is the booking of the path; the same key with another booking -> 422
    req_hash = idempotency.request_hash("POST", "/v1/bookings/{id}/entries", {"booking_id": booking_id})

    async def start(conn: AsyncConnection) -> Outcome:
        return await operations.start_entry(conn, booking_id, user.id)

    outcome = await idempotency.execute(user.id, "entry", key, req_hash, request.url.path, start)
    return outcomes.response(outcome)


@router.get("/operations/{op_id}")
async def get_operation(op_id: str, user: CurrentUser) -> JSONResponse:
    row = await operations.get_own(op_id, user.id)
    headers = {} if row["state"] in operations.FINAL else {"Retry-After": str(operations.RETRY_AFTER_S)}
    return JSONResponse(operations.view(row), headers=headers)
