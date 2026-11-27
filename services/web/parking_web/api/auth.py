"""Routes of login (Web lab 3): POST /v1/auth/login, POST /v1/auth/logout, GET /v1/me."""

from typing import Annotated, Any

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, Field

from ..application import auth
from .deps import CurrentUser, bearer_token, unauthorized

router = APIRouter(prefix="/v1")


class LoginBody(BaseModel):
    login: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@router.post("/auth/login")
async def login(body: LoginBody) -> dict[str, Any]:
    return await auth.login(body.login, body.password)


@router.post("/auth/logout", status_code=204)
async def logout(authorization: Annotated[str | None, Header()] = None) -> Response:
    """Deletes the session of the token. Safe to repeat: an already deleted or expired one gives 204 too."""
    token = bearer_token(authorization)
    if token is None:
        raise unauthorized("Send Authorization: Bearer <token> of the session to end")
    await auth.logout(token)
    return Response(status_code=204)


@router.get("/me")
async def me(user: CurrentUser) -> dict[str, Any]:
    return auth.user_json(user)
