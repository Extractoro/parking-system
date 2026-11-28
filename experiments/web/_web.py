"""Steps shared by the Web scenarios of tools/workload (imported by them, not a scenario itself).

Every scenario logs in through the API (demo users of migration 904) and books on a day far in the future
chosen by --set day=YYYY-MM-DD, so runs do not collide with each other or with the demo data.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

PASSWORDS = {"user1": "user1-pass", "user2": "user2-pass", "staff1": "staff1-pass"}


def login(ctx, user: str = "user1", service: str = "web") -> dict[str, str]:
    """Authorization header of a new session of `user`."""
    r = ctx.request("POST", "/v1/auth/login", service=service,
                    body={"login": user, "password": PASSWORDS[user]}, label="login")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def key(auth: dict[str, str], k: str | None = None) -> dict[str, str]:
    return {**auth, "Idempotency-Key": k or f"exp-{uuid.uuid4()}"}


def hour(day: str, at: int) -> str:
    """ISO start of the hour `at` UTC of `day` (standard library only, no zone database on Windows).
    For 6 <= at <= 18 the hour lies inside the same local day of Europe/Kyiv (UTC+2/+3)."""
    d = date.fromisoformat(day)
    return datetime(d.year, d.month, d.day, at, tzinfo=UTC).isoformat()


def current_hour() -> str:
    return datetime.now(UTC).replace(minute=0, second=0, microsecond=0).isoformat()


def free(ctx, auth, level: str, day: str, at: int, service: str = "web") -> int:
    """Free regular spots of the hour `at` of `day` (GET /v1/levels/{id}/hours)."""
    r = ctx.request("GET", f"/v1/levels/{level}/hours?day={day}", service=service, headers=auth, label="hours")
    want = datetime.fromisoformat(hour(day, at))
    return next(h["free"] for h in r.json()["hours"] if datetime.fromisoformat(h["hour"]) == want)


def far_day(seed: int) -> str:
    """A day of 2041-2090 from a number (the wrappers pass a new one per run)."""
    return (date(2041, 1, 1) + timedelta(days=seed % (365 * 50))).isoformat()
