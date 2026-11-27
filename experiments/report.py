"""Formatters of the outputs of experiments/run.sh: read JSON of the public APIs (stdin) and print one table.

No experiment logic here: the requests are made by the kit tools and curl; this only turns the answers of
GET /metrics, /v1/garage, /v1/entries, /v1/compute, /v1/panel and the Ray State API into short lines.
    curl -s localhost:8000/metrics | python experiments/report.py metrics queue_length rejected
"""

import collections
import json
import statistics
import sys


def pct(values: list[float]) -> str:
    v = sorted(values)
    q = statistics.quantiles(v, n=100, method="inclusive") if len(v) > 1 else v * 99
    return f"n={len(v)} p50={q[49]:.1f} p95={q[94]:.1f} p99={q[98]:.1f} max={v[-1]:.1f}"


def main() -> None:
    what, args = sys.argv[1], sys.argv[2:]
    data = json.load(sys.stdin)
    if what == "metrics":
        print({k: data[k] for k in args if k in data})
    elif what == "garage":
        print({k: data[k] for k in ("garage_id", "spots", "occupied", "inside", "invariant_ok", "mode", "execution")})
    elif what == "owner":
        print(data["owner"])
    elif what == "marks":  # time marks of the last requests of a garage (O1.5)
        items = [e for e in data["items"] if e.get("total_ms") is not None]
        for f in ("queue_wait_ms", "processing_ms", "total_ms", "delivery_wait_ms"):
            values = [e[f] for e in items if e.get(f) is not None]
            print(f"{f:17} {pct(values) if values else 'n=0'}")
    elif what == "states":
        print("states of the last requests:", dict(collections.Counter(
            e["state"] + ("/" + e["reason"] if e["reason"] else "") for e in data["items"])))
    elif what == "compute":  # the finished jobs, oldest first; args[0]: CSV workers,seconds for tools/bench_table.py
        jobs = [j for j in data["items"] if j["state"] == "done"][::-1]
        with open(args[0], "w", encoding="utf-8") as f:
            f.write("workers,seconds\n")
            for j in jobs:
                r, p = j["result"], j["params"]
                f.write(f"{r['workers']},{r['seconds']}\n")
                print(f"p={r['workers']} {r['mode']:5} n={r['n']:>10} value={r['value']:.6f} rel_error={r['rel_error']:.2e} "
                      f"in_tolerance={r['within_tolerance']} seconds={r['seconds']:.3f} processes={r['timing']['processes']}")
    elif what == "accuracy":  # E(n/2)/E(n) by interval and method (O2.2)
        previous: dict = {}
        for j in [j for j in data["items"] if j["state"] == "done"][::-1]:
            r, p = j["result"], j["params"]
            key, e = (p["b"], r["method"]), r["abs_error"]
            ratio = f"{previous[key] / e:.2f}" if key in previous and e else "-"
            print(f"[0;{p['b']:g}] {r['method']:9} n={r['n']:6} E={e:.3e} E(n/2)/E(n)={ratio}")
            previous[key] = e
    elif what == "ray_attempts":  # failed attempts of process_entry in the Ray State API (O3.4)
        failed = data["data"]["result"]["result"]
        print(f"failed attempts of process_entry: {len(failed)}",
              dict(collections.Counter(t.get("error_type") for t in failed)))
        for t in failed[-3:]:
            print(" ", t["task_id"][:16], "attempt", t.get("attempt_number"), t["state"], t.get("error_type"))
    elif what == "control":  # the panel of the control example = expected.json of the kit
        with open(args[0], encoding="utf-8") as f:
            expected = json.load(f)
        got = sorted((w["window_start"], w["garage_id"], w["entries"], w["exits"]) for w in data["windows"])
        want = sorted((e["window_start"], e["gate_id"], e["in"], e["out"]) for e in expected)
        print(f"windows {len(got)}; equal to expected.json of the kit: {got == want}")
    elif what == "events":
        w = data["windows"]
        print(f"{args[0]}: {len(w)} windows, {sum(x['entries'] + x['exits'] for x in w)} events counted")
    elif what == "job":
        print({k: data.get(k) for k in ("run", "state", "seconds", "exit_code")})
    elif what == "run":
        print(data["run"])


if __name__ == "__main__":
    main()
