"""Web lab 6: the planned change "EV spots" - compatibility with client N and events of schema 1 (O6.2),
the new fields, the EV pool behind the flag ev-booking (O6.1).

Stand: docker compose up -d nginx publisher worker relay external-sim flags (+ api for the relay), migrations
012-015 and 905 applied. The tests do not switch the flag: they read it from the catalog (features.ev_booking)
and check the behaviour that goes with its current value. Own test garages t-xxxx, as in test_lr4.py.
"""

import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from psycopg.types.json import Jsonb

import compat_replay
from web_support import BASE, auth, headers, make_user

FIXTURES = Path(__file__).parent / "fixtures"


def slug(r) -> str:
    return r.json()["type"].rsplit("/", 1)[-1]


@pytest.fixture
def garage(db):
    """A garage with one level: 2 regular spots and 1 EV spot."""
    gid = f"t-{uuid.uuid4().hex[:8]}"
    db.execute("INSERT INTO garage (id, name, tz) VALUES (%s, %s, 'Europe/Kyiv')", (gid, gid))
    db.execute("INSERT INTO tariff (garage_id, minor_per_hour) VALUES (%s, 1000)", (gid,))
    db.execute("INSERT INTO level (id, garage_id, name, spots, ev_spots) VALUES (%s, %s, 'L1', 2, 1)", (gid + "-1", gid))
    yield gid
    db.execute("DELETE FROM tariff WHERE garage_id = %s", (gid,))


def ev_flag(api) -> bool:
    return api.get("/v1/garages").json()["features"]["ev_booking"]


def body(level: str, day, hour: int = 10, spot_type: str | None = None) -> dict:
    b = {"level_id": level, "from_hour": f"{day.isoformat()}T{hour:02d}:00:00+00:00", "hours": 2, "plate": "EV 0001 AA"}
    if spot_type is not None:
        b["spot_type"] = spot_type
    return b


def test_1_client_v1_requests_work_on_the_new_server(db):
    """O6.2: the saved requests of client N (contracts/client-v1.json) as an ordinary user against N+1."""
    user = make_user(db)
    results = compat_replay.replay(BASE, user.token, log=lambda _: None)
    assert [r["name"] for r in results if not r["ok"]] == [], [r for r in results if not r["ok"]]
    created = next(r for r in results if r["name"] == "create")["body"]
    assert created["spot_type"] == "regular"  # no spot_type in the old request -> a regular spot
    assert next(r for r in results if r["name"] == "cancel")["body"]["status"] == "cancelled"
    row = db.execute("SELECT spot_type FROM booking WHERE id = %s", (created["id"],)).fetchone()
    assert row["spot_type"] == "regular"


def test_2_new_fields_keep_the_old_ones(api, garage, day):
    g = next(x for x in api.get("/v1/garages").json()["items"] if x["id"] == garage)
    assert (g["spots"], g["ev_spots"]) == (2, 1)
    assert g["levels"][0] == {"id": garage + "-1", "name": "L1", "spots": 2, "ev_spots": 1, "closed": False}
    h = api.get(f"/v1/levels/{garage}-1/hours", params={"day": day.isoformat()}).json()
    assert (h["spots"], h["ev_spots"]) == (2, 1)
    assert set(h["hours"][0]) == {"hour", "free", "spots", "ev_free", "ev_spots"}
    assert (h["hours"][0]["free"], h["hours"][0]["ev_free"]) == (2, 1)


def test_3_ev_booking_follows_the_flag(api, db, garage, day):
    user = make_user(db)
    level = garage + "-1"
    r = api.post("/v1/bookings", json=body(level, day, spot_type="ev"), headers=headers(user))
    if not ev_flag(api):
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == "body.spot_type"
        return
    assert r.status_code == 201, r.text
    assert r.json()["spot_type"] == "ev"
    rows = db.execute("SELECT free FROM level_hour_ev WHERE level_id = %s ORDER BY hour", (level,)).fetchall()
    assert [x["free"] for x in rows] == [0, 0]  # both hours of the EV pool, the regular pool untouched
    assert db.execute("SELECT count(*) AS n FROM level_hour WHERE level_id = %s", (level,)).fetchone()["n"] == 0

    second = api.post("/v1/bookings", json=body(level, day, hour=11, spot_type="ev"), headers=headers(user))
    assert second.status_code == 409 and slug(second) == "no-free-spots"  # 11:00 is taken in the EV pool
    regular = api.post("/v1/bookings", json=body(level, day, hour=11), headers=headers(user))
    assert regular.status_code == 201 and regular.json()["spot_type"] == "regular"

    c = api.post(f"/v1/bookings/{r.json()['id']}/cancel", headers=auth(user))
    assert c.status_code == 200 and c.json()["spot_type"] == "ev"
    rows = db.execute("SELECT free FROM level_hour_ev WHERE level_id = %s ORDER BY hour", (level,)).fetchall()
    assert [x["free"] for x in rows] == [1, 1]  # back to the pool it came from
    free = db.execute("SELECT free FROM level_hour WHERE level_id = %s ORDER BY hour", (level,)).fetchall()
    assert [x["free"] for x in free] == [1, 1]  # the regular booking of 11:00-13:00 is still there


