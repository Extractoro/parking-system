"""The current user: the opaque token of the login session (Web lab 3), header `Authorization: Bearer <token>`.

The token is 32 random bytes (base64url) made at login (application/auth.py). The database keeps only its
sha256, so the lookup is by the hash; any instance (app-a, app-b) finds the same session row, and
logout deletes it, after which the old token is refused at once. X-User-Id is not read any more.

The owner of an object is always taken from here, never from the request body. Neither the token nor
the header is logged (the request log has no headers at all).
"""

from typing import Annotated

from fastapi import Depends, Header

from parking_common.problems import Problem

from ..application import auth
from ..domain.users import User


def bearer_token(authorization: str | None) -> str | None:
    """The token of `Authorization: Bearer <token>`, or None if the header is missing or of another scheme."""
    if not authorization:
        return None
    scheme, _, token = authorization.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token or len(token) > 512:
        return None
    return token


def unauthorized(detail: str, error: str | None = None) -> Problem:
    # RFC 6750: the challenge says which scheme to use; error="invalid_token" for an unknown or expired one
    challenge = "Bearer" + (f' error="{error}"' if error else "")
    return Problem(401, "unauthorized", "Authentication required", detail, headers={"WWW-Authenticate": challenge})


async def current_user(authorization: Annotated[str | None, Header()] = None) -> User:
    token = bearer_token(authorization)
    if token is None:
        raise unauthorized("Log in (POST /v1/auth/login) and send Authorization: Bearer <token>")
    user = await auth.user_of_token(token)
    if user is None:  # unknown, logged out or expired: the same answer
        raise unauthorized("The session has ended; log in again", "invalid_token")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def staff_user(user: CurrentUser) -> User:
    """Staff functions of the card (close a level): the role is checked on the server, before the action."""
    if user.role != "staff":
        raise Problem(403, "forbidden", "Forbidden", "Only staff can do this")
    return user


StaffUser = Annotated[User, Depends(staff_user)]
