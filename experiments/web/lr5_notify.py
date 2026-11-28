"""Web lab 5: notifications of one user made at once (each booking writes «Spot confirmed» in its transaction).

    experiments/run.sh web-lr5-feed      (--runs 50 --concurrency 50, while the clients of lr5_feed.py listen)
    experiments/run.sh web-lr5-ending    (--set phase=book, then phase=check after two rounds of the worker)
Settings: day; phase and plate (ending only).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    # one session for the 50 at once (--set auth): 50 argon2 logins at once would time out, not the feed
    auth = {"Authorization": f"Bearer {ctx.settings['auth']}"} if ctx.settings.get("auth") else _web.login(ctx)
    phase = ctx.settings.get("phase", "notify")
    if phase == "notify":
        ctx.wait(ctx.random.uniform(0, 3))  # starts spread over 3 s
        ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="book",
                    body={"level_id": "mall-1", "from_hour": _web.hour(ctx.settings["day"], 6 + ctx.index % 12),
                          "hours": 1, "plate": f"NTF{ctx.index:04d}"})
        return
    # «Бронювання закінчується за 15 хвилин»: a booking of the current hour, found by the worker's check
    plate = ctx.settings["plate"]  # new per run: the same key and body in both phases give the same booking
    body = {"level_id": "center-1", "from_hour": _web.current_hour(), "hours": 1, "plate": plate}
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth, f"exp-ending-{plate}"), body=body,
                expected=(201,), label="book")
    if phase == "check":
        items, after = [], 0
        while True:
            page = ctx.request("GET", f"/v1/me/notifications?after={after}&limit=50", service="web", headers=auth,
                               label="feed").json()
            items += page["items"]
            if page["next_after"] is None:
                break
            after = page["next_after"]
        ending = [n for n in items if n["type"] == "booking.ending" and plate in n["text"]]
        ctx.check(len(ending) == 1, f"booking.ending of the booking: {len(ending)} (two rounds must add it once)")
