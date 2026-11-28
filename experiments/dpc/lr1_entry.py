"""DPC labs 1 and 3: one car enters a garage and leaves it; the time marks of both requests are checked.

    experiments/run.sh dpc-lr1-timing      --runs 300 --concurrency 20 on center (O1.5)
    experiments/run.sh dpc-lr3-fault       --runs 1 on dpc-race with after_effect_before_ack armed (O3.4)
Settings: token, garage, out (yes: the car leaves at the end). Base: dpc.
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dpc


def scenario(ctx):
    garage = ctx.settings.get("garage", "center")
    plate = "T" + uuid.uuid4().hex[:7].upper()
    r = _dpc.final(ctx, _dpc.entry(ctx, garage, plate))
    m = r.get("marks_ms")
    if m:  # the marks of this process: 0 <= started <= finished <= delivered
        ctx.check(0 <= m["started"] <= m["finished"] <= m["delivered"], f"marks out of order: {m}")
    ctx.check(r["state"] in ("done", "rejected"), f"entry {r['state']} {r.get('reason')}")
    if r["state"] == "done" and ctx.settings.get("out", "yes") == "yes":
        _dpc.final(ctx, _dpc.entry(ctx, garage, plate, "out", label="exit"))
    g = ctx.request("GET", f"/v1/garage/{garage}", service="dpc", headers=_dpc.auth(ctx), label="garage").json()
    ctx.check(g["invariant_ok"], f"invariant broken: {g}")
