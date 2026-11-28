"""Fencing of the tariff manager (DPC lab 6): the decision of the protected resource about a generation.

The generation of the coordinator is create_revision of its etcd key; the resource keeps the registered
generation of every garage and decides here, inside the transaction that locks the garage's fence row.
"""


def registration(generation: int, owner: str, current: int, current_owner: str | None) -> str:
    """repeated - the same owner and generation again (a retry); refused - not newer; registered - newer."""
    if generation == current and owner == current_owner:
        return "repeated"
    if generation <= current:
        return "refused"
    return "registered"


def write_reason(generation: int, current: int, unfenced: bool = False) -> str:
    """accepted only with the registered generation; stale - older, unregistered - newer than registered.
    unfenced (FENCING=off, the test garage only) accepts without the comparison."""
    if unfenced:
        return "unfenced"
    if generation == current:
        return "accepted"
    return "stale" if generation < current else "unregistered"


def is_accepted(reason: str) -> bool:
    return reason in ("accepted", "unfenced")
