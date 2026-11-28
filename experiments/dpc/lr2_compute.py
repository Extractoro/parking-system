"""DPC lab 2 (O2.2-O2.4): one computation through the API, from POST to its final state.

    experiments/run.sh dpc-lr2-bench | dpc-lr2-modes | dpc-lr2-accuracy
The wrapper runs it with the parameters of each point and then reads GET /v1/compute (all jobs with their
times, errors and modes) for the tables; tools/bench_table.py turns workers,seconds into the speedup table.
Settings: token, workers, n, method, mode, a, b, block (optional), tolerance (no: do not check, O2.2). A busy service (429) is waited for.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dpc


def scenario(ctx):
    s = ctx.settings
    body = {"a": float(s.get("a", 0)), "b": float(s.get("b", 14)), "n": int(s["n"]), "workers": int(s["workers"]),
            "method": s.get("method", "midpoint"), "mode": s.get("mode", "local")}
    if s.get("block"):
        body["block"] = int(s["block"])
    while True:
        r = ctx.request("POST", "/v1/compute", service="dpc", headers=_dpc.auth(ctx), body=body, expected=(202, 429),
                        label="compute")
        if r.status == 202:
            break
        ctx.wait(float(r.headers.get("retry-after", "2")))
    job = ctx.poll(r.headers["location"], service="dpc", headers=_dpc.auth(ctx), interval=0.2, label="job",
                   done=lambda x: x.json()["state"] != "running").json()
    ctx.check(job["state"] == "done", f"job {job['state']} {job['error']}")
    if body["mode"] != "none" and s.get("tolerance", "yes") == "yes":  # none may lose updates (O2.4); small n of O2.2
        ctx.check(job["result"]["within_tolerance"], f"rel_error {job['result']['rel_error']}")
