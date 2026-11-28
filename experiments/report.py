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


def profile() -> None:
    """Collapsed stacks of py-spy (--format raw: "frame;frame;... count"): the share of samples by the innermost
    function and by the function of this project nearest to it."""
    leaf, own, total = collections.Counter(), collections.Counter(), 0
    for line in sys.stdin:
        stack, _, count = line.rstrip().rpartition(" ")
        if not count.isdigit():
            continue
        frames, n = stack.split(";"), int(count)
        total += n
        leaf[frames[-1].split(" (")[0]] += n
        mine = [f for f in frames if "parking_dpc" in f]
        own[mine[-1].split(" (")[0] if mine else "(outside parking_dpc)"] += n
    print(f"samples {total}")
    for title, counter in (("innermost function", leaf), ("nearest function of parking_dpc", own)):
        print(f"-- by {title}:")
        for name, n in counter.most_common(6):
            print(f"  {100 * n / total:5.1f} %  {name}")


def window_delays(windows: list[dict], path: str, t0: int, t1: int, watermark_min: int, offset_ms: int) -> list[float]:
    """written_at of a window minus the send moment of the first event (in file order) whose event time reaches
    window_end + watermark_min: with watermark_min = the watermark of the run that event moves the watermark past
    the window end (the processing delay); with 0 it is the first event after the window end in event time (the
    delay of the result as the user of the panel sees it, the watermark wait included).
    The send moments are spread evenly between the start t0 and the end t1 of the paced sending (host clock,
    epoch ms); offset_ms = clock of PostgreSQL minus clock of the host."""
    from datetime import datetime, timedelta

    with open(path, encoding="utf-8") as f:
        times = [datetime.fromisoformat(json.loads(line)["event_time"]) for line in f if line.strip()]
    sent = [t0 + (t1 - t0) * i / max(len(times) - 1, 1) for i in range(len(times))]
    wm, delays, running = timedelta(minutes=watermark_min), [], []
    peak = None
    for t in times:  # the largest event time seen up to each line
        peak = t if peak is None or t > peak else peak
        running.append(peak)
    for w in windows:
        need = datetime.fromisoformat(w["window_end"]) + wm
        i = next((k for k, p in enumerate(running) if p >= need), None)
        if i is None:
            continue
        written = datetime.fromisoformat(w["written_at"]).timestamp() * 1000 - offset_ms
        delays.append((written - sent[i]) / 1000)
    return delays


def main() -> None:
    what, args = sys.argv[1], sys.argv[2:]
    if what == "profile":
        return profile()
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
    elif what == "jobs":  # the finished jobs, oldest first, as JSON for experiments/dpc/lr2_plots.py
        jobs = [j for j in data["items"] if j["state"] == "done"][::-1]
        rows = [{"workers": j["result"]["workers"], "seconds": j["result"]["seconds"], "method": j["result"]["method"],
                 "n": j["result"]["n"], "b": j["params"]["b"], "abs_error": j["result"]["abs_error"]} for j in jobs]
        with open(args[0], "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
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
    elif what == "delay":  # O5.3: the delay of the result of every window (args: file, t0_ms, t1_ms, wm_min, offset_ms)
        for wm, what in ((0, "the first event after the window end"), (int(args[3]), "the event that closed it")):
            d = window_delays(data["windows"], args[0], int(args[1]), int(args[2]), wm, int(args[4]))
            print(f"delay of the result from {what}, s: median {statistics.median(d):.1f}, min {min(d):.1f}, "
                  f"max {max(d):.1f} ({len(d)} windows)")
    elif what == "events":
        w = data["windows"]
        print(f"{args[0]}: {len(w)} windows, {sum(x['entries'] + x['exits'] for x in w)} events counted")
    elif what == "job":
        print({k: data.get(k) for k in ("run", "state", "seconds", "exit_code")})
    elif what == "run":
        print(data["run"])


if __name__ == "__main__":
    main()
