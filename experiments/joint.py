"""The joint scenario Web -> DPC -> Web (the same steps as `scenario` of checks.yaml).

    experiments/run.sh joint-e2e
1. Web: login user1, a booking of the current hour on center-1 -> 201.
2. Web: POST /v1/bookings/{id}/entries -> 202; the operation until succeeded (the barrier opened).
3. DPC: the relay sent the entry: GET /v1/entries?garage_id=center finds the request with event_id = operation
   id in state done; GET /v1/garage/center -> invariant_ok.
4. Web: GET /v1/bookings/{id} -> status entered (computed from the entries of DPC).
5. The same Idempotency-Key again -> the same operation; DPC still has one request for it.
The car leaves the garage at the end (DPC exit). Bases: web, dpc. Settings: token (DPC).
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "web"))
sys.path.insert(0, str(Path(__file__).parent / "dpc"))
import _dpc
import _web


def scenario(ctx):
    auth, dpc = _web.login(ctx), _dpc.auth(ctx)
    plate = "J" + uuid.uuid4().hex[:7].upper()
    b = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), expected=(201,), label="web-book",
                    body={"level_id": "center-1", "from_hour": _web.current_hour(), "hours": 2, "plate": plate}).json()
    k = f"joint-{uuid.uuid4()}"
    op = ctx.request("POST", f"/v1/bookings/{b['id']}/entries", service="web", headers=_web.key(auth, k),
                     expected=(202,), label="web-entry").json()
    op = ctx.poll(f"/v1/operations/{op['id']}", service="web", headers=auth, interval=1, label="web-operation",
                  done=lambda r: r.json()["state"] in ("succeeded", "failed")).json()
    ctx.check(op["state"] == "succeeded", f"operation {op['state']} {op['error']}")

    def dpc_request(r):
        return [e for e in r.json()["items"] if e["event_id"] == op["id"]]

    found = ctx.poll("/v1/entries?garage_id=center&limit=100", service="dpc", headers=dpc, interval=1,
                     label="dpc-entries", done=lambda r: any(e["state"] == "done" for e in dpc_request(r)))
    ctx.check(len(dpc_request(found)) == 1, "DPC has not exactly one request for the operation")
    g = ctx.request("GET", "/v1/garage/center", service="dpc", headers=dpc, label="dpc-garage").json()
    ctx.check(g["invariant_ok"], f"DPC invariant: {g}")

    ctx.poll(f"/v1/bookings/{b['id']}", service="web", headers=auth, interval=1, label="web-booking",
             done=lambda r: r.json()["status"] == "entered")
    again = ctx.request("POST", f"/v1/bookings/{b['id']}/entries", service="web", headers=_web.key(auth, k),
                        expected=(202,), label="web-entry-repeat").json()
    ctx.check(again["id"] == op["id"], "the repeated key started another operation")
    after = ctx.request("GET", "/v1/entries?garage_id=center&limit=100", service="dpc", headers=dpc,
                        label="dpc-entries")
    ctx.check(len(dpc_request(after)) == 1, "the repeat reached DPC twice")
    _dpc.final(ctx, _dpc.entry(ctx, "center", plate, "out", label="dpc-exit"))
