"""Web lab 6 (O6.1): one booking at a step of the change, on the database of experiments/web/steps.compose.yaml.

    experiments/run.sh web-lr6-steps
Settings: day, phase: n (a client of version N: no spot_type, 201), regular (spot_type regular, 201),
ev-off (spot_type ev while the flag is off, 422), ev-on (spot_type ev after the flag, 201). Base: web (:8011).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _web

EXPECT = {"n": (None, 201), "regular": ("regular", 201), "ev-off": ("ev", 422), "ev-on": ("ev", 201)}


def scenario(ctx):
    spot_type, status = EXPECT[ctx.settings["phase"]]
    auth = _web.login(ctx)
    body = {"level_id": "mall-1", "from_hour": _web.hour(ctx.settings["day"], 6 + ctx.index % 12), "hours": 1,
            "plate": f"STP{ctx.index:04d}"}
    if spot_type:
        body["spot_type"] = spot_type
    r = ctx.request("POST", "/v1/bookings", service="web", headers=_web.key(auth), body=body, expected=(status,),
                    label=ctx.settings["phase"])
    if status == 201 and spot_type:
        ctx.check(r.json().get("spot_type") == spot_type, f"answer spot_type {r.json().get('spot_type')}")
