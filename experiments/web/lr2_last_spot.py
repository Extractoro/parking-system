"""Web lab 2 (O2.1): many users at once book overlapping intervals of the level race-test (1 spot).

    experiments/run.sh web-lr2-last-spot [protected|unprotected]
Run with --runs 20 --concurrency 20 per round: every scenario books one of the intervals below (by its index),
through nginx, so app-a and app-b both serve. The wrapper logs in once (--set auth1, auth2) and gives a start
moment (--set start, epoch seconds): all 20 requests leave together, as with a barrier. 201 or 409 no-free-spots are both expected answers; the
invariant (no hour with more bookings than spots) is checked afterwards by experiments/sql/invariant.sql.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web

INTERVALS = [(9, 3), (10, 2), (8, 2), (11, 1), (9, 1)]  # (UTC hour, hours): they overlap pairwise


def scenario(ctx):
    auth = {"Authorization": f"Bearer {ctx.settings[('auth1', 'auth2')[ctx.index % 2]]}"}
    if ctx.settings.get("phase") == "prepare":
        # the hour rows exist before the race (a booking 08:00-12:00 cancelled at once): on new hours the
        # concurrent INSERT of the same rows waits on the unique index, which hides the lost update (PC-2)
        r = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="prepare",
                        body={"level_id": "race-test", "from_hour": _web.hour(ctx.settings["day"], 8), "hours": 4,
                              "plate": "PREP001"})
        ctx.request("POST", f"/v1/bookings/{r.json()['id']}/cancel", service="web", headers=auth, label="prepare")
        return
    ctx.wait(float(ctx.settings["start"]) - time.time())  # the barrier: every request starts at the same moment
    at, hours = INTERVALS[ctx.index % len(INTERVALS)]
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201, 409), label="book",
                body={"level_id": "race-test", "from_hour": _web.hour(ctx.settings["day"], at), "hours": hours,
                      "plate": f"RACE{ctx.index:03d}"})
