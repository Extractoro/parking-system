"""Backfill of booking.spot_type (Web lab 6, O6.1, step 3): NULL -> 'regular' in portions.

Run only when every instance writing bookings is version N+1 (it writes spot_type itself), otherwise
version N keeps inserting new NULL rows behind the backfill:

    uv run --no-project --with "psycopg[binary]" python scripts/backfill_spot_type.py [--batch 1000] [--pause 0.5]

Each portion is its own short transaction (UPDATE of at most --batch rows picked with FOR UPDATE SKIP LOCKED,
so a booking being cancelled right now is skipped and taken by a later portion), then a pause, so the table is
never locked as a whole and the bookings keep going. A NULL row was inserted by version N, which only knows
regular spots, so 'regular' is its real value. Repeating the script is safe: it finds nothing to do.
DATABASE_URL (postgresql://app:app@localhost:5432/app) can be overridden.
"""

import argparse
import os
import sys
import time

import psycopg

URL = os.environ.get("DATABASE_URL", "postgresql://app:app@localhost:5432/app")

PORTION = """
    UPDATE booking SET spot_type = 'regular'
    WHERE id IN (SELECT id FROM booking WHERE spot_type IS NULL LIMIT %s FOR UPDATE SKIP LOCKED)
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=int, default=1000)
    parser.add_argument("--pause", type=float, default=0.5)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    started = time.monotonic()
    with psycopg.connect(URL, autocommit=True) as conn:
        left = conn.execute("SELECT count(*) FROM booking WHERE spot_type IS NULL").fetchone()[0]
        total = conn.execute("SELECT count(*) FROM booking").fetchone()[0]
        print(f"bookings: {total}, spot_type IS NULL: {left}; portions of {args.batch}, pause {args.pause} s", flush=True)
        done, portion = 0, 0
        while True:
            with conn.transaction():
                updated = conn.execute(PORTION, (args.batch,)).rowcount
            if updated == 0:
                break
            portion += 1
            done += updated
            left = conn.execute("SELECT count(*) FROM booking WHERE spot_type IS NULL").fetchone()[0]
            print(f"portion {portion}: updated {updated}, done {done}, NULL left {left}, "
                  f"{time.monotonic() - started:.1f} s", flush=True)
            time.sleep(args.pause)
        left = conn.execute("SELECT count(*) FROM booking WHERE spot_type IS NULL").fetchone()[0]
    print(f"finished: {done} rows in {portion} portions, {time.monotonic() - started:.1f} s; NULL left {left}", flush=True)


if __name__ == "__main__":
    main()
