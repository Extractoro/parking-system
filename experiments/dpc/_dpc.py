"""Steps shared by the DPC scenarios of tools/workload (imported by them, not a scenario itself)."""

import uuid
from datetime import UTC, datetime

FINAL = ("done", "rejected", "failed")


def auth(ctx) -> dict[str, str]:
    return {"Authorization": f"Bearer {ctx.settings['token']}"}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def entry(ctx, garage: str, plate: str, direction: str = "in", booking_id: str | None = None,
          label: str = "entry") -> str:
    """POST /v1/entries (a 429 is repeated with the same event_id after Retry-After); returns Location."""
    body = {"event_id": f"exp-{uuid.uuid4()}", "garage_id": garage, "plate": plate, "direction": direction,
            "event_time": now()}
    if booking_id:
        body["booking_id"] = booking_id
    while True:
        r = ctx.request("POST", "/v1/entries", service="dpc", headers=auth(ctx), body=body, expected=(202, 429),
                        label=label)
        if r.status == 202:
            return r.headers["location"]
        ctx.wait(float(r.headers.get("retry-after", "1")))


def final(ctx, location: str, interval: float = 0.05) -> dict:
    """GET the request until its state is final (every 50 ms: the delivery wait of O1.5 stays small)."""
    return ctx.poll(location, service="dpc", headers=auth(ctx), interval=interval, label="entry-state",
                    done=lambda r: r.json()["state"] in FINAL).json()
