"""Route of one-time WebSocket tickets (Web lab 5, O5.1): POST /v1/ws-tickets."""

from typing import Annotated

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse

from ..application import tickets
from .deps import CurrentUser, bearer_token

router = APIRouter(prefix="/v1")


@router.post("/ws-tickets", status_code=201)
async def create_ticket(user: CurrentUser, authorization: Annotated[str | None, Header()] = None) -> JSONResponse:
    body = await tickets.create(user.id, bearer_token(authorization) or "")  # CurrentUser has checked the token
    return JSONResponse(body, status_code=201, headers={"Cache-Control": "no-store"})
