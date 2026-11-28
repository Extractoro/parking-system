"""DPC lab 5 (O5.1, O5.4, O5.5): the panel of the streaming job equals the same windows computed without Spark.

    experiments/run.sh dpc-lr5-main | dpc-lr5-dedup | dpc-lr5-restart | dpc-lr5-control
GET /v1/panel?run=R until the windows stop changing (the stream finalized everything the watermark allows),
then GET /v1/panel/batch?run=R over the file of that run: the same windows by (garage_id, window_start).
With --set same_as=R2 the panel of R must also equal the panel of R2 (duplicates, restart).
Settings: token, run, same_as (optional), late (yes: stream <= batch, O5.3), settle (default 15 s). Base: dpc.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dpc


def windows(rows):
    return {(w["garage_id"], w["window_start"]): (w["window_end"], w["entries"], w["exits"]) for w in rows}


def panel(ctx, run):
    return windows(ctx.request("GET", f"/v1/panel?run={run}", service="dpc", headers=_dpc.auth(ctx),
                               label="panel").json()["windows"])


def scenario(ctx):
    run, settle = ctx.settings["run"], float(ctx.settings.get("settle", 15))
    stable, last = 0.0, None
    while stable < settle:  # the stream writes windows as the watermark passes them
        now = panel(ctx, run)
        stable = stable + 3 if now == last and now else 0.0
        last = now
        ctx.wait(3)
    batch = windows(ctx.request("GET", f"/v1/panel/batch?run={run}", service="dpc", headers=_dpc.auth(ctx),
                                label="batch").json()["windows"])
    if ctx.settings.get("late") == "yes":  # O5.3: the stream drops what is later than the watermark, never adds
        ctx.check(all(k in batch and v[1] <= batch[k][1] and v[2] <= batch[k][2] for k, v in last.items()),
                  "a window of the stream counted more than the batch")
    else:
        ctx.check(last == batch, f"stream {len(last)} windows != batch {len(batch)}: "
                                 f"{sorted(set(last.items()) ^ set(batch.items()))[:3]}")
    if ctx.settings.get("same_as"):
        ctx.check(last == panel(ctx, ctx.settings["same_as"]), f"run {run} != run {ctx.settings['same_as']}")
