"""Web lab 5 (O5.3, O5.4): two clients of one user on different gateways apply every notification exactly once.

Own code, because no kit tool reads the notifications: tools/ws-fleet.mjs only opens connections and counts
them per gateway. The client itself is feed_client.py (the algorithm of the browser client: buffer the live
frames, read head, catch up the history, skip what is applied, fill a gap from the history).

    experiments/run.sh web-lr5-feed
The wrapper starts this script, makes notifications with tools/workload (bookings of the same user) and stops
gateway-a meanwhile. The script keeps two clients of user1: A first on gateway-a (:8091), B on gateway-b (:8092),
both reconnect through nginx; both drop their connection at random (--drop). It ends when --seconds passed and
both clients reached head; it prints and checks: positions 1..head applied once each, in order, by both.
"""

import argparse
import asyncio
import json
import sys
import time

import feed_client
import httpx
from feed_client import FeedClient

WEB = "http://localhost:8080"


def login(user: str, password: str) -> str:
    r = httpx.post(f"{WEB}/v1/auth/login", json={"login": user, "password": password}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


async def main(args: argparse.Namespace) -> int:
    feed_client.CLOCK = time.monotonic()
    token = login("user1", "user1-pass")
    urls = {"A": ["ws://localhost:8091", "ws://localhost:8080"],  # the client adds /v1/ws?ticket=...
            "B": ["ws://localhost:8092", "ws://localhost:8080"]}
    clients = [FeedClient(name, WEB, token, url, drop_share=args.drop, seed=i + 1, quiet=True)
               for i, (name, url) in enumerate(urls.items())]
    stop = asyncio.Event()
    tasks = [asyncio.create_task(c.run(stop)) for c in clients]
    print("clients A (gateway-a, then nginx) and B (gateway-b, then nginx) of user1 started", flush=True)
    await asyncio.sleep(args.seconds)
    async with httpx.AsyncClient(timeout=10) as http:
        for _ in range(60):  # both reach the head committed by now
            head = (await http.get(f"{WEB}/v1/me/notifications/head",
                                   headers={"Authorization": f"Bearer {token}"})).json()["position"]
            if all(c.last_applied >= head for c in clients):
                break
            await asyncio.sleep(1)
    stop.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    ok = True
    for c in clients:
        positions = [n["position"] for n in c.applied]
        once = positions == list(range(1, head + 1))
        ok &= once
        print(json.dumps({"client": c.name, "head": head, "applied": len(positions), "in_order_once": once,
                          "skipped_repeats": c.skipped, "sessions": c.sessions, "close_codes": {str(k): c.close_codes.count(k) for k in set(c.close_codes)}}))
    print("O5.3: every position 1..head applied exactly once by both clients:", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=40)
    p.add_argument("--drop", type=float, default=0.05, help="share of frames after which the client drops")
    sys.exit(asyncio.run(main(p.parse_args())))
