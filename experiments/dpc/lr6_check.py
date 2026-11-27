"""DPC lab 6 (O6.1-O6.3): the owner of the role, the registered generations and the check of the history.

    experiments/run.sh dpc-lr6-transition | dpc-lr6-pause | dpc-lr6-unfenced
Settings: token, expect_ok (yes | no), garage (optional). Base: dpc.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _dpc


def scenario(ctx):
    h = _dpc.auth(ctx)
    role = ctx.request("GET", "/v1/coordinator", service="dpc", headers=h, label="coordinator").json()
    ctx.check(role["owner"] in ("coordinator-a", "coordinator-b"), f"no owner of the role: {role}")
    garage = ctx.settings.get("garage")
    check = ctx.request("GET", "/v1/history/check" + (f"?garage_id={garage}" if garage else ""), service="dpc",
                        headers=h, label="history-check").json()
    want = ctx.settings.get("expect_ok", "yes") == "yes"
    ctx.check(check["ok"] == want, f"history check ok={check['ok']}, expected {want}: {check['violations'][:2]}")
    ctx.request("GET", "/v1/history?limit=20" + (f"&garage_id={garage}" if garage else ""), service="dpc",
                headers=h, label="history")
