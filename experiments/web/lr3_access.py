"""Web lab 3 (O3.1-O3.4): the session on both instances, logout, foreign objects, the staff function.

    experiments/run.sh web-lr3
Settings: day. Bases: web, app_a, app_b. CORS is checked by the wrapper (preflight) and in the browser
(tools/evil-origin).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    day = ctx.settings["day"]
    # login on app-a, the token works on app-b
    a = _web.login(ctx, "user1", service="app_a")
    me = ctx.request("GET", "/v1/me", service="app_b", headers=a, label="me-on-b").json()
    ctx.check(me["login"] == "user1" and me["role"] == "user", "wrong user on app-b")
    # the same 401 for a wrong password and an unknown login
    w = ctx.request("POST", "/v1/auth/login", service="web", body={"login": "user1", "password": "nope"},
                    expected=(401,), label="wrong-password").json()
    u = ctx.request("POST", "/v1/auth/login", service="web", body={"login": "nobody", "password": "nope"},
                    expected=(401,), label="unknown-login").json()
    ctx.check((w["type"], w["detail"]) == (u["type"], u["detail"]), "the 401 tells the login exists")

    # a booking of user2 is the same 404 for user1 as a missing id
    b = _web.login(ctx, "user2")
    own = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(b), expected=(201,), label="book",
                      body={"level_id": "mall-1", "from_hour": _web.hour(day, 16), "hours": 1, "plate": "ACC0002"})
    foreign = ctx.request("GET", f"/v1/bookings/{own.json()['id']}", service="web", headers=a, expected=(404,),
                          label="foreign").json()
    missing = ctx.request("GET", "/v1/bookings/no-such-id", service="web", headers=a, expected=(404,),
                          label="missing").json()
    ctx.check((foreign["type"], foreign["detail"]) == (missing["type"], missing["detail"]), "foreign != missing")
    ctx.request("POST", f"/v1/bookings/{own.json()['id']}/cancel", service="web", headers=a, expected=(404,),
                label="foreign-cancel")

    # the staff function: user -> 403, staff -> 200 twice, then open again
    ctx.request("POST", "/v1/levels/mall-2/close", service="web", headers=a, expected=(403,), label="close-user")
    staff = _web.login(ctx, "staff1")
    ctx.request("POST", "/v1/levels/mall-2/close", service="web", headers=staff, label="close-staff")
    ctx.request("POST", "/v1/levels/mall-2/close", service="web", headers=staff, label="close-staff-again")
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(a), expected=(409,), label="book-closed",
                body={"level_id": "mall-2", "from_hour": _web.hour(day, 16), "hours": 1, "plate": "ACC0001"})
    ctx.request("POST", "/v1/levels/mall-2/open", service="web", headers=staff, label="open-staff")

    # logout on app-a: the token is refused on both instances, a repeated logout is 204 too
    ctx.request("POST", "/v1/auth/logout", service="app_a", headers=a, expected=(204,), label="logout")
    for service in ("app_a", "app_b"):
        r = ctx.request("GET", "/v1/me", service=service, headers=a, expected=(401,), label="after-logout")
        ctx.check("invalid_token" in r.headers.get("www-authenticate", ""), "no invalid_token challenge")
    ctx.request("POST", "/v1/auth/logout", service="web", headers=a, expected=(204,), label="logout-again")
