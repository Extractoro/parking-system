"""The notification feed of a user (written in lab 4, delivered by the gateways in lab 5).

The ONLY way to add a notification is `add_notification`, called inside the transaction of its cause
(the booking, the result of the barrier operation, the "ends in 15 minutes" check of the worker). The
counter row notification_seq of the user is locked with FOR UPDATE before the position is taken, so two
transactions of one user get positions one after another and the one with the smaller position commits
first: a reader of the feed never sees position N + 1 before N (lab 5, O5.3). A repeated source event
gives no second row, no outbox message and takes no position (no gap).

In the same transaction the message notification.created goes to the outbox (topic notifications, key =
user id); the publisher sends it to Kafka and both gateways push it to the open connections of the user.

The feed (O5.3): the own notifications after a position, in position order, and the head - the largest
position (0 if none). Every position up to head is committed already: the counter changes in the
transaction that inserts the row.
"""

import uuid
from typing import Any

from psycopg import AsyncConnection

from parking_common import db

from ..domain import events
from ..domain.notifications import to_json
from ..messaging import outbox
from ..repo import notifications as repo


async def add_notification(conn: AsyncConnection, user_id: str, type_: str, payload: dict[str, Any],
                           source_event_id: str) -> int | None:
    """Position of the new notification, or None if this source event already has one."""
    await repo.lock_counter(conn, user_id)
    if await repo.has_source(conn, user_id, source_event_id):
        return None
    position = await repo.next_position(conn, user_id)
    row = await repo.insert(conn, user_id, position, str(uuid.uuid4()), type_, payload, source_event_id)
    await outbox.add_message(conn, events.NOTIFICATION_CREATED, user_id, {"user_id": user_id, **to_json(row)})
    return position


async def feed(user_id: str, after: int, limit: int) -> dict[str, Any]:
    async with db.connection() as conn, conn.transaction():
        rows = await repo.after(conn, user_id, after, limit + 1)
    page, more = rows[:limit], len(rows) > limit
    return {
        "items": [to_json(r) for r in page],
        "next_after": page[-1]["position"] if more else None,
    }


async def head(user_id: str) -> int:
    async with db.connection() as conn, conn.transaction():
        return await repo.head(conn, user_id)
