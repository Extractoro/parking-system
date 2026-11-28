#!/usr/bin/env bash
# One command per experiment of the 12 labs. Every experiment drives the system through its public APIs with a
# tool of the course kits (tools/workload, tools/load.py, tools/ws-fleet.mjs, tools/rolling-update.sh, ...);
# this file only prepares the mode (environment, armed faults, stopped services) and calls the tool.
#
#   experiments/run.sh <experiment>          e.g. experiments/run.sh web-lr2-last-spot
#   experiments/run.sh list                  all experiments
#
# The stand: docker compose up -d (README, "Запуск"). Raw outputs go to runs/ (not in git); the summary of every
# experiment is printed and written to results/<lab>/<experiment>.txt.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1 PYTHONUTF8=1

PY="uv run --no-project --python 3.14"
WEB=http://localhost:8080 APP_A=http://localhost:8001 APP_B=http://localhost:8002
DPC=http://localhost:8000 SIM=http://localhost:8090 TOKEN=${API_TOKEN:-dev-token}
STAMP=$(date +%Y%m%d-%H%M%S)

say() { printf '\n== %s\n' "$*"; }
# a far day (2041-2090) that no earlier run used
day() { $PY python -c "import datetime,random;print(datetime.date(2041,1,1)+datetime.timedelta(days=random.randrange(18000)))"; }

# workload <scenario> <name> [run.py options]: one run of a scenario, the summary line and the statuses.
# --rate 200: with --runs N the tool keeps all --concurrency workers busy (its default is 1 start per second,
# which would turn "20 at once" into 20 over 20 s); an own --rate given later wins.
workload() {
  local scenario=$1 name=$2; shift 2
  local out="runs/$name-$STAMP"
  $PY python tools/workload/run.py "experiments/$scenario" --out "$out" --rate 200 \
      --base web=$WEB --base app_a=$APP_A --base app_b=$APP_B --base dpc=$DPC --base sim=$SIM \
      --set token="$TOKEN" "$@" || true
  $PY python -c "import json,sys;s=json.load(open(sys.argv[1]));print('scenarios',s['scenarios'],'statuses',s['http_statuses'],'p95_s',s['request_latency_seconds'].get('p95'))" "$out/summary.json"
  grep -qE '"(failed|stopped)"' "$out/summary.json" && touch "runs/.failed-$STAMP" || true
  $PY python -c "import csv,collections,sys;c=collections.Counter((r['label'],r['status']) for r in csv.DictReader(open(sys.argv[1])));print('by label:',dict(sorted(c.items())))" "$out/requests.csv"
}
psql_app() { docker compose exec -T postgres psql -U app -d app -X -q "$@"; }
recreate() { docker compose up -d --no-deps --force-recreate "$@" >/dev/null 2>&1; }
ready() { for _ in $(seq 60); do curl -sf "$1" >/dev/null && return; sleep 1; done; echo "not ready: $1"; }

# ------------------------------------------------------------------ Web
web_lr1() { workload web/lr1_catalog.py web-lr1 --set day="$(day)"; }

web_lr2_last_spot() {
  for mode in protected unprotected; do
    say "INVARIANT_MODE=$mode: 10 rounds x 20 concurrent bookings of race-test (1 spot), a new day per round"
    INVARIANT_MODE=$mode recreate app-a app-b; ready $APP_A/ready; ready $APP_B/ready
    local days="" a1 a2; a1=$(user_token user1); a2=$(user_token user2)
    for round in $(seq 10); do
      local d; d=$(day); days="$days${days:+,}'$d'"
      [ -z "${NEW_HOURS:-}" ] && workload web/lr2_last_spot.py "web-lr2-last-spot-prepare-$mode-$round" --set day="$d"         --set auth1="$a1" --set auth2="$a2" --set phase=prepare >/dev/null
      workload web/lr2_last_spot.py "web-lr2-last-spot-$mode-$round" --runs 20 --concurrency 20 --set day="$d"         --set auth1="$a1" --set auth2="$a2" --set start=$(( $(date +%s) + 4 )) | grep -E '^scenarios {'
    done
    say "invariant on the days of this run ($mode), experiments/sql/invariant_day.sql"
    psql_app -v days="$days" < experiments/sql/invariant_day.sql
  done
  recreate app-a app-b; ready $APP_A/ready; ready $APP_B/ready
}

web_lr2_last_spot_new_hours() { NEW_HOURS=1 web_lr2_last_spot; }

web_lr2_idempotency() { workload web/lr2_idempotency.py web-lr2-idempotency --set day="$(day)"; }

web_lr2_concurrent() {
  local d k a; d=$(day); k="exp-par-$STAMP"; a=$(user_token user1)  # a fresh far day: mall-2 has all 40 free
  for phase in key cancel check; do
    say "phase $phase"
    local n=5; [ $phase = check ] && n=1
    workload web/lr2_concurrent.py "web-lr2-concurrent-$phase" --runs $n --concurrency $n \
      --set day="$d" --set k="$k" --set phase=$phase --set before=40 --set auth="$a" --set start=$(( $(date +%s) + 4 ))
  done
}

