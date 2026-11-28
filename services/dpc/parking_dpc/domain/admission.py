"""The admission rule of the barrier (card C09, DPC labs 1 and 3) as pure functions.

The caller reads the state inside the critical section (the garage row locked) and passes it here; a
verdict is None (allowed) or (reason, detail). The same functions serve the local workers of lab 1 and
the effect receiver of lab 3.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

FINAL = ("done", "rejected", "failed")  # final states of an entry request
_PLATE_JUNK = re.compile(r"[\s-]+")

Verdict = tuple[str, str] | None


def normalize_plate(plate: str) -> str:
    """AA 1234-BB and aa1234bb are the same car: upper case without spaces and hyphens."""
    return _PLATE_JUNK.sub("", plate).upper()


@dataclass(frozen=True)
class Entry:
    """One barrier event: an entry (in) or an exit (out) of a car with an optional booking of Web."""

    event_id: str
    garage_id: str
    plate: str
    direction: str
    event_time: str  # ISO 8601 UTC with Z and milliseconds
    booking_id: str | None = None

    def moment(self) -> datetime:
        return datetime.fromisoformat(self.event_time).astimezone(UTC)


def walk_in_allowed(occupied: int, reserved: int, spots: int) -> bool:
    """Rule B6: an entry without a booking needs a spot that no unused booking of the hour holds."""
    return occupied + reserved < spots


def exit_verdict(e: Entry, inside: int) -> Verdict:
    """An exit needs the car inside."""
    if inside <= 0:
        return "not-inside", f"{e.plate} is not inside {e.garage_id}"
    return None


def already_inside(e: Entry, inside: int) -> Verdict:
    if inside > 0:
        return "already-inside", f"{e.plate} is already inside {e.garage_id}"
    return None


def booking_verdict(e: Entry, booking: dict[str, Any] | None, excluded_levels: tuple[str, ...]) -> Verdict:
    """The booking of an entry: it exists, is of this garage (not a test level), confirmed, for this plate,
    and event_time is inside its interval."""
    if booking is None:
        return "booking-invalid", "booking not found"
    if booking["garage_id"] != e.garage_id or booking["level_id"] in excluded_levels:
        return "booking-invalid", "the booking is for another garage"
    if booking["status"] != "confirmed":
        return "booking-invalid", f"the booking is {booking['status']}"
    if normalize_plate(booking["plate"]) != e.plate:
        return "booking-invalid", "the plate differs from the booking"
    if not booking["from_hour"] <= e.moment() < booking["expires_at"]:
        return "booking-invalid", "event_time is outside the booking interval"
    return None


def booking_used() -> Verdict:
    return "already-entered", "the booking was already used for an entry"


def booking_full(occupied: int, spots: int) -> Verdict:
    """B4: the spot is reserved by Web, the quota of unused bookings is not checked. Physical
    spots still bound occupied: walk-ins taken before the booking was made (PC-4)."""
    if occupied >= spots:
        return "full", "no physical spot is free"
    return None


def walk_in_verdict(occupied: int, reserved: int, spots: int) -> Verdict:
    if not walk_in_allowed(occupied, reserved, spots):
        return "full", f"occupied {occupied} + reserved {reserved} of {spots} spots"
    return None


def delta(direction: str) -> int:
    return 1 if direction == "in" else -1


def invariant_ok(occupied: int, inside: int, spots: int) -> bool:
    """occupied = entries minus exits, and 0 <= occupied <= spots (O1.4)."""
    return occupied == inside and 0 <= occupied <= spots
