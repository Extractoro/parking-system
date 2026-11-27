"""Web lab 6 (O6.3, O6.4): the load during a rolling update, the long requests during SIGTERM, the flag.

    experiments/run.sh web-lr6-rolling   --set phase=load: --duration 60 --rate 8 while tools/rolling-update.sh runs
    experiments/run.sh web-lr6-drain     --set phase=long: 6 requests of 6 s on app-a at once, SIGTERM in their middle
    experiments/run.sh web-lr6-flag      --set phase=flag --set ev=on|off: EV booking follows the flag ev-booking

Counting rule of O6.4 (decision M49): every HTTP attempt counts; a technical error is 5xx or no answer; the
client repeats a technical error with the same Idempotency-Key up to 3 times and every failed attempt is
counted (label "technical" in requests.csv). 409 is a refusal by the rules, not an error.
Settings: day, auth (a token of user1), phase, ev.
"""

import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web

TECHNICAL = (0, 500, 502, 503, 504)


def attempt(ctx, method, path, ok=(200,), **kw):
    """One user action: up to 1 + 3 attempts with the same key while the answer is technical."""
    for _ in range(4):
        try:
            r = ctx.request(method, path, expected=ok + TECHNICAL, **kw)
        except Exception as exc:
            if type(exc).__name__ == "CheckFailed":
                raise
            ctx.wait(0.5)
            continue
        if r.status not in TECHNICAL:
            return r
        ctx.wait(0.5)
    ctx.check(False, f"{method} {path}: still technical after 3 repeats")


def scenario(ctx):
    phase = ctx.settings["phase"]
    auth = {"Authorization": f"Bearer {ctx.settings['auth']}"}
    if phase == "long":
        ctx.wait(float(ctx.settings["start"]) - time.time())  # all six start together; SIGTERM comes 2 s later
        r = ctx.request("GET", "/v1/garages?debug_delay_ms=6000", service="app_a", label="long")
        ctx.check(r.headers.get("x-instance") == "app-a", "not answered by app-a")
        return
    if phase == "flag":
        status = 201 if ctx.settings["ev"] == "on" else 422
        features = ctx.request("GET", "/v1/garages", service="web", label="catalog").json()["features"]
        ctx.check(features["ev_booking"] == (ctx.settings["ev"] == "on"), f"catalog features {features}")
        ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(status,), label="ev",
                    body={"level_id": "mall-1", "from_hour": _web.hour(ctx.settings["day"], 7), "hours": 1,
                          "plate": "EV00001", "spot_type": "ev"})
        return
    # load: a read and a booking with its own key, repeated on technical errors with the same key
    attempt(ctx, "GET", "/v1/garages", service="web", label="catalog")
    headers = _web.key(auth, f"exp-roll-{uuid.uuid4()}")
    attempt(ctx, "POST", "/v1/bookings", service="web", headers=headers, ok=(201, 409), label="book",
            body={"level_id": "mall-2", "from_hour": _web.hour(ctx.settings["day"], 6 + ctx.index % 12),
                  "hours": 1, "plate": f"ROL{ctx.index:04d}"})
