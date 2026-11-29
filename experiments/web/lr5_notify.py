"""Web lab 5: notifications of one user made at once (each booking writes «Spot confirmed» in its transaction).

    experiments/run.sh web-lr5-feed      (--runs 50 --concurrency 50, while the clients of lr5_feed.py listen)
Settings: day, auth (a token of user1).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    # one session for the 50 at once (--set auth): 50 argon2 logins at once would time out, not the feed
    auth = {"Authorization": f"Bearer {ctx.settings['auth']}"} if ctx.settings.get("auth") else _web.login(ctx)
    ctx.wait(ctx.random.uniform(0, 3))  # starts spread over 3 s
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="book",
                body={"level_id": "mall-1", "from_hour": _web.hour(ctx.settings["day"], 6 + ctx.index % 12),
                      "hours": 1, "plate": f"NTF{ctx.index:04d}"})
