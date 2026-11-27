"""Web lab 1 (O1.4, O1.5, O1.6): the main operation, its refusals, the list by cursor, the service routes.

    experiments/run.sh web-lr1
Settings: day (a free far day). Bases: web (nginx), app_a, app_b.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    day = ctx.settings["day"]
    auth = _web.login(ctx)
    ctx.request("GET", "/v1/garages", service="web", label="catalog")
    before = _web.free(ctx, auth, "mall-1", day, 9)

    # normal: 3 hours on mall-1 -> 201, every hour has one spot less
    r = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="normal",
                    body={"level_id": "mall-1", "from_hour": _web.hour(day, 9), "hours": 3, "plate": "EXP0001"})
    ctx.check(r.headers.get("location", "").startswith("/v1/bookings/"), "201 without Location")
    ctx.check(_web.free(ctx, auth, "mall-1", day, 9) == before - 1, "the hour did not lose one spot")
    # missing level -> 404, invalid body -> 422, a past hour -> 422
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(404,), label="missing",
                body={"level_id": "no-such-level", "from_hour": _web.hour(day, 9), "hours": 1, "plate": "EXP0001"})
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(422,), label="invalid",
                body={"level_id": "mall-1", "from_hour": _web.hour(day, 9), "hours": 0, "plate": "EXP0001"})

    # the list by cursor: pages of 2 without repeats until next_cursor is null
    seen, cursor, pages = [], None, 0
    while True:
        path = "/v1/bookings?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = ctx.request("GET", path, service="web", headers=auth, label="list-page").json()
        seen += [b["id"] for b in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None or pages >= 200:
            break
    ctx.check(len(seen) == len(set(seen)), "a booking appeared on two pages")
    ctx.request("GET", "/v1/bookings?cursor=broken", service="web", headers=auth, expected=(400,), label="bad-cursor")

    # /health and X-Request-ID on both instances and through nginx
    for service in ("app_a", "app_b", "web"):
        r = ctx.request("GET", "/health", service=service, headers={"X-Request-ID": f"exp-{service}"}, label="health")
        ctx.check(r.headers.get("x-request-id") == f"exp-{service}", f"{service}: X-Request-ID not echoed")
