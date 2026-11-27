"""The outbox writer: an event is written to the table `outbox` in the transaction that changes the state.

The HTTP handlers never talk to the broker; the publisher (messaging/publisher.py) sends the stored
envelope as it is, so a repeated send keeps the event id and the handlers deduplicate by that id.
"""

from typing import Any

from psycopg import AsyncConnection

from ..domain import events
from ..repo import outbox


async def add_event(conn: AsyncConnection, type_: str, entity_id: str, entity_version: int,
                    data: dict[str, Any], topic: str = events.DOMAIN_TOPIC) -> str:
    """Store one event in the outbox inside the caller's transaction; returns the event id."""
    event = events.envelope(type_, entity_id, entity_version, data)
    await outbox.insert(conn, event, topic)
    return event["id"]


async def add_message(conn: AsyncConnection, type_: str, user_id: str, data: dict[str, Any]) -> str:
    """A message of the topic notifications (key = user id) in the outbox, inside the caller's transaction."""
    message = events.message(type_, user_id, data)
    await outbox.insert(conn, message, events.NOTIFICATIONS_TOPIC)
    return message["id"]
