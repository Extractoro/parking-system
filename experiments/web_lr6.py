"""Web lab 6 experiments: the planned change "EV spots", compatibility, graceful shutdown, rolling update.
Run from the repository root against the stand, output to results/web-lr6/:

    uv run --no-project --python 3.13 --with httpx --with "psycopg[binary]" --with websockets \
        python experiments/web_lr6.py <what> [options] | tee results/web-lr6/<what>.txt

  replay [--base URL]   the saved requests of client N (docs/client-v1.json) as an ordinary user
  versions              which image every Web service runs (docker inspect) and GET /health of app-a, app-b
  nulls                 the SQL check of the data before the flag: bookings with spot_type IS NULL, by value
  flag                  the flag ev-booking as each instance sees it (catalog features), and an EV booking
                        of a test level -> 201 when on, 422 when off; the booking is cancelled at the end
  n-sees-ev             why the rollback boundary is step 5: an EV booking made by N+1 on a test level, then
                        read and cancelled through an instance of version N (straight to :8001): N shows it
                        without spot_type and returns its hour to the REGULAR pool (level_hour.free > spots)
  drain                 O6.3: 12 long requests (?debug_delay_ms=6000, FAULTS=on) through nginx, docker
                        compose stop app-a in the middle, new requests meanwhile; every answer and the log lines
  drain-bg              O6.3 of the gateway and the worker: 10 notification clients through nginx, docker compose
                        stop gateway-a while every user books 3 times (1012 in portions, each client reads all);
                        docker compose stop worker while it handles an entry (finished, committed, not read again)
  rolling [--minutes 3] O6.4: load (bookings with Idempotency-Key, list, catalog, cancel) + a connected
                        notification client while web/tools/rolling-update.sh replaces app-a, app-b, gateway-a,
                        gateway-b, worker, publisher, relay one by one; counts and the client's feed

Every run makes its own users (and its own garage t6-xxxx where it books), written straight into the database
like the fixtures of the tests; the tariff of a test garage is deleted at the end, so the catalog does not list it.
"""

import argparse
import asyncio
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta

import httpx
import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "server", "tests"))
import compat_replay  # noqa: E402

WEB = os.environ.get("WEB_BASE", "http://127.0.0.1:8080")
APP_A = os.environ.get("APP_A", "http://127.0.0.1:8001")
APP_B = os.environ.get("APP_B", "http://127.0.0.1:8002")
DB = os.environ.get("TEST_DATABASE_URL", "postgresql://app:app@127.0.0.1:5432/app")
ENV = {**os.environ, "MSYS_NO_PATHCONV": "1"}
PASSWORD = "test-pass"
PASSWORD_HASH = "$argon2id$v=19$m=65536,t=3,p=4$vkhUgKZZXM9rBCOVlAgdlw$ERIz1Kb2NiHHSPcjNM6xUMfUt5DOgsrB4XycURHXs74"
WEB_SERVICES = ["app-a", "app-b", "gateway-a", "gateway-b", "worker", "publisher", "relay"]
sys.stdout.reconfigure(encoding="utf-8")

db = psycopg.connect(DB, autocommit=True, row_factory=dict_row)
HTTP = httpx.Client(timeout=15)  # one client: a new one per call costs ~1.3 s on Windows (SSL context)
T0 = time.monotonic()


def say(*a) -> None:
    print(f"{time.monotonic() - T0:7.2f}s", *a, flush=True)


def sh(cmd: str, quiet: bool = False) -> str:
    if not quiet:
        say("$", cmd)
    out = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=ENV, encoding="utf-8")
    text = (out.stdout + out.stderr).strip()
    if text and not quiet:
        print(text, flush=True)
    return text


def run(args: list[str]) -> str:
    """A command without a shell (Windows: no cmd.exe quoting); stdout + stderr, stripped."""
    out = subprocess.run(args, capture_output=True, text=True, env=ENV, encoding="utf-8")
    return (out.stdout + out.stderr).strip()


def run_env(args: list[str], **env: str) -> str:
    out = subprocess.run(args, capture_output=True, text=True, env={**ENV, **env}, encoding="utf-8")
    return (out.stdout + out.stderr).strip()


