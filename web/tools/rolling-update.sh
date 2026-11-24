#!/bin/sh
# Rolling update of the Web part (lab 6, O6.4): build the image once, then replace the instances ONE BY
# ONE; the next one is replaced only when the new one answers GET /ready. Run from the project root:
#
#   web/tools/rolling-update.sh                      # app-a, app-b, gateway-a, gateway-b, worker, publisher, relay
#   web/tools/rolling-update.sh app-a app-b          # only these
#   APP_TAG=lr5 BUILD=0 web/tools/rolling-update.sh  # roll out (back) the image project-web:lr5, no build
#
# One image serves every Web service (project-web:${APP_TAG:-dev}), so it is built once (`build app-a`;
# building several services in parallel fails with "image ... already exists"). Stopping an instance is
# `up --force-recreate`: the old container gets SIGTERM and drains (O6.3, app/shutdown.py), the new one starts.
# nginx re-resolves the upstream names every 2 s (resolve in nginx.conf, PC-31), so it is NOT reloaded: a
# reload closes the idle keep-alive connections of the clients, and a request sent on one of them fails.
#
# Meanwhile run the load in another terminal and count failed requests (the guide: <= 0.5 %).
# Readiness is asked from inside the Compose network by a throw-away curl container, so the
# image of your server needs no tools and the instances need no published ports. Services
# without /ready (your publisher, worker) are replaced without waiting. What happens inside
# a process on SIGTERM (stop accepting, finish started requests) is item O6.3 of your code.
set -eu

COMPOSE="docker compose"
SERVICES="${*:-app-a app-b gateway-a gateway-b worker publisher relay}"
BUILD="${BUILD:-1}"
PORT="${READY_PORT:-8000}"
CURL_IMAGE="curlimages/curl:8.10.1"

network() {
  docker inspect -f '{{range $name, $v := .NetworkSettings.Networks}}{{$name}} {{end}}' \
    "$($COMPOSE ps -q "$1")" | cut -d' ' -f1
}

wait_ready() {
  svc="$1"
  net="$(network "$svc")"
  i=0
  while [ "$i" -lt 60 ]; do
    if docker run --rm --network "$net" "$CURL_IMAGE" -fsS -m 2 "http://$svc:$PORT/ready" >/dev/null 2>&1; then
      echo "  $(date +%T) $svc is ready"
      return 0
    fi
    i=$((i + 1))
    sleep 1
  done
  echo "  $svc is NOT ready after 60 s - stopping here; the other instances still serve" >&2
  exit 1
}

if [ "$BUILD" = 1 ]; then
  echo "$(date +%T) building project-web:${APP_TAG:-dev}"
  $COMPOSE build app-a
fi
for svc in $SERVICES; do
  echo "$(date +%T) replacing $svc with project-web:${APP_TAG:-dev}"
  $COMPOSE up -d --no-deps --force-recreate "$svc"
  case "$svc" in
    app-*|gateway-*)
      wait_ready "$svc"
      sleep 3  # nginx re-resolves the name (valid=2s); the failed mark of the old address expires (2s)
      ;;
    *)
      sleep 2  # publisher, worker, relay have no /ready; they start reading at once
      ;;
  esac
done
echo "$(date +%T) done: $SERVICES replaced"
