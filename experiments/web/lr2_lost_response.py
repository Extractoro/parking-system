"""Web lab 2 (O2.3): the answer is lost after COMMIT; the client repeats with the same key on the other instance.

    experiments/run.sh web-lr2-lost-response
The wrapper arms fault("after_commit_before_response") on app-a (a file in the shared volume /faults). Here: the
POST to app-a gets no answer (the process dies after COMMIT), the same request with the same key to app-b gets
the stored 201 (Idempotent-Replayed) with the same booking, and the hours were taken once.
Settings: day. Bases: app_a, app_b.
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web


def scenario(ctx):
    day = ctx.settings["day"]
    auth = _web.login(ctx, service="app_b")
    body = {"level_id": "mall-1", "from_hour": _web.hour(day, 14), "hours": 2, "plate": "LOST001"}
    k = f"exp-{uuid.uuid4()}"
    before = _web.free(ctx, auth, "mall-1", day, 14, service="app_b")
    try:
        ctx.request("POST", "/v1/bookings", service="app_a", headers=_web.key(auth, k), body=body,
                    expected=(201,), label="lost")
        lost = False
    except Exception as exc:  # noqa: BLE001 - no answer (a transport error) is the expected outcome
        lost = type(exc).__name__ != "CheckFailed"
    ctx.check(lost, "app-a answered: the fault was not armed")
    r = ctx.request("POST", "/v1/bookings", service="app_b", headers=_web.key(auth, k), body=body,
                    expected=(201,), label="repeat")
    ctx.check(r.headers.get("idempotent-replayed") == "true", "the repeat was not a replay")
    ctx.check(r.headers.get("x-instance") == "app-b", "the repeat did not reach app-b")
    ctx.check(_web.free(ctx, auth, "mall-1", day, 14, service="app_b") == before - 1, "hours taken not once")
