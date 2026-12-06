"""Routes of the long operation (Web lab 4): open the barrier by a booking.

POST /v1/bookings/{id}/entries  (Idempotency-Key)  -> 202, Location: /v1/operations/{op}, Retry-After: 2
GET  /v1/operations/{op}                           -> {id, kind, booking_id, state, version, result, error}
                                                      (+ status = state, the field name of the kit contract)
"""

import json
from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection

from parking_common.problems import Problem

from ..application import idempotency, operations
from ..application.idempotency import Outcome
from . import outcomes
from .deps import CurrentUser

router = APIRouter(prefix="/v1")


async def _check_body(request: Request) -> None:
    """The body is optional and its fields are not used, but the contract says `type: object`: an empty body
    or a JSON object passes, anything else is refused (not JSON -> 400, another JSON value -> 422)."""
    raw = await request.body()
    if not raw.strip():
        return
    try:
        value = json.loads(raw)
    except ValueError:
        raise Problem(400, "malformed-json", "Request body is not valid JSON",
                      errors=[{"field": "body", "message": "JSON decode error"}]) from None
    if not isinstance(value, dict):
        raise Problem(422, "invalid-request", "Invalid request data",
                      errors=[{"field": "body", "message": "Input should be a JSON object"}])


@router.post("/bookings/{booking_id}/entries", status_code=202)
async def create_entry(
    request: Request,
    booking_id: str,
    user: CurrentUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    key = idempotency.require_key(idempotency_key)
    await _check_body(request)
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