def new_user(prefix: str = "t6") -> tuple[str, str]:
    user_id = f"{prefix}-{uuid.uuid4().hex[:10]}"
    db.execute("INSERT INTO app_user (id, login, role, password_hash) VALUES (%s, %s, 'user', %s)",
               (user_id, user_id, PASSWORD_HASH))
    r = HTTP.post(f"{WEB}/v1/auth/login", json={"login": user_id, "password": PASSWORD}, timeout=10)
    r.raise_for_status()
    return user_id, r.json()["access_token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class Garage:
    """A test garage t6-xxxx with one level: `spots` regular and `ev` EV spots, a random far future day."""

    def __init__(self, spots: int = 200, ev: int = 0) -> None:
        self.id = f"t6-{uuid.uuid4().hex[:8]}"
        self.level = self.id + "-1"
        db.execute("INSERT INTO garage (id, name, tz) VALUES (%s, %s, 'Europe/Kyiv')", (self.id, self.id))
        db.execute("INSERT INTO tariff (garage_id, minor_per_hour) VALUES (%s, 1000)", (self.id,))
        db.execute("INSERT INTO level (id, garage_id, name, spots, ev_spots) VALUES (%s, %s, 'L1', %s, %s)",
                   (self.level, self.id, spots, ev))
        self.day = date(2045, 1, 1) + timedelta(days=int(uuid.uuid4().int % (365 * 40)))
        self.n = 0

    def close(self) -> None:
        db.execute("DELETE FROM tariff WHERE garage_id = %s", (self.id,))

    def body(self, spot_type: str | None = None, hour: int | None = None) -> dict:
        self.n += 1
        h = self.n % 20 if hour is None else hour
        start = datetime(self.day.year, self.day.month, self.day.day, tzinfo=UTC) + timedelta(hours=h)
        body = {"level_id": self.level, "from_hour": start.isoformat(), "hours": 1, "plate": f"LR6{self.n:05d}"}
        if spot_type is not None:
            body["spot_type"] = spot_type
        return body

    def free(self, table: str, hour_of_day: int) -> int | None:
        start = datetime(self.day.year, self.day.month, self.day.day, tzinfo=UTC) + timedelta(hours=hour_of_day)
        row = db.execute(f"SELECT free FROM {table} WHERE level_id = %s AND hour = %s", (self.level, start)).fetchone()
        return None if row is None else row["free"]


# --- replay, versions, nulls --------------------------------------------------------------------------------
def exp_replay(base: str) -> None:
    user, token = new_user("t6r")
    say(f"client {compat_replay.load()['client_version']} -> {base}, user {user} (role user)")
    results = compat_replay.replay(base, token, log=lambda line: say(line))
    created = next(r for r in results if r["name"] == "create")["body"]
    say("answer to the old client's create: status", created.get("status"), "| spot_type",
        created.get("spot_type", "(no such field: version N)"), "(a new field, the old client skips it)")
    instances = Counter(r["headers"].get("x-instance") for r in results)
    say("answered by", dict(instances))
    failed = [r["name"] for r in results if not r["ok"]]
    say("RESULT:", "all steps ok" if not failed else f"FAILED steps {failed}")


def exp_versions() -> None:
    for svc in WEB_SERVICES:
        cid = run(["docker", "compose", "ps", "-q", svc])
        image = run(["docker", "inspect", "-f", "{{.Config.Image}}", cid]) if cid else "(not running)"
        cmd = run(["docker", "inspect", "-f", "{{json .Config.Cmd}}", cid]) if cid else ""
        say(f"{svc:<10} {image:<20} {cmd}")
    for name, url in (("app-a", APP_A), ("app-b", APP_B)):
        try:
            r = HTTP.get(f"{url}/v1/garages", timeout=5)
            body = r.json()
            say(f"{name}: GET /v1/garages -> {r.status_code}, features = {body.get('features', '(no field: version N)')}"
                f", level fields = {sorted(body['items'][0]['levels'][0])}")
        except httpx.HTTPError as exc:
            say(f"{name}: {type(exc).__name__}")


def exp_nulls() -> None:
    rows = db.execute("SELECT spot_type, count(*) AS n FROM booking GROUP BY spot_type ORDER BY spot_type").fetchall()
    say("SELECT spot_type, count(*) FROM booking GROUP BY spot_type:", [(r["spot_type"], r["n"]) for r in rows])
    n = db.execute("SELECT count(*) AS n FROM booking WHERE spot_type IS NULL").fetchone()["n"]
    cons = db.execute("""SELECT conname, convalidated, pg_get_constraintdef(oid) AS def FROM pg_constraint
                         WHERE conrelid = 'booking'::regclass AND conname LIKE 'booking_spot_type%%' ORDER BY conname""").fetchall()
    for c in cons:
        say(f"constraint {c['conname']}: {c['def']} validated={c['convalidated']}")
    default = db.execute("""SELECT column_default FROM information_schema.columns
                            WHERE table_name = 'booking' AND column_name = 'spot_type'""").fetchone()["column_default"]
    say("default of booking.spot_type:", default)
    ev = db.execute("SELECT id, spots, ev_spots FROM level WHERE ev_spots > 0 ORDER BY id").fetchall()
    say("levels with EV spots:", [(r["id"], r["spots"], r["ev_spots"]) for r in ev])
    say("RESULT:", "no NULL spot_type - the flag may be turned on" if n == 0 else f"{n} rows with NULL - NOT ready")


# --- the flag -------------------------------------------------------------------------------------------------
def _ready_instance(url: str, seconds: float = 40) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if HTTP.get(f"{url}/ready", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"{url} is not ready")


def exp_flag() -> None:
    raw = HTTP.post("http://127.0.0.1:8099/ofrep/v1/evaluate/flags/ev-booking", json={"context": {}}, timeout=5)
    say("flagd (OFREP) ev-booking ->", raw.status_code, raw.json())
    for name, url in (("app-a", APP_A), ("app-b", APP_B)):
        say(f"{name}: GET /v1/garages features =", HTTP.get(f"{url}/v1/garages", timeout=5).json().get("features"))
    garage = Garage(spots=2, ev=1)
    _, token = new_user("t6f")
    try:
        body = garage.body("ev", hour=10)
        r = HTTP.post(f"{WEB}/v1/bookings", json=body, timeout=10,
                       headers={**auth(token), "Idempotency-Key": f"lr6-{uuid.uuid4()}"})
        detail = r.json().get("spot_type") if r.status_code == 201 else r.json().get("errors")
        say(f"POST /v1/bookings spot_type=ev on {garage.level} (1 EV spot) -> {r.status_code} {detail}")
        say(f"  level_hour_ev free = {garage.free('level_hour_ev', 10)}, level_hour free = {garage.free('level_hour', 10)}")
        if r.status_code == 201:
            again = HTTP.post(f"{WEB}/v1/bookings", json=garage.body("ev", hour=10), timeout=10,
                               headers={**auth(token), "Idempotency-Key": f"lr6-{uuid.uuid4()}"})
            say(f"  a second EV booking of the same hour -> {again.status_code} {again.json().get('detail')}")
            regular = HTTP.post(f"{WEB}/v1/bookings", json=garage.body(None, hour=10), timeout=10,
                                 headers={**auth(token), "Idempotency-Key": f"lr6-{uuid.uuid4()}"})
            say(f"  a regular booking of the same hour (old client, no spot_type) -> {regular.status_code} "
                f"spot_type={regular.json().get('spot_type')}")
            hours = HTTP.get(f"{WEB}/v1/levels/{garage.level}/hours", params={"day": garage.day.isoformat()},
                              timeout=5).json()
            h = next(x for x in hours["hours"] if x["hour"].startswith(f"{garage.day.isoformat()}T12:00"))
            say(f"  GET hours?day=: 10:00 UTC (12:00 Kyiv) free={h['free']}/{h['spots']} ev_free={h['ev_free']}/{h['ev_spots']}")
            c = HTTP.post(f"{WEB}/v1/bookings/{r.json()['id']}/cancel", headers=auth(token), timeout=10)
            say(f"  cancel the EV booking -> {c.status_code} {c.json()['status']}; level_hour_ev free = "
                f"{garage.free('level_hour_ev', 10)}, level_hour free = {garage.free('level_hour', 10)}")
            HTTP.post(f"{WEB}/v1/bookings/{regular.json()['id']}/cancel", headers=auth(token), timeout=10)
        bad = HTTP.post(f"{WEB}/v1/bookings", json={**garage.body(), "spot_type": "truck"}, timeout=10,
                         headers={**auth(token), "Idempotency-Key": f"lr6-{uuid.uuid4()}"})
        say(f"POST /v1/bookings spot_type=truck -> {bad.status_code} {bad.json().get('errors')}")
    finally:
        garage.close()


def exp_n_sees_ev() -> None:
    """An EV booking made by N+1, then seen and cancelled by version N (app-a switched to project-web:lr5,
    reached straight at :8001); app-a goes back to N+1 at the end."""
    garage = Garage(spots=2, ev=1)
    _, token = new_user("t6n")
    try:
        h = {**auth(token)}
        reg = HTTP.post(f"{APP_B}/v1/bookings", json=garage.body(None, hour=10), timeout=10,
                         headers={**h, "Idempotency-Key": f"lr6-{uuid.uuid4()}"}).json()
        ev = HTTP.post(f"{APP_B}/v1/bookings", json=garage.body("ev", hour=10), timeout=10,
                        headers={**h, "Idempotency-Key": f"lr6-{uuid.uuid4()}"}).json()
        say(f"N+1 (app-b): regular booking {reg['id'][:8]} ({reg['spot_type']}), EV booking {ev['id'][:8]} ({ev['spot_type']})")
        say(f"  level {garage.level}: spots=2, ev_spots=1; level_hour free = {garage.free('level_hour', 10)}, "
            f"level_hour_ev free = {garage.free('level_hour_ev', 10)}")
        say("$ APP_TAG=lr5 docker compose up -d --no-deps app-a")
        print(run_env(["docker", "compose", "up", "-d", "--no-deps", "app-a"], APP_TAG="lr5"), flush=True)
        _ready_instance(APP_A)
        say("app-a now runs", run(["docker", "inspect", "-f", "{{.Config.Image}}", run(["docker", "compose", "ps", "-q", "app-a"])]))
        b = HTTP.get(f"{APP_A}/v1/bookings/{ev['id']}", headers=h, timeout=10).json()
        say(f"version N reads the EV booking: field spot_type in the answer: {'spot_type' in b}; the old client "
            f"shows it as an ordinary booking: status={b['status']} plate={b['plate']} hours={b['hours']}")
        c = HTTP.post(f"{APP_A}/v1/bookings/{ev['id']}/cancel", headers=h, timeout=10)
        say(f"version N cancels the EV booking -> {c.status_code} {c.json().get('status')}")
        free, ev_free = garage.free('level_hour', 10), garage.free('level_hour_ev', 10)
        say(f"  level_hour free = {free} (2 regular spots, 1 regular booking active: correct is 1); "
            f"level_hour_ev free = {ev_free} (no EV booking active: correct is 1)")
        extra = [HTTP.post(f"{APP_A}/v1/bookings", json=garage.body(None, hour=10), timeout=10,
                           headers={**h, "Idempotency-Key": f"lr6-{uuid.uuid4()}"}).status_code for _ in range(2)]
        n = db.execute("SELECT count(*) AS n FROM booking WHERE level_id = %s AND status = 'confirmed' "
                       "AND spot_type = 'regular'", (garage.level,)).fetchone()["n"]
        say(f"  two more regular bookings of that hour through N -> {extra}; confirmed regular bookings of the hour: "
            f"{n} on 2 regular spots -> invariant 1 {'BROKEN' if n > 2 else 'holds'}; the EV spot "
            f"{'is lost (nobody can book it)' if ev_free == 0 else 'is free'}")
    finally:
        sh("docker compose up -d --no-deps app-a")
        _ready_instance(APP_A)
        say("app-a back to", run(["docker", "inspect", "-f", "{{.Config.Image}}", run(["docker", "compose", "ps", "-q", "app-a"])]))
        db.execute("UPDATE booking SET status = 'cancelled' WHERE level_id = %s", (garage.level,))
        garage.close()
        say("test level", garage.level, "closed out (its bookings cancelled, tariff deleted)")


# --- O6.3: SIGTERM under long requests --------------------------------------------------------------------------
async def exp_drain() -> None:
    _, token = new_user("t6d")
    garage = Garage(spots=50)
    t_stop: list[float] = []
    long_results: list[dict] = []
    short_results: list[dict] = []
    ready_a: list[tuple[float, str]] = []

    async def long_get(i: int, http: httpx.AsyncClient) -> None:
        t = time.monotonic() - T0
        try:
            r = await http.get(f"{WEB}/v1/bookings", params={"limit": 5, "debug_delay_ms": 6000}, headers=auth(token))
            long_results.append({"i": i, "kind": "GET list", "sent": t, "status": r.status_code,
                                 "instance": r.headers.get("x-instance"), "took": time.monotonic() - T0 - t})
        except httpx.HTTPError as exc:
            long_results.append({"i": i, "kind": "GET list", "sent": t, "status": type(exc).__name__,
                                 "instance": None, "took": time.monotonic() - T0 - t})

    async def long_post(i: int, http: httpx.AsyncClient) -> None:
        t = time.monotonic() - T0
        r = await http.post(f"{WEB}/v1/bookings", params={"debug_delay_ms": 6000}, json=garage.body(),
                            headers={**auth(token), "Idempotency-Key": f"lr6-drain-{uuid.uuid4()}"})
        long_results.append({"i": i, "kind": "POST booking", "sent": t, "status": r.status_code,
                             "instance": r.headers.get("x-instance"), "took": time.monotonic() - T0 - t,
                             "id": r.json().get("id")})

    async def shorts(http: httpx.AsyncClient, until: float) -> None:
        i = 0
        while time.monotonic() - T0 < until:
            t = time.monotonic() - T0
            try:
                r = await http.get(f"{WEB}/v1/garages")
                short_results.append({"sent": t, "status": r.status_code, "instance": r.headers.get("x-instance")})
            except httpx.HTTPError as exc:
                short_results.append({"sent": t, "status": type(exc).__name__, "instance": None})
            i += 1
            await asyncio.sleep(0.25)

    async def poll_ready(until: float) -> None:
        async with httpx.AsyncClient(timeout=1) as http:
            last = None
            while time.monotonic() - T0 < until:
                try:
                    r = await http.get(f"{APP_A}/ready")
                    state = f"/ready {r.status_code} {r.json().get('status')}"
                    g = await http.get(f"{APP_A}/v1/garages")
                    state += f" | GET /v1/garages {g.status_code}" + (
                        f" {g.json().get('type', '').rsplit('/', 1)[-1]} Retry-After={g.headers.get('retry-after')}"
                        if g.status_code >= 400 else "")
                except httpx.HTTPError as exc:
                    state = type(exc).__name__
                if state != last:
                    ready_a.append((time.monotonic() - T0, state))
                    last = state
                await asyncio.sleep(0.1)

    async def stop_a() -> None:
        await asyncio.sleep(1.5)
        t_stop.append(time.monotonic() - T0)
        say("$ docker compose stop app-a   (SIGTERM, stop_grace_period 30 s)")
        out = await asyncio.to_thread(run, ["docker", "compose", "stop", "app-a"])
        say(f"docker compose stop app-a returned after {time.monotonic() - T0 - t_stop[0]:.2f} s: {out.splitlines()[-1]}")

    since = datetime.now(UTC).isoformat()
    say("12 long requests through nginx (debug_delay_ms=6000): 8 GET list + 4 POST booking; stop app-a at 1.5 s; "
        "a short GET /v1/garages every 0.25 s until 14 s; app-a polled straight at :8001")
    async with httpx.AsyncClient(timeout=40) as http:
        tasks = [asyncio.create_task(long_get(i, http)) for i in range(8)]
        tasks += [asyncio.create_task(long_post(8 + i, http)) for i in range(4)]
        await asyncio.gather(*tasks, shorts(http, 14), poll_ready(14), stop_a())

    say("long requests (sent before SIGTERM at %.2f s):" % t_stop[0])
    for r in sorted(long_results, key=lambda x: x["i"]):
        say(f"  #{r['i']:<2} {r['kind']:<12} sent {r['sent']:5.2f}s -> {r['status']} from {r['instance']} "
            f"after {r['took']:.2f}s")
    by_inst = Counter((r["instance"], r["status"]) for r in long_results)
    say("  by instance and status:", dict(by_inst))
    ids = [r.get("id") for r in long_results if r.get("id")]
    rows = db.execute("SELECT count(*) AS n FROM booking WHERE id = ANY(%s) AND status = 'confirmed'", (ids,)).fetchone()
    say(f"  bookings of the 4 POSTs in the database: {rows['n']} confirmed of {len(ids)} ids returned")
    say("app-a straight at :8001 (/ready and a business route), changes only:")
    for t, state in ready_a:
        say(f"  {t:5.2f}s {state}")
    after = [r for r in short_results if r["sent"] > t_stop[0]]
    say(f"short requests after SIGTERM: {len(after)}; by instance and status:",
        dict(Counter((r["instance"], r["status"]) for r in after)))
    say("short requests before SIGTERM: by instance:", dict(Counter(r["instance"] for r in short_results
                                                                       if r["sent"] <= t_stop[0])))
    logs = run(["docker", "compose", "logs", "--no-log-prefix", "--since", since, "app-a"])
    say("app-a log (shutdown lines and requests answered during the drain):")
    for line in logs.splitlines():
        if any(k in line for k in ("shutdown.", "app.stopped", "Shutting down", "Waiting for", "Finished server")) or \
                ('"http.request"' in line and ("debug" in line or '"status":503' in line or "/v1/bookings" in line)):
            print("   ", line[:220], flush=True)
    sh("docker compose start app-a")
    _ready_instance(APP_A)
    sh("docker compose exec -T nginx nginx -s reload", quiet=True)
    garage.close()
    say("app-a started again")


def _logs(service: str, since: str, *needles: str) -> list[str]:
    out = run(["docker", "compose", "logs", "--no-log-prefix", "--since", since, service])
    return [line for line in out.splitlines() if any(n in line for n in needles)]


async def exp_drain_bg() -> None:
    """O6.3 of the gateway (1012 in portions) and of the worker (the message in hand is finished)."""
    import feed_client  # noqa: PLC0415
    feed_client.CLOCK = T0
    garage = Garage(spots=200)
    # 1. gateway-a: 10 clients through nginx, stop gateway-a, bookings meanwhile
    users = [new_user("t6g") for _ in range(10)]
    stop = asyncio.Event()
    clients = [feed_client.FeedClient(f"c{i}", WEB, tok, [WEB.replace("http", "ws", 1)], quiet=True)
               for i, (_, tok) in enumerate(users)]
    tasks = [asyncio.create_task(c.run(stop)) for c in clients]
    await asyncio.gather(*(asyncio.wait_for(c.online.wait(), 15) for c in clients))
    say("10 clients online through nginx, gateways:", dict(Counter(c.gateways[-1] for c in clients)))
    since = datetime.now(UTC).isoformat()
    stopper = asyncio.create_task(asyncio.to_thread(run, ["docker", "compose", "stop", "gateway-a"]))
    say("$ docker compose stop gateway-a; meanwhile every user books 3 times, one round every 3 s")
    async with httpx.AsyncClient(timeout=15) as http:
        for _ in range(3):
            for _, tok in users:
                r = await http.post(f"{WEB}/v1/bookings", json=garage.body(),
                                    headers={**auth(tok), "Idempotency-Key": f"lr6-g-{uuid.uuid4()}"})
                assert r.status_code == 201, r.text
            await asyncio.sleep(3)
    say("docker compose stop gateway-a:", (await stopper).splitlines()[-1].strip())
    for (uid, _), c in zip(users, clients):
        head = db.execute("SELECT coalesce(max(position), 0) AS p FROM notification WHERE user_id = %s",
                          (uid,)).fetchone()["p"]
        deadline = time.monotonic() + 20
        while c.last_applied < head and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
    stop.set()
    await asyncio.gather(*tasks)
    for (uid, _), c in zip(users, clients):
        rows = [r["position"] for r in db.execute("SELECT position FROM notification WHERE user_id = %s ORDER BY position",
                                                  (uid,)).fetchall()]
        applied = [n["position"] for n in c.applied]
        say(f"  {c.name}: gateways {c.gateways}, close codes {c.close_codes[:-1]}, database {rows}, applied {applied}, "
            f"twice {[k for k, v in c.times_applied.items() if v > 1] or 'none'} -> "
            f"{'ok' if applied == rows else 'MISMATCH'}")
    say("gateway-a log:")
    for line in _logs("gateway-a", since, "shutdown.", "ws.draining", "ws.closed_portion", "ws.refused", "gateway.stopped"):
        print("   ", line[:200], flush=True)
    sh("docker compose start gateway-a")
    sh("docker compose exec -T nginx nginx -s reload", quiet=True)

    # 2. worker: stop it while it handles an entry (the simulator answers in 1-3 s)
    _, tok = new_user("t6w")
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    async with httpx.AsyncClient(timeout=15) as http:
        b = (await http.post(f"{WEB}/v1/bookings", json={"level_id": garage.level, "from_hour": start.isoformat(),
                                                         "hours": 1, "plate": "LR6W0001"},
                             headers={**auth(tok), "Idempotency-Key": f"lr6-w-{uuid.uuid4()}"})).json()
        since = datetime.now(UTC).isoformat()
        r = await http.post(f"{WEB}/v1/bookings/{b['id']}/entries",
                            headers={**auth(tok), "Idempotency-Key": f"lr6-w-{uuid.uuid4()}"})
        op_id = r.json()["id"]
    say(f"entry requested: operation {op_id[:8]}; waiting for worker.started, then docker compose stop worker")
    deadline = time.monotonic() + 20
    while not _logs("worker", since, op_id) and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
    say("$ docker compose stop worker")
    out = await asyncio.to_thread(run, ["docker", "compose", "stop", "worker"])
    say("docker compose stop worker:", out.splitlines()[-1].strip())
    for line in _logs("worker", since, op_id, "process.draining", "consumer.", "process.stopped"):
        print("   ", line[:220], flush=True)
    op = db.execute("SELECT state, version FROM operation WHERE id = %s", (op_id,)).fetchone()
    n = db.execute("SELECT count(*) AS n FROM processed_message WHERE consumer = 'worker' AND event_id = "
                   "(SELECT id FROM outbox WHERE type = 'entry.requested' AND msg_key = %s)", (b["id"],)).fetchone()["n"]
    say(f"operation after the stop: {op['state']} (version {op['version']}), processed_message rows {n}")
    since = datetime.now(UTC).isoformat()
    sh("docker compose start worker")
    await asyncio.sleep(8)
    again = _logs("worker", since, op_id)
    say(f"after the restart the worker log mentions the operation {len(again)} times "
        f"(0 = the offset was committed, the message is not read again)")
    garage.close()


# --- O6.4: rolling update under load with a connected notification client ---------------------------------------
async def exp_rolling(minutes: float, tag: str) -> None:
    import feed_client  # noqa: PLC0415 - needs websockets, only this experiment
    feed_client.CLOCK = T0

    garage = Garage(spots=500)
    users = [new_user("t6l") for _ in range(12)]
    feed_user, feed_token = users[0]
    stop = asyncio.Event()  # the feed client
    load_stop = asyncio.Event()
    stats: Counter[str] = Counter()  # ok / domain / tech
    per_route: Counter[tuple[str, str]] = Counter()
    timeline: Counter[tuple[int, str]] = Counter()
    errors: list[str] = []
    ops: Counter[str] = Counter()
    instances: Counter[str] = Counter()

    def record(route: str, status: int | str, t: float, inst: str | None) -> str:
        if isinstance(status, int) and status < 400:
            kind = "ok"
        elif isinstance(status, int) and status < 500:
            kind = "domain"
        else:
            kind = "tech"
        stats[kind] += 1
        per_route[(route, str(status))] += 1
        timeline[(int(t // 10) * 10, kind)] += 1
        if inst:
            instances[inst] += 1
        if kind == "tech":
            errors.append(f"{t:7.2f}s {route} -> {status}")
        return kind

    async def call(http, method, url, route, **kw):
        """One HTTP attempt, recorded. Returns the response or None (network error)."""
        t = time.monotonic() - T0
        try:
            r = await http.request(method, url, **kw)
        except httpx.HTTPError as exc:
            record(route, type(exc).__name__, t, None)
            return None
        record(route, r.status_code, t, r.headers.get("x-instance"))
        return r

    async def with_retries(http, method, url, route, **kw):
        """The client of the course: a technical failure (5xx, no answer) is repeated with THE SAME request
        (the same Idempotency-Key), after Retry-After or 1 s, at most 3 more times."""
        for attempt in range(4):
            r = await call(http, method, url, route, **kw)
            if r is not None and r.status_code < 500:
                return r
            await asyncio.sleep(float(r.headers.get("retry-after", 1)) if r is not None else 1.0)
        return None

    async def worker(n: int) -> None:
        async with httpx.AsyncClient(timeout=15) as http:
            i = 0
            while not load_stop.is_set():
                i += 1
                user_id, token = users[0] if i % 3 == 0 else users[1 + (n + i) % (len(users) - 1)]
                h = auth(token)
                body = garage.body(hour=(n * 997 + i) % 20)
                body["from_hour"] = (datetime.fromisoformat(body["from_hour"])
                                     + timedelta(days=(n * 31 + i) % 300)).isoformat()
                r = await with_retries(http, "POST", f"{WEB}/v1/bookings", "POST /v1/bookings", json=body,
                                       headers={**h, "Idempotency-Key": f"lr6-load-{uuid.uuid4()}"})
                ops["book " + ("ok" if r is not None and r.status_code == 201 else
                               f"{r.status_code}" if r is not None else "lost")] += 1
                await with_retries(http, "GET", f"{WEB}/v1/bookings", "GET /v1/bookings", params={"limit": 10}, headers=h)
                await with_retries(http, "GET", f"{WEB}/v1/garages", "GET /v1/garages")
                if r is not None and r.status_code == 201:
                    c = await with_retries(http, "POST", f"{WEB}/v1/bookings/{r.json()['id']}/cancel",
                                           "POST /v1/bookings/{id}/cancel", headers=h)
                    ops["cancel " + ("ok" if c is not None and c.status_code == 200 else "fail")] += 1
                await asyncio.sleep(0.05)

    client = feed_client.FeedClient("feed@nginx", WEB, feed_token, [WEB.replace("http", "ws", 1)], quiet=True)
    feed_task = asyncio.create_task(client.run(stop))
    await asyncio.wait_for(client.online.wait(), 15)
    say(f"feed client of {feed_user} connected through nginx to {client.gateways[-1]}")
    started = time.monotonic()
    workers = [asyncio.create_task(worker(n)) for n in range(8)]
    await asyncio.sleep(15)
    say(f"$ APP_TAG={tag} BUILD=0 sh web/tools/rolling-update.sh   (load running for 15 s)")
    t_roll = time.monotonic() - T0
    proc = await asyncio.create_subprocess_shell(
        "sh web/tools/rolling-update.sh", env={**ENV, "APP_TAG": tag, "BUILD": "0"},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    assert proc.stdout is not None
    async for raw in proc.stdout:
        line = raw.decode(errors="replace").rstrip()
        if line and not any(s in line for s in (" Container ", "configuration file", "signal process")):
            say("  rolling:", line)
    await proc.wait()
    t_roll_end = time.monotonic() - T0
    say(f"rolling update finished in {t_roll_end - t_roll:.1f} s; load goes on until {minutes} min")
    while time.monotonic() - started < minutes * 60:
        await asyncio.sleep(1)
    load_stop.set()
    await asyncio.gather(*workers)
    duration = time.monotonic() - started
    # the feed: everything the database has for the feed user must reach the client exactly once
    rows = db.execute("SELECT position, id FROM notification WHERE user_id = %s ORDER BY position", (feed_user,)).fetchall()
    head = rows[-1]["position"] if rows else 0
    deadline = time.monotonic() + 30
    while client.last_applied < head and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
    say(f"load stopped; the feed client reached position {client.last_applied} of head {head} "
        f"{time.monotonic() - T0 - duration - (started - T0):.1f} s after the last request")
    stop.set()
    await feed_task
    total = sum(stats.values())
    say(f"duration {duration:.1f} s, HTTP requests {total} ({total / duration:.1f}/s), instances {dict(instances)}")
    say(f"  ok (2xx) {stats['ok']}, domain refusals (4xx) {stats['domain']}, technical (5xx + no answer) "
        f"{stats['tech']} = {100 * stats['tech'] / max(total, 1):.3f} % (limit 0.5 %)")
    say("  by route and status:", {f"{k[0]} {k[1]}": v for k, v in sorted(per_route.items())})
    say("  operations:", dict(ops))
    say("  technical errors:", errors or "none")
    say("  per 10 s (from the start of the script):")
    for t in sorted({k[0] for k in timeline}):
        mark = " <- rolling update" if t_roll - 10 < t <= t_roll_end else ""
        say(f"    {t:4d}-{t + 10:<4d}s ok {timeline[(t, 'ok')]:5d} domain {timeline[(t, 'domain')]:3d} "
            f"tech {timeline[(t, 'tech')]:3d}{mark}")
    applied = [n["position"] for n in client.applied]
    dupes = [k for k, v in client.times_applied.items() if v > 1]
    missing = sorted(set(r["position"] for r in rows) - set(applied))
    say(f"feed client: sessions {client.sessions}, gateways in order {client.gateways}, close codes {client.close_codes}")
    say(f"  database: {len(rows)} notifications of {feed_user}, head {head}; the client applied {len(applied)} "
        f"(last_applied {client.last_applied}), via {dict(client.via)}, skipped duplicates {client.skipped}")
    say(f"  missing {missing[:20] if missing else 'none'}, applied twice {dupes or 'none'}; "
        f"positions in order without gaps: {applied == list(range(1, len(applied) + 1))}")
    garage.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what")
    parser.add_argument("--base", default=WEB)
    parser.add_argument("--minutes", type=float, default=3.0)
    parser.add_argument("--tag", default="dev", help="APP_TAG rolled out by the rolling experiment")
    args = parser.parse_args()
    say("web_lr6", args.what, datetime.now(UTC).isoformat(timespec="seconds"))
    if args.what == "replay":
        exp_replay(args.base)
    elif args.what == "versions":
        exp_versions()
    elif args.what == "nulls":
        exp_nulls()
    elif args.what == "flag":
        exp_flag()
    elif args.what == "n-sees-ev":
        exp_n_sees_ev()
    elif args.what == "drain":
        asyncio.run(exp_drain())
    elif args.what == "drain-bg":
        asyncio.run(exp_drain_bg())
    elif args.what == "rolling":
        asyncio.run(exp_rolling(args.minutes, args.tag))
    else:
        raise SystemExit(f"unknown experiment {args.what}")


if __name__ == "__main__":
    main()
