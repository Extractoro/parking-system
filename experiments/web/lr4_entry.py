"""Web lab 4 (O4.1-O4.5): the long operation "open the barrier" from the request to the entry in DPC.

    experiments/run.sh web-lr4                  the whole path and the checks of the route
    experiments/run.sh web-lr4-publisher        ... with fault publisher_before_send armed
    experiments/run.sh web-lr4-worker           ... with fault after_external_before_commit armed
    experiments/run.sh web-lr4-rejected         the simulator refuses: the operation ends failed, no entry in DPC
    experiments/run.sh web-lr4-simdown          the simulator is unavailable 20 s: the worker retries
    experiments/run.sh web-lr4-dpcdown          DPC is stopped 20 s: the relay retries, the entry is written once

A booking of the current hour on center-1 with a new plate -> POST .../entries (202, Location, Retry-After) ->
GET Location honouring Retry-After until the final state -> GET /effects of the simulator: one effect for the
key -> the booking becomes entered (from the entry table of DPC). The car leaves DPC at the end.
Settings: expect (succeeded | failed), token (DPC). Bases: web, sim, dpc.
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web

FINAL = ("succeeded", "failed")


def scenario(ctx):
    expect = ctx.settings.get("expect", "succeeded")
    auth = _web.login(ctx)
    plate = "E" + uuid.uuid4().hex[:7].upper()
    b = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="book",
                    body={"level_id": "center-1", "from_hour": _web.current_hour(), "hours": 2, "plate": plate}).json()

    k = f"exp-{uuid.uuid4()}"
    start = ctx.request("POST", f"/v1/bookings/{b['id']}/entries", service="web", headers=_web.key(auth, k),
                        expected=(202,), label="entry")
    location, op = start.headers["location"], start.json()
    ctx.check(start.headers.get("retry-after") == "2", "202 without Retry-After")
    while op["state"] not in FINAL:  # the pause the server asks for, not a fixed interval
        r = ctx.request("GET", location, service="web", headers=auth, label="operation")
        op = r.json()
        if op["state"] not in FINAL:
            ctx.wait(float(r.headers.get("retry-after", "2")))
    ctx.check(op["state"] == expect, f"operation {op['state']}, expected {expect}: {op.get('error')}")

    effects = ctx.request("GET", f"/effects?key={op['id']}", service="sim", label="sim-effects").json()
    want = 1 if expect == "succeeded" else 0  # a refused opening has no effect, its result is kept by key
    ctx.check(effects["effects"][op["id"]]["effects"] == want, f"effects of the key: {effects}")
    again = ctx.request("POST", f"/v1/bookings/{b['id']}/entries", service="web", headers=_web.key(auth, k),
                        expected=(202,), label="entry-repeat")
    ctx.check(again.json()["id"] == op["id"], "the repeated key started another operation")

    dpc = {"Authorization": f"Bearer {ctx.settings['token']}"}
    if expect == "succeeded":
        ctx.poll(f"/v1/bookings/{b['id']}", service="web", headers=auth, interval=1, label="booking",
                 done=lambda r: r.json()["status"] == "entered")
        ctx.request("POST", "/v1/entries", service="dpc", headers=dpc, expected=(202,), label="dpc-exit",
                    body={"event_id": f"exp-out-{uuid.uuid4()}", "garage_id": "center", "plate": plate,
                          "direction": "out", "event_time": _now()})
    else:
        ctx.wait(3)
        status = ctx.request("GET", f"/v1/bookings/{b['id']}", service="web", headers=auth, label="booking").json()
        ctx.check(status["status"] == "confirmed", "a failed opening must not make the booking entered")

    # the route: a foreign operation is 404, a booking outside its interval is 409
    other = _web.login(ctx, "user2")
    ctx.request("GET", location, service="web", headers=other, expected=(404,), label="foreign-operation")
    future = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,),
                         label="book-future", body={"level_id": "center-1", "hours": 1, "plate": plate,
                                                    "from_hour": _web.hour(_web.far_day(ctx.index + 7), 10)}).json()
    ctx.request("POST", f"/v1/bookings/{future['id']}/entries", service="web", headers=_web.key(auth),
                expected=(409,), label="entry-outside")


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