web_lr2_lost_response() {
  say "arm fault after_commit_before_response on app-a"
  docker compose exec -T app-a touch /faults/after_commit_before_response
  workload web/lr2_lost_response.py web-lr2-lost-response --set day="$(day)" --scenario-timeout 60
  say "log of app-a"; docker compose logs app-a --since 2m --no-log-prefix | grep -E '"fault.hit"|"app.started"' | tail -2
  ready $APP_A/ready
}

web_lr3() {
  workload web/lr3_access.py web-lr3 --set day="$(day)"
  say "CORS preflight: the client origin and another site"
  for origin in http://localhost:5173 http://localhost:8082; do
    curl -s -o runs/preflight-body.txt -w "$origin -> %{http_code} allow-origin=%header{access-control-allow-origin}\n" \
      -X OPTIONS "$WEB/v1/bookings" -H "Origin: $origin" -H "Access-Control-Request-Method: POST" \
      -H "Access-Control-Request-Headers: authorization,content-type" || echo "$origin -> no answer (curl $?)"
  done
  echo "in the browser: python -m http.server 8082 --directory tools/evil-origin (figure docs/img/web-lr3-cors.png)"
}

web_lr4() { workload web/lr4_entry.py web-lr4 --scenario-timeout 90; effects_total; }
effects_total() { say "simulator: effects of all keys"; curl -s $SIM/effects | $PY python -c "import json,sys;d=json.load(sys.stdin);print('keys',len(d['effects']),'effects',d['total_effects'],'keys_with_duplicates',d['keys_with_duplicates'])"; }

lr4_fault() {  # <service> <fault>: armed before the request, the process dies at that place once
  say "arm $2 in $1"; docker compose exec -T "$1" touch "/faults/$2"
  workload web/lr4_entry.py "web-lr4-$1" --scenario-timeout 120
  say "log of $1"; docker compose logs "$1" --since 3m --no-log-prefix | grep -E '"fault.hit"' | tail -1
  docker compose logs "$1" --since 3m --no-log-prefix | grep -E '"worker.done"|"outbox.published"' | tail -2
  effects_total
}
web_lr4_publisher() { lr4_fault publisher publisher_before_send; }
web_lr4_worker() { lr4_fault worker after_external_before_commit; }

web_lr4_rejected() {
  say "the simulator refuses every opening (SIM_REJECT_SHARE=1)"; SIM_REJECT_SHARE=1 recreate external-sim; ready $SIM/health
  workload web/lr4_entry.py web-lr4-rejected --set expect=failed --scenario-timeout 60
  recreate external-sim; ready $SIM/health
}

web_lr4_simdown() {
  say "the simulator answers 503 for 20 s"; curl -s -X POST "$SIM/admin/unavailable?seconds=20"; echo
  workload web/lr4_entry.py web-lr4-simdown --scenario-timeout 120
  docker compose logs worker --since 3m --no-log-prefix | grep -c '"worker.external_retry"' | sed 's/^/worker retries: /'
}

web_lr4_dpcdown() {
  say "DPC api stopped for 20 s while the barrier opens"; docker compose stop api >/dev/null
  (sleep 20; docker compose start api >/dev/null) &
  workload web/lr4_entry.py web-lr4-dpcdown --scenario-timeout 120
  wait; docker compose logs relay --since 3m --no-log-prefix | grep -cE '"relay.retry"|"relay.failed"' | sed 's/^/relay retries: /'
}

fleet_tokens() {  # tokens of the three demo users, one per line (tools/ws-fleet.mjs --tokens)
  local tokens=runs/tokens-$STAMP.txt; mkdir -p runs
  for u in user1 user2 staff1; do user_token $u; done > "$tokens"; echo "$tokens"
}

web_lr5_fleet() {
  local tokens; tokens=$(fleet_tokens)
  say "20 connections through nginx, kept 40 s; gateway-b restarted at 10 s (tools/ws-fleet.mjs, every 2 s)"
  (sleep 10; docker compose restart gateway-b >/dev/null 2>&1; echo "-- gateway-b restarted") &
  ORIGIN=http://localhost:5173 node tools/ws-fleet.mjs --tokens "$tokens" --connections 20 --watch 40 2>/dev/null
  wait
  say "another Origin: every handshake is refused (403 before accept)"
  ORIGIN=http://localhost:8082 node tools/ws-fleet.mjs --tokens "$tokens" --connections 4 2>/dev/null | tail -1 || true
}

web_lr5_idle() {
  say "4 connections without notifications kept 80 s through nginx (proxy_read_timeout 60 s): none is closed"
  local tokens; tokens=$(fleet_tokens)
  ORIGIN=http://localhost:5173 node tools/ws-fleet.mjs --tokens "$tokens" --connections 4 --watch 80 2>/dev/null | tail -2
}

web_lr5_feed() {
  say "two clients of user1 listen; 50 bookings at once; gateway-a stopped for 10 s meanwhile"
  (cd experiments/web && uv run --no-project --python 3.14 --with httpx --with websockets python lr5_feed.py --seconds 45) &
  local feed=$!; sleep 5
  (sleep 8; docker compose stop gateway-a >/dev/null; sleep 10; docker compose start gateway-a >/dev/null) &
  workload web/lr5_notify.py web-lr5-notify --runs 50 --concurrency 50 --set day="$(day)" --set auth="$(user_token user1)" | grep -E '^(scenarios|by label) '
  wait $feed; wait
}

