"""DPC lab 4 (O4.2, O4.3, D4.3): the Spark report through the API equals the reference computed without Spark.

    experiments/run.sh dpc-lr4-report      small and big set
    experiments/run.sh dpc-lr4-executor    a Spark worker is killed during the refresh (O4.5)
POST /v1/reports/main/refresh -> GET /v1/reports/main until the job is not running -> the pointer names the
new run -> GET /v1/reports/main/reference over the same set -> rows equal by garage_id (counts and sums
exactly, averages within 1e-9).
Settings: token, dataset (small | big). Base: dpc.
"""

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dpc


def scenario(ctx):
    h = _dpc.auth(ctx)
    start = ctx.request("POST", "/v1/reports/main/refresh", service="dpc", headers=h, expected=(202,),
                        body={"dataset": ctx.settings.get("dataset", "small")}, label="refresh").json()
    run = start["job"]["run"]
    report = ctx.poll("/v1/reports/main", service="dpc", headers=h, interval=2, label="report",
                      done=lambda r: r.json()["job"]["state"] not in ("running", "submitted")).json()
    ctx.check(report["job"]["run"] == run and report["job"]["state"] == "done", f"job {report['job']}")
    ctx.check(report["published"]["run"] == run, "the pointer does not name the new run")
    ref = ctx.request("GET", "/v1/reports/main/reference", service="dpc", headers=h, label="reference").json()
    ctx.check(ref["facts"] == report["published"]["facts"], "the reference read another set")
    left = {r["garage_id"]: r for r in report["rows"]}
    right = {r["garage_id"]: r for r in ref["rows"]}
    ctx.check(left.keys() == right.keys(), "different garages")
    for g, a in left.items():
        b = right[g]
        for f in ("sessions", "total_minutes", "revenue_minor"):
            ctx.check(a[f] == b[f] and type(a[f]) is int, f"{g}.{f}: {a[f]!r} != {b[f]!r}")
        ctx.check(math.isclose(a["avg_minutes"], b["avg_minutes"], rel_tol=1e-9, abs_tol=1e-9), f"{g}.avg_minutes")
