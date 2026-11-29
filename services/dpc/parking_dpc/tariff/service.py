"""DPC lab 6: the protected resource of the tariff manager (O6.2) and its history (O6.3); routes in api/tariff.py.

  register_generation -> larger than the registered one -> registered, the same owner and generation again ->
                         repeated (a retry), else 409
  write_tariff        -> generation == registered -> accepted, smaller -> 409 stale, larger -> 409 unregistered
  history_check       -> {ok, violations}: no accepted write of an older generation after the registration of a
                         newer one; tariff = the last accepted write

The protected record is the current tariff of a garage; its fence row is resource = 'tariff/<garage_id>'.
The check of the generation, the change of the tariff and the row of the history are ONE transaction that starts with
`SELECT ... FROM fence WHERE resource = 'tariff/<garage_id>' FOR UPDATE`: writers of a garage are serialized on its
fence row, a write cannot slip between the check and the registration of a newer generation, and within a garage the
order of tariff_history.id is the order of operations. The coordinator does not decide anything here: a paused old
owner still sends its write, and the resource refuses it (the decision: domain/generation.py).

FENCING=off skips the comparison (the write is accepted with reason "unfenced") for the test garage UNSAFE_GARAGE
only (dpc-race, the experiment without protection of O6.3); every other garage is always checked.
"""

import asyncio
from typing import Any

from psycopg import AsyncConnection
from psycopg.errors import QueryCanceled

from parking_common import db
from parking_common.jsonlog import log
from parking_common.problems import Problem

from .. import config
from ..domain import generation as rule
from ..repo import tariff as repo
from . import etcd


async def _fence(conn: AsyncConnection, garage_id: str) -> dict[str, Any]:
    """Lock the fence row of the garage's tariff (404 if the garage has no tariff): every operation of the
    garage passes this lock."""
    if not await repo.has_tariff(conn, garage_id):
        raise Problem(404, "tariff-not-found", "Garage has no tariff")
    return await repo.lock_fence(conn, garage_id)


def _busy(during: str, garage_id: str, owner: str, generation: int) -> Problem:
    """503 with Retry-After when the statement timeout cancels the transaction (the fence row is held too long or
    the database is busy): nothing was written, not even the history row, so the coordinator repeats the same
    request with the same generation and the fence decides it then."""
    log("tariff.timeout", during=during, garage_id=garage_id, owner=owner, generation=generation)
    return Problem(503, "tariff-busy", "Tariff operation timed out",
                   "Nothing was written; repeat the request with the same generation", headers={"Retry-After": "1"})


async def register_generation(garage_id: str, owner: str, generation: int) -> dict[str, Any]:
    try:
        return await _register_generation(garage_id, owner, generation)
    except QueryCanceled:
        raise _busy("register", garage_id, owner, generation) from None


async def _register_generation(garage_id: str, owner: str, generation: int) -> dict[str, Any]:
    async with db.connection() as conn, conn.transaction():
        fence = await _fence(conn, garage_id)
        current = fence["generation"]
        decision = rule.registration(generation, owner, current, fence["owner"])
        if decision == "repeated":
            return {"garage_id": garage_id, "owner": owner, "generation": str(current), "registered": True,
                    "repeated": True}
        if decision == "refused":
            log("generation.refused", garage_id=garage_id, owner=owner, generation=generation, current=current)
            raise Problem(409, "generation-not-newer", "Generation is not newer than the registered one",
                          f"generation {generation} <= registered {current}", current_generation=str(current))
        await repo.register(conn, garage_id, generation, owner)
        hid = await repo.add_history(conn, garage_id, None, owner, generation, True, "registered")
    log("generation.registered", garage_id=garage_id, owner=owner, generation=generation,
        previous=current, history_id=hid)
    return {"garage_id": garage_id, "owner": owner, "generation": str(generation), "registered": True,
            "repeated": False, "previous_generation": str(current)}


async def write_tariff(garage_id: str, minor_per_hour: int, owner: str, generation: int) -> dict[str, Any]:
    try:
        return await _write_tariff(garage_id, minor_per_hour, owner, generation)
    except QueryCanceled:
        raise _busy("write", garage_id, owner, generation) from None


