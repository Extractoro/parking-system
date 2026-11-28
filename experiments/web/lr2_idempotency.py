"""Web lab 2 (O2.2, D2.4, D2.5): the Idempotency-Key, the version in If-Match, the repeated cancellation.

    experiments/run.sh web-lr2-idempotency
Settings: day. Bases: web, app_a, app_b.
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    day = ctx.settings["day"]
    auth = _web.login(ctx)
    body = {"level_id": "mall-2", "from_hour": _web.hour(day, 12), "hours": 2, "plate": "IDEM001"}
    k = f"exp-{uuid.uuid4()}"
    before = _web.free(ctx, auth, "mall-2", day, 12)

    # the same key and body on the other instance -> the same booking, Idempotent-Replayed
    a = ctx.request("POST", "/v1/bookings", service="app_a", headers=_web.key(auth, k), body=body,
                    expected=(201,), label="key-first")
    b = ctx.request("POST", "/v1/bookings", service="app_b", headers=_web.key(auth, k), body=body,
                    expected=(201,), label="key-repeat")
    ctx.check(a.json()["id"] == b.json()["id"], "the repeat made another booking")
    ctx.check(b.headers.get("idempotent-replayed") == "true", "no Idempotent-Replayed on the repeat")
    ctx.check(_web.free(ctx, auth, "mall-2", day, 12) == before - 1, "the hours were taken twice")
    # another body with the key -> 422; no key -> 400
    ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth, k), body={**body, "plate": "OTHER01"},
                expected=(422,), label="key-other-body")
    ctx.request("POST", "/v1/bookings", service="web", headers=auth, body=body, expected=(400,), label="no-key")

    # D2.4: the plate change needs If-Match; an old version -> 412 with the current ETag
    path = f"/v1/bookings/{a.json()['id']}"
    etag = ctx.request("GET", path, service="web", headers=auth, label="get").headers["etag"]
    ctx.request("PATCH", path, service="web", headers=auth, body={"plate": "IDEM002"}, expected=(428,),
                label="patch-no-if-match")
    ctx.request("PATCH", path, service="web", headers={**auth, "If-Match": etag}, body={"plate": "IDEM002"},
                label="patch")
    stale = ctx.request("PATCH", path, service="web", headers={**auth, "If-Match": etag}, body={"plate": "IDEM003"},
                        expected=(412,), label="patch-stale")
    ctx.check(stale.headers.get("etag") != etag, "412 without the current ETag")

    # D2.5: cancel twice -> 200 both times, the hours are freed once
    ctx.request("POST", path + "/cancel", service="app_a", headers=auth, label="cancel")
    again = ctx.request("POST", path + "/cancel", service="app_b", headers=auth, label="cancel-again")
    ctx.check(again.json()["status"] == "cancelled", "the repeat did not answer the cancelled state")
    ctx.check(_web.free(ctx, auth, "mall-2", day, 12) == before, "the hours were not freed exactly once")
