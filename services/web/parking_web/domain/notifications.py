"""Notification types of the card C09 and the form in which the client gets one (feed and WebSocket)."""

from typing import Any

from .events import utc_ms

BOOKING_CONFIRMED = "booking.confirmed"  # «Місце підтверджено»
BOOKING_ENDING = "booking.ending"  # «Бронювання закінчується за 15 хвилин»
ENTRY_OPENED = "entry.opened"  # «Шлагбаум відкрито»
ENTRY_FAILED = "entry.failed"


def to_json(row: dict[str, Any]) -> dict[str, Any]:
    """One notification as the client gets it, the same in the feed and in the WebSocket."""
    return {
        "id": row["id"],
        "position": row["position"],
        "type": row["type"],
        "text": row["payload"].get("text", ""),
        "created_at": utc_ms(row["created_at"]),
    }