async def _write_tariff(garage_id: str, minor_per_hour: int, owner: str, generation: int) -> dict[str, Any]:
    unfenced = not config.FENCING and garage_id == config.UNSAFE_GARAGE
    async with db.connection() as conn, conn.transaction():
        fence = await _fence(conn, garage_id)
        current = fence["generation"]
        reason = rule.write_reason(generation, current, unfenced)
        accepted = rule.is_accepted(reason)
        if accepted:
            await repo.set_tariff(conn, garage_id, minor_per_hour, generation, owner)
        # a rejected write is recorded too: the row commits with this transaction, the 409 is raised after it
        hid = await repo.add_history(conn, garage_id, minor_per_hour, owner, generation, accepted, reason)
    log("tariff.write", garage_id=garage_id, minor_per_hour=minor_per_hour, owner=owner,
        generation=generation, registered=current, accepted=accepted, reason=reason, history_id=hid)
    if not accepted:
        title = "Generation is stale" if reason == "stale" else "Generation is not registered"
        raise Problem(409, f"{reason}-generation", title,
                      f"generation {generation}, registered {current}", current_generation=str(current),
                      history_id=str(hid), reason=reason)
    return {"garage_id": garage_id, "minor_per_hour": minor_per_hour, "owner": owner,
            "generation": str(generation), "accepted": True, "reason": reason, "history_id": str(hid)}


def _tariff(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "garage_id": r["garage_id"], "name": r["name"], "minor_per_hour": r["minor_per_hour"],
        "currency": r["currency"], "generation": str(r["generation"]), "owner": r["owner"],
        "updated_at": r["updated_at"].isoformat(),
        "registered": {"generation": str(r["registered_generation"] or 0), "owner": r["registered_owner"]},
    }


async def tariffs() -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await repo.tariffs(conn)
    return {"items": [_tariff(r) for r in rows]}


async def coordinator() -> dict[str, Any]:
    try:
        role = await asyncio.to_thread(etcd.read_role)
    except OSError as error:
        raise Problem(503, "etcd-unavailable", "etcd is not reachable", type(error).__name__) from None
    async with db.connection() as conn:
        fences = await repo.fences(conn)
    return {
        "role": config.ROLE_KEY,
        **role,
        "registered": [{"garage_id": f["garage_id"], "generation": str(f["generation"]), "owner": f["owner"],
                        "at": f["updated_at"].isoformat()} for f in fences],
    }


def _row(r: dict[str, Any]) -> dict[str, Any]:
    return {**r, "id": str(r["id"]), "generation": str(r["generation"]), "created_at": r["created_at"].isoformat()}


async def history(limit: int, garage_id: str | None) -> dict[str, Any]:
    async with db.connection() as conn:
        rows = await repo.history(conn, garage_id, limit)
    return {"items": [_row(r) for r in rows]}


async def check_history(conn: AsyncConnection, garage_id: str | None = None) -> dict[str, Any]:
    """Two rules over the whole history of each garage:
    1. stale-accepted: an accepted write whose generation is below a generation registered for the same garage
       BEFORE it (by id: the order of the fence lock);
    2. tariff-mismatch: the current tariff of a garage is not the value, generation and owner of its last accepted
       write."""
    violations: list[dict[str, Any]] = [
        {"kind": "stale-accepted", **_row(r), "registered": str(r["registered"])}
        for r in await repo.stale_accepted(conn, garage_id)
    ]
    checked = 0
    for r in await repo.last_accepted_with_tariff(conn, garage_id):
        checked += 1
        if (r["t_minor"], r["t_owner"], r["t_generation"]) != (r["minor_per_hour"], r["owner"], r["generation"]):
            violations.append({
                "kind": "tariff-mismatch", "garage_id": r["garage_id"], "history_id": str(r["id"]),
                "expected": {"minor_per_hour": r["minor_per_hour"], "owner": r["owner"],
                             "generation": str(r["generation"])},
                "actual": {"minor_per_hour": r["t_minor"], "owner": r["t_owner"],
                           "generation": str(r["t_generation"])},
            })
    counts = await repo.history_counts(conn, garage_id)
    return {"ok": not violations, "garage_id": garage_id, "garages_checked": checked, **counts,
            "violations": violations}


async def history_check(garage_id: str | None) -> dict[str, Any]:
    async with db.connection() as conn, conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")  # one snapshot for both rules
        return await check_history(conn, garage_id)
