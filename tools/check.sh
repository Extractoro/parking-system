#!/usr/bin/env bash
# One command that checks the done items of both courses on the running stand and prints "item - ok/fail".
#
#   tools/check.sh            all labs (about 15 minutes)
#   tools/check.sh web-lr4    one lab: web-lr1 ... web-lr6, dpc-lr1 ... dpc-lr6, joint
#
# Every line runs the tests of the lab (services/*/tests, against the stand) or a quick experiment of
# experiments/run.sh (an armed fault, a race). The long experiments (load, rolling update, Spark on the big set,
# streams) are separate commands: experiments/run.sh list. Nothing in the repository is written: the log and the
# raw outputs go to a temporary directory (CHECK_DIR, default $TMPDIR/parking-check).
set -uo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1 PYTHONUTF8=1
STAMP=$(date +%Y%m%d-%H%M%S)
CHECK_DIR=${CHECK_DIR:-${TMPDIR:-/tmp}/parking-check}
export RUNS=$CHECK_DIR/$STAMP
mkdir -p "$RUNS"
LOG=$RUNS/check.log

T() { uv run --only-group test pytest -q -p no:cacheprovider "$@"; }
E() { bash experiments/run.sh "$@"; }

CHECKS=(
  "web-lr1|O1.1-O1.6 model, booking, list by cursor, service routes|T services/web/tests/test_lr1.py"
  "web-lr2|O2.1-O2.3, D2.4-D2.5 invariant, idempotency, If-Match, cancel|T services/web/tests/test_lr2.py"
  "web-lr2|experiment: the same key and cancel from 5 workers at once|E web-lr2-concurrent"
  "web-lr2|experiment O2.3: the answer lost after COMMIT|E web-lr2-lost-response"
  "web-lr3|O3.1-O3.4 login, owner in SQL, staff, CORS|T services/web/tests/test_lr3.py"
  "web-lr4|O4.1-O4.5, D4.1 long operation, outbox, worker, relay|T services/web/tests/test_lr4.py"
  "web-lr4|experiment: the worker dies after the simulator answered, one effect|E web-lr4-worker"
  "web-lr5|O5.1-O5.4 tickets, two gateways, feed and head|T services/web/tests/test_lr5.py"
  "web-lr6|O6.1-O6.4 EV spots behind the flag, schemas 1 and 2, client N|T services/web/tests/test_lr6.py"
  "dpc-lr1|O1.1-O1.5, D1.4 queue, 429, rule, time marks, metrics|T services/dpc/tests/test_lr1.py"
  "dpc-lr2|O2.1-O2.4 integral in 1/2/4 processes, sum modes|T services/dpc/tests/test_lr2.py"
  "dpc-lr3|O3.1-O3.4 Ray tasks, receiver, repeated effect|T services/dpc/tests/test_lr3.py"
  "dpc-lr3|experiment O3.4: the task repeated after the effect|E dpc-lr3-fault"
  "dpc-lr4|O4.1-O4.5, D4.3 report = reference, pointer|T services/dpc/tests/test_lr4.py"
  "dpc-lr5|O5.1-O5.5 windows, duplicates, watermark, panel = batch|T services/dpc/tests/test_lr5.py"
  "dpc-lr6|O6.1-O6.3 generation, fenced writes, history check|T services/dpc/tests/test_lr6.py"
  "dpc-lr6|experiment: owner of the role and history check ok|E dpc-lr6-pause"
  "web-lr1|layers of parking_web and parking_dpc (import rule)|T services/web/tests/test_layers.py services/dpc/tests/test_layers.py"
  "joint|Web -> DPC -> Web: booking, barrier, entry in DPC, entered|E joint-e2e"
)

ok=0 fail=0
for line in "${CHECKS[@]}"; do
  IFS='|' read -r lab item cmd <<< "$line"
  [ -n "${1:-}" ] && [ "$1" != "$lab" ] && continue
  if $cmd >> "$LOG" 2>&1; then status=ok; ok=$((ok + 1)); else status=FAIL; fail=$((fail + 1)); fi
  printf '%-8s %-70s %s\n' "$lab" "$item" "$status"
done
echo "ok $ok, fail $fail (details: $LOG)"
[ "$fail" -eq 0 ]