web_lr5_ending() {
  local plate="END$RANDOM"
  workload web/lr5_notify.py web-lr5-ending-book --set phase=book --set plate=$plate | grep '^scenarios {'
  say "two rounds of the check of the worker (window 60 min)"
  for _ in 1 2; do docker compose exec -T worker python -m parking_web.messaging.worker --ending-once 60 | tail -1; done
  workload web/lr5_notify.py web-lr5-ending-check --set phase=check --set plate=$plate | grep '^scenarios {'
}

user_token() {  # a session token of a demo user; retried while nginx re-resolves recreated instances
  for _ in $(seq 20); do
    curl -sf -X POST $WEB/v1/auth/login -H 'content-type: application/json' -d "{\"login\":\"$1\",\"password\":\"$1-pass\"}"       | $PY python -c "import json,sys;print(json.load(sys.stdin)['access_token'])" 2>/dev/null && return
    sleep 1
  done
}
technical() { $PY python -c "import csv,sys;r=list(csv.DictReader(open(sys.argv[1])));t=[x for x in r if x['status'] in ('0','500','502','503','504')];print(f'attempts {len(r)}, technical errors {len(t)} = {100*len(t)/max(len(r),1):.2f} %', sorted({(x['label'],x['status']) for x in t}))" "$1/requests.csv"; }

web_lr6_rolling() {  # N+1 -> N -> N+1 for all 7 services (image lr5 = tag web-lr5, its commands: compose.rollback.yaml)
  local token d out files; token=$(user_token user1); d=$(day)
  for tag in lr5 dev; do
    files=compose.yaml; [ $tag = lr5 ] && files=compose.yaml:compose.rollback.yaml
    say "rolling update of 7 services to project-web:$tag ($files) under load: 70 s, 8 users/s"
    out="runs/web-lr6-rolling-$tag-$STAMP"
    $PY python tools/workload/run.py experiments/web/lr6_load.py --out "$out" --duration 70 --rate 8       --concurrency 40 --base web=$WEB --set phase=load --set auth="$token" --set day="$d" >/dev/null 2>&1 &
    sleep 5
    COMPOSE_FILE=$files COMPOSE_PATH_SEPARATOR=: APP_TAG=$tag BUILD=0 sh tools/rolling-update.sh | grep -E "done" | tail -1
    wait; technical "$out"
    docker compose ps --format '{{.Service}} {{.Image}}' | grep -E '^(app-a|app-b|gateway-a|gateway-b|worker|publisher|relay) ' | tr '
' ' '; echo
  done
}

