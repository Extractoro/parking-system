"""Web lab 2 (O2.2, D2.5) at once: requests of one scenario number run in parallel with the same key or on
the same booking. Two phases of the same file:

    --set phase=key     --runs 5 --concurrency 5: the same key K and body from 5 workers at once ->
                        201 (one or several replays) or 409 idempotency-in-progress; never two bookings
    --set phase=cancel  --runs 5 --concurrency 5: the booking of key K cancelled 5 times at once -> 200 each
    --set phase=check   --runs 1: the booking of K is cancelled and its hours are free again (= before)

    experiments/run.sh web-lr2-concurrent
Settings: day, k (the shared key), before (free spots before the run), auth (a token of user1), start (epoch s).
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def body(day):
    return {"level_id": "mall-2", "from_hour": _web.hour(day, 15), "hours": 1, "plate": "PAR0001"}


def booking(ctx, auth):
    """The booking of key K: a replay of the stored answer gives its id (409 in-progress while a twin replays)."""
    while True:
        r = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth, ctx.settings["k"]),
                        body=body(ctx.settings["day"]), expected=(201, 409), label="replay")
        if r.status == 201:
            return r.json()["id"]
        ctx.wait(float(r.headers.get("retry-after", "1")))


def scenario(ctx):
    auth = {"Authorization": f"Bearer {ctx.settings['auth']}"}  # one login before: argon2 would stagger the starts
    phase, day = ctx.settings["phase"], ctx.settings["day"]
    if phase in ("key", "cancel"):
        ctx.wait(float(ctx.settings["start"]) - time.time())  # the barrier: the 5 requests leave together
    if phase == "key":
        ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth, ctx.settings["k"]),
                    body=body(day), expected=(201, 409), label="same-key")
    elif phase == "cancel":
        ctx.request("POST", f"/v1/bookings/{booking(ctx, auth)}/cancel", service="web", headers=auth,
                    label="cancel")
    else:
        b = ctx.request("GET", f"/v1/bookings/{booking(ctx, auth)}", service="web", headers=auth, label="get").json()
        ctx.check(b["status"] == "cancelled" and b["version"] == 2, f"booking {b['status']} v{b['version']}")
        ctx.check(_web.free(ctx, auth, "mall-2", day, 15) == int(ctx.settings["before"]), "hours not freed once")
