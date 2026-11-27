"""Routes of the notification feed (O5.3): GET /v1/me/notifications?after=&limit= - the own feed after a
position, in position order; GET /v1/me/notifications/head - the largest position (0 if none)."""

import re
from typing import Annotated, Any

from fastapi import APIRouter, Query

from parking_common.problems import Problem

from ..application import notifications
from .deps import CurrentUser

router = APIRouter(prefix="/v1/me")

_AFTER = re.compile(r"^\d{1,18}$")


@router.get("/notifications")
async def list_notifications(
    user: CurrentUser,
    after: str = "0",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Own notifications with position > after, ascending. `after` that is not a number -> 400."""
    if not _AFTER.match(after):
        raise Problem(400, "invalid-request", "Invalid request data",
                      errors=[{"field": "query.after", "message": "must be a position (an integer >= 0)"}])
    return await notifications.feed(user.id, int(after), limit)


@router.get("/notifications/head")
async def notifications_head(user: CurrentUser) -> dict[str, int]:
    return {"position": await notifications.head(user.id)}
