"""Rules of a booking that need neither the database nor HTTP: state, price, short id, notification texts."""

import re
from datetime import datetime

MAX_HOURS = 24
SPOT_TYPES = ("regular", "ev")

# the short id shown to people: the first group of the uuid, 8 hex digits (0411a5b7 of 0411a5b7-e29d-...)
_SHORT_ID = re.compile(r"^#?([0-9a-fA-F]{8})$")


def status(stored: str, entered_at: datetime | None) -> str:
    """entered (decision B3) is computed: a confirmed booking with an accepted entry of DPC. In the
    database the booking stays confirmed; Web never writes the entry table of DPC."""
    return "entered" if stored == "confirmed" and entered_at is not None else stored


def price_minor(tariff_minor_per_hour: int, hours: int) -> int:
    """A started hour counts as a full one; the tariff at booking time is kept in the booking."""
    return tariff_minor_per_hour * hours


def short_id(booking_id: str) -> str | None:
    """The 8 hex digits of a short id (#0411a5b7 or 0411a5b7) in lower case, or None for a full id."""
    m = _SHORT_ID.match(booking_id)
    return m.group(1).lower() if m else None


def confirmed_text(spot_type: str, garage: str, level: str, start_local: str, hours: int, plate: str) -> str:
    """«Місце підтверджено»."""
    what = "EV spot" if spot_type == "ev" else "Spot"
    return f"{what} confirmed: {garage}, {level}, {start_local}, {hours} h, {plate}"


def ending_text(end_local: str, garage: str, level: str, plate: str) -> str:
    """«Бронювання закінчується за 15 хвилин»."""
    return f"Booking ends at {end_local}: {garage}, {level}, {plate}"


def opened_text(spot_type: str) -> str:
    """«Шлагбаум відкрито»; schema 1 and 2 of entry.requested: without spot_type it was a regular spot."""
    return "Barrier opened: EV spot with a charger" if spot_type == "ev" else "Barrier opened"


def failed_text(reason: str) -> str:
    return f"Barrier not opened: {reason}"