STEPS="docker compose -f experiments/web/steps.compose.yaml"
steps_migrate() {  # copy the files of a step into the migrations of the project parking-steps and apply them
  for f in "$@"; do cp db/migrations/$f runs/steps/migrations/; done
  $STEPS run --rm migrate | grep -E "applied" || true
}
steps_book() {  # <phase> <runs>: bookings through the API of the project (:8011)
  $PY python tools/workload/run.py experiments/web/lr6_steps.py --out "runs/web-lr6-steps-$1-$STAMP-$RANDOM" --rate 200 \
    --runs "$2" --concurrency 5 --base web=http://localhost:8011 --set phase="$1" --set day="$STEPS_DAY" 2>/dev/null | head -1
}
steps_sql() { $STEPS exec -T postgres psql -U app -d app -X -q -A -t -c "$1"; }
steps_app() { APP_TAG=$1 $STEPS up -d --force-recreate app >/dev/null 2>&1; ready http://localhost:8011/ready; }

web_lr6_steps() {  # O6.1: expand -> code N+1 -> backfill -> constraint -> data and flag, on a clean database
  STEPS_DAY=$(day)
  $STEPS down -v >/dev/null 2>&1; rm -rf runs/steps; mkdir -p runs/steps/migrations runs/steps/flags
  sed '0,/"defaultVariant"/s/"defaultVariant": "[a-z]*"/"defaultVariant": "off"/' infra/flags/flags.json > runs/steps/flags/flags.json
  say "0. the schema and the demo data before lab 6 (migrations 001-011, 900-904), version N (project-web:lr5)"
  $STEPS up -d postgres flags >/dev/null 2>&1
  steps_migrate 001_c09_catalog.sql 002_c09_booking.sql 003_c09_booking_list_index.notx.sql 004_c09_idempotency.sql \
    005_dpc_entries.sql 006_web_auth.sql 007_web_operations.sql 008_dpc_effects.sql 009_web_ws_tickets.sql \
    010_dpc_panel.sql 011_dpc_tariff_fencing.sql 900_c09_seed.sql 901_c09_seed_en.sql 902_c09_seed_race.sql \
    903_dpc_seed.sql 904_web_seed_passwords.sql | tail -2
  steps_app lr5; steps_book n 10
  say "1. expand (012): new columns and table, nothing required yet; version N keeps working"
  steps_migrate 012_web_ev_expand.sql; steps_book n 20
  echo "bookings with spot_type NULL: $(steps_sql "SELECT count(*) FROM booking WHERE spot_type IS NULL")"
  say "2. code N+1 (project-web:dev): writes spot_type; EV only behind the flag (off)"
  steps_app dev; steps_book regular 5; steps_book ev-off 1
  say "3. backfill NULL -> regular in portions (tools/backfill_spot_type.py, every writer is N+1 now)"
  $STEPS exec -T app python /tools/backfill_spot_type.py --batch 10 --pause 0.2
  say "4. the constraint: 013 DEFAULT + CHECK NOT VALID, 014 VALIDATE, 015 the values"
  steps_migrate 013_web_ev_spot_type_not_null.sql 014_web_ev_spot_type_validate.sql 015_web_ev_spot_type_values.sql
  echo "NULL left: $(steps_sql "SELECT count(*) FROM booking WHERE spot_type IS NULL"); constraints: $(steps_sql "SELECT string_agg(conname || CASE WHEN convalidated THEN ' (valid)' ELSE ' (not valid)' END, ', ') FROM pg_constraint WHERE conrelid = 'booking'::regclass AND conname LIKE '%spot_type%'")"
  steps_book regular 3
  say "5. data (905: mall-1 has 6 EV spots), then the flag ev-booking on"
  steps_migrate 905_web_seed_ev.sql
  sed -i '0,/"defaultVariant"/s/"defaultVariant": "[a-z]*"/"defaultVariant": "on"/' runs/steps/flags/flags.json; sleep 8
  steps_book ev-on 2
  echo "bookings by spot_type: $(steps_sql "SELECT string_agg(spot_type || ' ' || n, ', ') FROM (SELECT spot_type, count(*) n FROM booking GROUP BY 1 ORDER BY 1) t")"
  $STEPS down -v >/dev/null 2>&1
}

web_lr6_drain() {
  say "6 requests of 6 s on app-a (?debug_delay_ms, FAULTS=on); docker compose stop app-a (SIGTERM) in their middle"
  local start=$(( $(date +%s) + 5 ))
  (sleep $(( start + 2 - $(date +%s) )); docker compose stop app-a >/dev/null) &
  workload web/lr6_load.py web-lr6-drain --runs 6 --concurrency 6 --set phase=long --set auth=x --set start=$start --timeout 30
  wait; docker compose logs app-a --since 1m --no-log-prefix | grep -E '"shutdown\.' | tail -4
  docker compose start app-a >/dev/null; ready $APP_A/ready
}

web_lr6_flag() {
  local token d; token=$(user_token user1); d=$(day)
  for ev in off on; do
    say "ev-booking $ev (infra/flags/flags.json, flagd rereads it; cache 5 s)"
    sed -i "0,/\"defaultVariant\"/s/\"defaultVariant\": \"[a-z]*\"/\"defaultVariant\": \"$ev\"/" infra/flags/flags.json; sleep 8
    workload web/lr6_load.py "web-lr6-flag-$ev" --set phase=flag --set ev=$ev --set auth="$token" --set day="$d" | grep '^scenarios {'
  done
  git diff --quiet infra/flags/flags.json || echo "flags.json differs from git"
}

web_lr6_compat() {  # client N against the server N+1, events of schema 1 for the worker of schema 2
  uv run --only-group test pytest -q -p no:cacheprovider     "services/web/tests/test_lr6.py::test_1_client_v1_requests_work_on_the_new_server"     "services/web/tests/test_lr6.py::test_7_worker_handles_entry_requested_of_both_schemas" 2>&1 | tail -1
}

# ------------------------------------------------------------------ DPC
# tools/load.py runs inside the Compose network (image of the service generator, which mounts tools/): from the
# Windows host every new connection goes through the port proxy of Docker Desktop, which then limits the client
LOAD="docker compose run --rm --no-deps -T -v ./experiments:/experiments:ro --entrypoint python generator /tools/load.py"
API=http://api:8000
AUTH="Authorization: Bearer $TOKEN"
py() { $PY python experiments/report.py "$@"; }  # the small formatters of the outputs below
metrics() { curl -s $DPC/metrics | py metrics "$@"; }
garage() { curl -s -H "$AUTH" $DPC/v1/garage/$1 | py garage; }
owner() { curl -s -H "$AUTH" $DPC/v1/coordinator | py owner; }
reset_race() { psql_app < experiments/sql/dpc_race.sql >/dev/null; }
api_with() { env "$@" docker compose up -d --no-deps --force-recreate api >/dev/null 2>&1; ready $DPC/health; sleep 3; }
api_default() { api_with; }
marks() { curl -s -H "$AUTH" "$DPC/v1/entries?garage_id=$1&limit=100" | py marks; }

dpc_lr1_overload() {
  say "O1.2: 6000 entries from 60 senders (tools/load.py) and /health from one sender at the same time"
  echo "-- the stream of lab 5: $(docker compose ps --status running --services | grep -cx stream) running"
  $LOAD $API/health --method GET --requests 1500 --concurrency 1 > runs/health-$STAMP.txt 2>&1 &
  sleep 2
  $LOAD $API/v1/entries /experiments/dpc/load_entry.json --requests 6000 --concurrency 60 --token "$TOKEN"
  wait; echo "-- /health meanwhile:"; cat runs/health-$STAMP.txt
  metrics queue_length queue_capacity rejected responses latency_ms
}

dpc_lr1_race() {
  for mode in unsafe locked; do
    say "O1.4: RESOURCE_MODE=$mode WORKERS=8 EXECUTION=local, 200 entries/exits of 40 cars on dpc-race (5 spots)"
    reset_race; api_with RESOURCE_MODE=$mode WORKERS=8 EXECUTION=local
    $LOAD $API/v1/entries /experiments/dpc/load_race.json --requests 200 --concurrency 40 --token "$TOKEN" | tail -4
    sleep 8; garage dpc-race
  done
  reset_race; api_default
}

dpc_lr1_timing() {
  say "O1.5: EXECUTION=local, WORKERS=4: 300 cars enter and leave center, 20 at once; GET of the state every 50 ms"
  api_with EXECUTION=local
  workload dpc/lr1_entry.py dpc-lr1-timing --runs 300 --concurrency 20 --set garage=center --scenario-timeout 120
  marks center; metrics latency_ms queue_length in_flight finished_done finished_rejected
  api_default
}

dpc_lr1_drain() {
  say "D1.4: 300 entries from 80 senders; when the queue is not empty, docker compose stop api (SIGTERM)"
  $LOAD $API/v1/entries /experiments/dpc/load_entry.json --requests 300 --concurrency 80 --token "$TOKEN" > runs/drain-$STAMP.txt 2>&1 &
  for _ in $(seq 100); do curl -s $DPC/metrics | grep -q '"queue_length": *[1-9]' && break; sleep 0.1; done
  docker compose stop api >/dev/null; wait; tail -3 runs/drain-$STAMP.txt
  docker compose logs api --since 1m --no-log-prefix | grep -E '"api.draining"|"api.drained"' | tail -2
  docker compose start api >/dev/null; ready $DPC/health; sleep 3
  curl -s -H "$AUTH" "$DPC/v1/entries?garage_id=dpc-race&limit=100" | py states
}

dpc_lr2_bench() {
  local n=${N:-600000000} block=${BLOCK:-}
  say "O2.3: n=$n, p = 1, 2, 4 in turn, 5 rounds after 1 warm-up${block:+, block $block}"
  workload dpc/lr2_compute.py "dpc-lr2-warmup${block:+-b$block}" --set workers=4 --set n=$n ${block:+--set block=$block} --scenario-timeout 300 | grep '^scenarios {'
  for round in 1 2 3 4 5; do for p in 1 2 4; do
    workload dpc/lr2_compute.py "dpc-lr2-bench${block:+-b$block}-$round-$p" --set workers=$p --set n=$n ${block:+--set block=$block} --scenario-timeout 300 | grep '^scenarios {'
  done; done
  curl -s -H "$AUTH" "$DPC/v1/compute?limit=15" | py compute runs/bench-$STAMP.csv | tail -3
  curl -s -H "$AUTH" "$DPC/v1/compute?limit=15" | py jobs "results/dpc-lr2/bench${block:+-block}.json"
  $PY python tools/bench_table.py runs/bench-$STAMP.csv
}
dpc_lr2_bench_block() { BLOCK=10000 dpc_lr2_bench; dpc_lr2_plots; }

dpc_lr2_modes() {
  say "O2.4: the shared sum: none / lock / local, p = 4, n = 2e7, block 1000 (20000 shared updates)"
  for mode in none lock local; do for i in 1 2 3 4 5; do
    workload dpc/lr2_compute.py "dpc-lr2-modes-$mode-$i" --set workers=4 --set n=20000000 --set mode=$mode --set block=1000 | grep '^scenarios {'
  done; done
  curl -s -H "$AUTH" "$DPC/v1/compute?limit=15" | py compute runs/modes-$STAMP.csv
}

dpc_lr2_accuracy() {
  say "O2.2: n = 100*2^k, k = 0..7, p = 1, three methods, [0;14] and [0;10]: E(n)/E(2n)"
  for b in 14 10; do for m in midpoint trapezoid simpson; do for k in 0 1 2 3 4 5 6 7; do
    workload dpc/lr2_compute.py "dpc-lr2-accuracy-$b-$m-$k" --set workers=1 --set n=$((100 << k)) --set method=$m --set b=$b --set tolerance=no >/dev/null
  done; done; done
  curl -s -H "$AUTH" "$DPC/v1/compute?limit=48" | py accuracy
  curl -s -H "$AUTH" "$DPC/v1/compute?limit=48" | py jobs results/dpc-lr2/accuracy.json
}

dpc_lr2_plots() {  # the figures of the report from results/dpc-lr2/*.json
  uv run --no-project --python 3.14 --with matplotlib python experiments/dpc/lr2_plots.py
}

dpc_lr2_profile() {  # O2.3: where the time of p = 4 goes (py-spy is in the image, api has SYS_PTRACE)
  # The parts run in the pool processes, children of the forkserver. One py-spy per part process, from the start of
  # a computation to its end (py-spy record --subprocesses stalls on these short-lived pools); 6 computations,
  # the collapsed stacks summed, the flame graph of one part process.
  say "py-spy record of the 4 part processes of 6 computations p = 4, n = 6e8"
  local fs; fs=$(docker compose exec -T api python -c "import os;print(next(p for p in os.listdir('/proc') if p.isdigit() and b'multiprocessing.forkserver' in open(f'/proc/{p}/cmdline','rb').read() and int(p) != os.getpid()))" | tr -d '')
  docker compose exec -T api sh -c 'rm -rf /tmp/prof; mkdir -p /tmp/prof'
  for i in $(seq 6); do
    curl -s -X POST -H "$AUTH" -H 'content-type: application/json' -d '{"a":0,"b":14,"n":600000000,"workers":4}' $DPC/v1/compute >/dev/null
    sleep 0.3
    docker compose exec -T api sh -c "for k in \$(grep -l '^PPid:[[:space:]]*$fs\$' /proc/[0-9]*/status | cut -d/ -f3); do
      timeout 60 py-spy record --nonblocking --pid \$k --rate 200 --duration 30 --format raw -o /tmp/prof/p-$i-\$k.txt >/dev/null 2>&1 &
      [ $i = 1 ] && [ ! -e /tmp/prof/one.svg ] && timeout 60 py-spy record --nonblocking --pid \$k --rate 200 --duration 30 -o /tmp/prof/one.svg >/dev/null 2>&1 &
    done; wait"
    until curl -s -H "$AUTH" "$DPC/v1/compute?limit=1" | grep -q '"running":null'; do sleep 0.5; done
  done
  docker compose exec -T api sh -c 'cat /tmp/prof/p-*.txt' > runs/profile-p4-$STAMP.txt
  docker compose cp api:/tmp/prof/one.svg results/dpc-lr2/profile-p4.svg >/dev/null 2>&1
  py profile < runs/profile-p4-$STAMP.txt
  echo "flame graph of one part process: results/dpc-lr2/profile-p4.svg"
}

dpc_lr2_health() {
  say "/health from one sender while 10 computations p = 4, n = 6e8 run"
  $LOAD $API/health --method GET --requests 6000 --concurrency 1 > runs/health2-$STAMP.txt 2>&1 &
  for i in $(seq 10); do workload dpc/lr2_compute.py "dpc-lr2-health-$i" --set workers=4 --set n=600000000 --scenario-timeout 300 | grep '^scenarios {'; done
  wait; cat runs/health2-$STAMP.txt
}

dpc_lr3_fault() {
  say "O3.4: after_effect_before_ack armed; one entry on dpc-race (empty), then one on the full garage"
  reset_race
  for case in accepted rejected; do
    if [ $case = rejected ]; then workload dpc/lr1_entry.py dpc-lr3-fill --runs 5 --set garage=dpc-race --set out=no | grep '^scenarios {'; fi
    docker compose exec -T api touch /faults/after_effect_before_ack
    workload dpc/lr1_entry.py "dpc-lr3-fault-$case" --set garage=dpc-race --set out=no --scenario-timeout 60 | grep '^scenarios {'
    sleep 2; garage dpc-race
  done
  docker compose logs ray-head ray-worker api --since 2m --no-log-prefix | grep -E '"fault.hit"|"effect.repeated"|"task.done".*"repeated": true' | tail -6
  say "Ray State API: attempts of the retried tasks"
  curl -s "http://localhost:8265/api/v0/tasks?filter_keys=name&filter_predicates=%3D&filter_values=process_entry&filter_keys=state&filter_predicates=%3D&filter_values=FAILED&detail=true&limit=1000" | py ray_attempts
  reset_race
}

dpc_lr3_compare() {
  for ex in local ray; do
    say "EXECUTION=$ex: 200 entries/exits of 40 cars on dpc-race, 20 senders"
    reset_race; api_with EXECUTION=$ex; [ $ex = ray ] && sleep 10
    local t0=$SECONDS
    $LOAD $API/v1/entries /experiments/dpc/load_race.json --requests 200 --concurrency 20 --token "$TOKEN" | tail -3
    sleep 10; echo "seconds: $((SECONDS - t0))"; garage dpc-race; marks dpc-race
  done
  reset_race; api_default
}

dpc_lr3_inflight() {
  for delay in 0 500; do
    say "O3.2: IN_FLIGHT_LIMIT=8, RECEIVER_DELAY_MS=$delay, 20000 entries from 60 senders"
    api_with RECEIVER_DELAY_MS=$delay; sleep 10
    $LOAD $API/v1/entries /experiments/dpc/load_entry.json --requests 20000 --concurrency 60 --token "$TOKEN" | tail -3
    sleep 15; metrics in_flight_max in_flight_limit queue_length rejected execution
  done
  reset_race; api_default
}

runner() {  # the HTTP API of the kit's spark-runner, inside the Compose network: runner <path> [json body]
  docker compose exec -T spark-runner python -c 'import sys,urllib.request as u;d=sys.argv[2].encode() if len(sys.argv)>2 else None;print(u.urlopen(u.Request("http://localhost:8000"+sys.argv[1],data=d,headers={"Content-Type":"application/json"})).read().decode())' "$@"
}

dpc_lr4_report() {
  for set in small big; do
    say "O4.2/O4.3: refresh of the $set set through the API = the reference without Spark"
    workload dpc/lr4_report.py "dpc-lr4-report-$set" --set dataset=$set --scenario-timeout 600 --timeout 120
  done
}

dpc_lr4_skew() {  # O4.4: the join by shuffle on the big set without AQE and with the AQE skew join
  local big=/data/c09/big skew='"--aqe","on","--skew-threshold","8m","--skew-factor","3","--advisory","4m","--force-skew"'
  for variant in '"--aqe","off"' "$skew"; do
    say "report.py --join shuffle ${variant:0:16}... (the API of spark-runner; stages by tools/spark_stages.py)"
    local run; run=$(runner /jobs "{\"script\":\"report.py\",\"args\":[\"--facts\",\"$big/history\",\"--dim\",\"$big/garages\",\"--out\",\"/data/reports/skew/{run}\",\"--pointer\",\"\",\"--join\",\"shuffle\",$variant]}" | py run)
    for _ in $(seq 300); do runner /jobs/$run | grep -q '"running"' || break; sleep 2; done
    runner /jobs/$run | py job
    $PY python tools/spark_stages.py http://localhost:18080 | tail -8
  done
}

dpc_lr4_executor() {
  say "O4.5: spark-worker-1 killed 15 s after the refresh of the big set; the job still ends and = reference"
  (sleep 15; docker compose kill spark-worker-1 >/dev/null; echo "-- spark-worker-1 killed"; sleep 30; docker compose up -d spark-worker-1 >/dev/null) &
  workload dpc/lr4_report.py dpc-lr4-executor --set dataset=big --scenario-timeout 900 --timeout 120
  wait; $PY python tools/spark_stages.py http://localhost:18080 | tail -6
}

stream_run() {  # <run> <file> [ENV=...]: an independent run of the service stream on its own topic and checkpoint
  local run=$1 file=$2; shift 2
  docker compose run --rm -e TOPICS="barrier-events-$run:1" broker-init >/dev/null 2>&1
  env STREAM_TOPIC="barrier-events-$run" STREAM_RUN_ID="$run" STREAM_EVENTS_FILE="/data/events/$file" "$@" \
    docker compose up -d --no-deps --force-recreate stream >/dev/null 2>&1
  sleep 40  # the driver starts and subscribes (Spark), the panel_run row is written at its start
  docker compose cp "stream:/data/events/$file" "runs/$file" >/dev/null 2>&1 ||
    { echo "no /data/events/$file: docker compose run --rm --entrypoint sh generator /tools/generator/events_c09.sh"; return 1; }
}
send() { uv run tools/jsonl_to_kafka.py "runs/$1" "barrier-events-$2" --key garage_id --bootstrap localhost:9094 --pace-ms ${3:-2} | tail -1; }
stream_default() { docker compose up -d --no-deps --force-recreate stream >/dev/null 2>&1; }

dpc_lr5_main() {
  local run="main-$STAMP"
  say "O5.2/O5.5: normal.jsonl -> its own topic, run $run; /v1/panel = /v1/panel/batch"
  stream_run "$run" normal.jsonl; send normal.jsonl "$run"
  workload dpc/lr5_panel.py dpc-lr5-main --set run="$run" --scenario-timeout 600
  stream_default
}

dpc_lr5_control() {
  local run="control-$STAMP"
  say "the control example of the kit (15-minute windows) through the stream = expected.json and = batch"
  stream_run "$run" control.jsonl WINDOW_MINUTES=15; send control.jsonl "$run" 50
  workload dpc/lr5_panel.py dpc-lr5-control --set run="$run" --scenario-timeout 300
  curl -s -H "$AUTH" "$DPC/v1/panel?run=$run" | py control tools/generator/control/expected.json
  stream_default
}

dpc_lr5_dedup() {
  say "O5.1: normal.jsonl and duplicates.jsonl on separate runs: the same windows"
  stream_run "dedup-normal-$STAMP" normal.jsonl; send normal.jsonl "dedup-normal-$STAMP"
  workload dpc/lr5_panel.py dpc-lr5-dedup-normal --set run="dedup-normal-$STAMP" --scenario-timeout 600 | grep '^scenarios {'
  stream_run "dedup-dups-$STAMP" duplicates.jsonl; send duplicates.jsonl "dedup-dups-$STAMP"
  workload dpc/lr5_panel.py dpc-lr5-dedup-dups --set run="dedup-dups-$STAMP" --set same_as="dedup-normal-$STAMP" --scenario-timeout 600
  stream_default
}

dpc_lr5_restart() {
  local run="restart-$STAMP" half
  say "O5.4: half of normal.jsonl, docker compose kill stream, start again (same checkpoint), the rest"
  stream_run "$run" normal.jsonl
  half=$(( $(wc -l < runs/normal.jsonl) / 2 ))
  head -n $half runs/normal.jsonl > runs/normal-a.jsonl; tail -n +$((half + 1)) runs/normal.jsonl > runs/normal-b.jsonl
  send normal-a.jsonl "$run"; sleep 20
  docker compose kill stream >/dev/null; echo "-- stream killed"
  STREAM_TOPIC="barrier-events-$run" STREAM_RUN_ID="$run" STREAM_EVENTS_FILE=/data/events/normal.jsonl docker compose up -d --no-deps stream >/dev/null 2>&1
  sleep 40; send normal-b.jsonl "$run"
  workload dpc/lr5_panel.py dpc-lr5-restart --set run="$run" --scenario-timeout 600
  stream_default
}

dpc_lr5_lateness() {
  say "O5.3: late.jsonl with the watermark of 2 and 5 minutes: events counted by the stream and by the batch"
  for wm in 2 5; do
    local run="late$wm-$STAMP"
    # an hour of event time is replayed in a minute, so one micro-batch holds minutes of event time: a late event that
    # comes in the same micro-batch as newer ones is not dropped yet (the watermark moves between micro-batches).
    # How many are dropped depends on the length of a micro-batch, that is on the load of the stand
    stream_run "$run" late.jsonl STREAM_WATERMARK_MINUTES=$wm
    # the send moments: the start and the end of tools/jsonl_to_kafka.py (paced, file order); the clock of
    # PostgreSQL, which writes panel_window.written_at, against the clock of this host
    local t0 t1 offset; t0=$(date +%s%3N); send late.jsonl "$run" 5; t1=$(date +%s%3N)
    offset=$(( $(docker compose exec -T postgres date +%s%3N | tr -d '
') - $(date +%s%3N) ))
    workload dpc/lr5_panel.py "dpc-lr5-late-$wm" --set run="$run" --set late=yes --scenario-timeout 600 | grep '^scenarios {'
    curl -s -H "$AUTH" "$DPC/v1/panel?run=$run" | py events "stream, watermark $wm"
    curl -s -H "$AUTH" "$DPC/v1/panel?run=$run" | py delay runs/late.jsonl "$t0" "$t1" "$wm" "$offset"
    curl -s -H "$AUTH" "$DPC/v1/panel/batch?run=$run" | py events "batch, watermark $wm"
  done
  stream_default
}

dpc_lr6_transition() {
  for how in stop kill; do
    say "O6.1: docker compose $how of the owner; tools/etcd_watch.py shows the gap without an owner"
    $PY python -u tools/etcd_watch.py /roles/tariff-manager --every 0.1 > runs/watch-$how-$STAMP.txt 2>&1 &
    local watch=$! who; sleep 2; who=$(owner)
    echo "$(date +%T.%3N)  -- docker compose $how $who"; docker compose $how "$who" >/dev/null
    sleep 9; docker compose up -d "$who" >/dev/null; sleep 2
    kill $watch 2>/dev/null || true; tail -3 runs/watch-$how-$STAMP.txt
  done
  workload dpc/lr6_check.py dpc-lr6-transition
}

dpc_lr6_pause() {
  say "O6.3: docker compose pause of the owner for 9 s (lease 5 s): its late write is refused"
  local who; who=$(owner)
  $PY python -u tools/etcd_watch.py /roles/tariff-manager --every 0.2 > runs/watch-pause-$STAMP.txt 2>&1 &
  local watch=$!; sleep 2
  docker compose pause "$who" >/dev/null; sleep 9; docker compose unpause "$who" >/dev/null; sleep 8
  kill $watch 2>/dev/null || true; tail -3 runs/watch-pause-$STAMP.txt
  docker compose logs "$who" --since 1m --no-log-prefix | grep -E '"role\.|"tariff\.' | tail -3
  workload dpc/lr6_check.py dpc-lr6-pause
}

dpc_lr6_unfenced() {
  say "the same pause on dpc-race with FENCING=off: the stale write is accepted and the check finds it"
  reset_race; psql_app < experiments/sql/dpc_race_tariff.sql >/dev/null; api_with FENCING=off
  workload dpc/lr1_entry.py dpc-lr6-occupy --runs 2 --set garage=dpc-race --set out=no | grep '^scenarios {'
  TARIFF_GARAGES=dpc-race docker compose up -d --no-deps --force-recreate coordinator-a coordinator-b >/dev/null 2>&1; sleep 15
  local who; who=$(owner)
  docker compose pause "$who" >/dev/null; sleep 9; docker compose unpause "$who" >/dev/null; sleep 8
  workload dpc/lr6_check.py dpc-lr6-unfenced --set garage=dpc-race --set expect_ok=no
  [ -n "${KEEP:-}" ] && { echo "KEEP=1: dpc-race and FENCING=off are left for the figure"; return; }
  reset_race; api_default; docker compose up -d --no-deps --force-recreate coordinator-a coordinator-b >/dev/null 2>&1
  sleep 10; workload dpc/lr6_check.py dpc-lr6-restored | grep '^scenarios {'
}

joint_e2e() { workload joint.py joint-e2e --scenario-timeout 120; }

# ------------------------------------------------------------------ dispatch (one block: bash reads it whole)
main() {
EXPERIMENTS=$(declare -F | awk '{print $3}' | grep -E '^(web|dpc|joint)_' | tr '_' '-')
case "${1:-list}" in
  list) echo "$EXPERIMENTS" ;;
  *) name=${1//-/_}; declare -F "$name" >/dev/null || { echo "unknown experiment: $1"; echo "$EXPERIMENTS"; exit 2; }
     lab=$(echo "$1" | cut -d- -f1-2); [[ $1 == joint-* ]] && lab=joint
     rest=${1#"$lab"}; rest=${rest#-}; mkdir -p "results/$lab"
     mkdir -p runs; rm -f "runs/.failed-$STAMP"
     "$name" "${@:2}" 2>&1 | tee "results/$lab/${rest:-main}.txt"
     if [ -e "runs/.failed-$STAMP" ]; then echo "SOME SCENARIOS FAILED"; exit 1; fi ;;
esac
}
main "$@"; exit $?