def test_4_unknown_spot_type_is_422(api, db, garage, day):
    user = make_user(db)
    r = api.post("/v1/bookings", json=body(garage + "-1", day, spot_type="truck"), headers=headers(user))
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "body.spot_type"


def test_5_level_without_ev_spots_has_no_free_ev_spot(api, db, day):
    if not ev_flag(api):
        pytest.skip("the flag ev-booking is off")
    user = make_user(db)
    r = api.post("/v1/bookings", json=body("mall-2", day, spot_type="ev"), headers=headers(user))
    assert r.status_code == 409 and slug(r) == "no-free-spots" and r.json()["spot_type"] == "ev"


def test_6_booking_created_is_schema_2(api, db, garage, day):
    user = make_user(db)
    r = api.post("/v1/bookings", json=body(garage + "-1", day), headers=headers(user))
    ev = db.execute("SELECT payload FROM outbox WHERE type = 'booking.created' AND msg_key = %s",
                    (r.json()["id"],)).fetchone()["payload"]
    assert ev["data"]["schema_version"] == 2 and ev["data"]["spot_type"] == "regular"


def _wait_operation(db, op_id: str, seconds: float = 60) -> dict:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        op = db.execute("SELECT * FROM operation WHERE id = %s", (op_id,)).fetchone()
        if op["state"] in ("succeeded", "failed"):
            return op
        time.sleep(0.5)
    raise AssertionError("the worker did not finish the operation")


@pytest.mark.parametrize("schema", [1, 2])
def test_7_worker_handles_entry_requested_of_both_schemas(api, db, garage, schema):
    """O6.2: an event of the previous schema (fixture: as version N wrote it, no spot_type) is handled by the
    new worker as a regular spot; schema 2 with spot_type=ev gets the EV text. The event goes the real way:
    outbox -> publisher -> domain-events -> worker."""
    user = make_user(db)
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    spot = "ev" if schema == 2 and ev_flag(api) else None
    b = {"level_id": garage + "-1", "from_hour": start.isoformat(), "hours": 1, "plate": "AA 1234 BB"}
    if spot:
        b["spot_type"] = spot
    booking = api.post("/v1/bookings", json=b, headers=headers(user))
    assert booking.status_code == 201, booking.text
    booking_id, op_id, event_id = booking.json()["id"], str(uuid.uuid4()), str(uuid.uuid4())
    db.execute("INSERT INTO operation (id, user_id, kind, booking_id, state) VALUES (%s, %s, 'entry', %s, 'pending')",
               (op_id, user, booking_id))
    raw = (FIXTURES / "entry_requested_v1.json").read_text(encoding="utf-8")
    for k, v in {"event_id": event_id, "booking_id": booking_id, "operation_id": op_id, "user_id": user,
                 "garage_id": garage}.items():
        raw = raw.replace("{" + k + "}", v)
    event = json.loads(raw)
    event.pop("_comment")
    if schema == 2:
        event["data"] |= {"schema_version": 2, "spot_type": spot or "regular"}
    db.execute("INSERT INTO outbox (id, topic, msg_key, type, payload) VALUES (%s, 'domain-events', %s, %s, %s)",
               (event_id, booking_id, event["type"], Jsonb(event)))

    op = _wait_operation(db, op_id)
    assert op["state"] == "succeeded", op
    text = db.execute("SELECT payload->>'text' AS t FROM notification WHERE user_id = %s AND type = 'entry.opened'",
                      (user,)).fetchone()["t"]
    assert text == ("Barrier opened: EV spot with a charger" if spot == "ev" else "Barrier opened")
    assert db.execute("SELECT count(*) AS n FROM processed_message WHERE consumer = 'worker' AND event_id = %s",
                      (event_id,)).fetchone()["n"] == 1
