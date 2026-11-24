"""Client screenshots of the Web lab 6 report: the booking form with and without the EV choice, the list with
the EV badge.

Needs the stand after step 5 of lab 6 (migrations 012-015, 905; the flag ev-booking on) and the client
(npm --prefix web/client run dev, :5173). Uses the installed Microsoft Edge (channel "msedge"):

    uv run --no-project --python 3.13 --with playwright --with httpx --with pillow python scripts/screenshots/web-lr6.py

Writes docs/reports/img/web-lr6-*.png:
  form-ev     - flag on: South Mall, Level 1 (40 spots · 6 EV), the spot type EV charging chosen, an hour picked,
                the summary with «Spot: EV charging» (the level and time section next to the summary);
  form-no-ev  - the same form with the flag turned off in web/configs/flags/flags.json: no spot type choice,
                the request is the one of client N; the file is restored at the end;
  list-ev     - My bookings of user1 with an EV booking (badge EV) above a regular one.
Bookings are made through the API for user1 on mall-1 eight days ahead and cancelled at the end.
"""

import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import Page, expect, sync_playwright

CLIENT = os.environ.get("CLIENT_URL", "http://localhost:5173")
API = os.environ.get("WEB_BASE", "http://127.0.0.1:8080")
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "reports" / "img"
FLAGS = ROOT / "web" / "configs" / "flags" / "flags.json"
RUN = uuid.uuid4().hex[:3].upper()
HTTP = httpx.Client(timeout=10)
TOKEN = HTTP.post(f"{API}/v1/auth/login", json={"login": "user1", "password": "user1-pass"}).json()["access_token"]
DAY = (datetime.now(UTC) + timedelta(days=8)).date()
made: list[str] = []


def book(hour_utc: int, spot_type: str | None) -> None:
    body = {"level_id": "mall-1", "from_hour": f"{DAY.isoformat()}T{hour_utc:02d}:00:00+00:00", "hours": 2,
            "plate": f"AA{RUN}{hour_utc}KB"[:12]}
    if spot_type:
        body["spot_type"] = spot_type
    r = HTTP.post(f"{API}/v1/bookings", json=body,
                  headers={"Authorization": f"Bearer {TOKEN}", "Idempotency-Key": f"shot-{uuid.uuid4()}"})
    r.raise_for_status()
    made.append(r.json()["id"])


def set_flag(on: bool) -> None:
    text = FLAGS.read_text(encoding="utf-8")
    start = text.index('"ev-booking"')
    key = '"defaultVariant": '
    i = text.index(key, start) + len(key)
    j = text.index('"', i + 1) + 1
    FLAGS.write_text(text[:i] + ('"on"' if on else '"off"') + text[j:], encoding="utf-8", newline="")
    deadline = time.monotonic() + 20  # flagd rereads the file, every instance caches 5 s
    while time.monotonic() < deadline:
        features = HTTP.get(f"{API}/v1/garages").json()["features"]
        if features["ev_booking"] is on:
            time.sleep(6)  # the other instance too
            return
        time.sleep(1)
    raise SystemExit("the flag did not switch")


def login(page: Page) -> None:
    page.goto(f"{CLIENT}/?view=bookings")
    form = page.get_by_test_id("login-form")
    form.get_by_label("Login").fill("user1")
    form.get_by_label("Password").fill("user1-pass")
    form.get_by_role("button", name="Log in").click()
    expect(page.get_by_role("heading", name="My bookings")).to_be_visible(timeout=15000)


def form(page: Page, spot: str | None) -> None:
    start = f"{DAY.isoformat()}T12:00:00+02:00"
    url = f"{CLIENT}/?view=book&garage=mall&level=mall-1&day={DAY.isoformat()}&hours=2&from={start.replace('+', '%2B')}"
    if spot:
        url += f"&spot={spot}"
    page.goto(url)
    expect(page.locator("#s-time")).to_be_visible()
    page.get_by_label("Licence plate").fill(f"AA{RUN}0KB")
    page.wait_for_timeout(800)


def shot_form(page: Page, out: Path) -> None:
    page.mouse.move(0, 0)
    section = page.locator("section[aria-labelledby='s-time']").bounding_box()
    aside = page.locator("aside.col-side").bounding_box()
    x0, y0 = section["x"] - 8, min(section["y"], aside["y"]) - 8
    x1 = aside["x"] + aside["width"] + 8
    y1 = max(section["y"] + section["height"], aside["y"] + aside["height"]) + 8
    page.screenshot(path=out, clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0})


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    original = FLAGS.read_bytes()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            ctx = browser.new_context(viewport={"width": 1180, "height": 1000}, device_scale_factor=2)
            page = ctx.new_page()
            login(page)

            set_flag(True)
            form(page, "ev")
            expect(page.get_by_role("radiogroup", name="Spot type")).to_be_visible()
            expect(page.locator("aside")).to_contain_text("EV charging")
            shot_form(page, OUT / "web-lr6-form-ev.png")

            set_flag(False)
            form(page, "ev")  # the same link: without the flag the choice is not offered
            expect(page.get_by_role("radiogroup", name="Spot type")).to_have_count(0)
            shot_form(page, OUT / "web-lr6-form-no-ev.png")
            set_flag(True)

            book(6, "ev")  # the list shows upcoming bookings by time: the EV one first
            book(9, None)
            page.goto(f"{CLIENT}/?view=bookings")
            first = page.locator("li.card.booking").first
            expect(first.locator(".badge.ev")).to_have_text("EV")
            expect(page.locator("li.card.booking").nth(1).locator(".badge.ev")).to_have_count(0)
            page.mouse.move(0, 0)
            a = first.bounding_box()
            b = page.locator("li.card.booking").nth(1).bounding_box()
            page.screenshot(path=OUT / "web-lr6-list-ev.png",
                            clip={"x": a["x"] - 8, "y": a["y"] - 8, "width": a["width"] + 16,
                                  "height": b["y"] + b["height"] - a["y"] + 16})
            browser.close()
    finally:
        FLAGS.write_bytes(original)
        for booking_id in made:  # free the demo spots again
            HTTP.post(f"{API}/v1/bookings/{booking_id}/cancel", headers={"Authorization": f"Bearer {TOKEN}"})
    for f in sorted(OUT.glob("web-lr6-*.png")):
        with Image.open(f) as img:
            print("written:", f.name, img.size)


if __name__ == "__main__":
    main()
