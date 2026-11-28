-- Invariant 1 on the days of one run of experiments/run.sh web-lr2-last-spot (psql -v days="'d1','d2'"):
-- hours of the level race-test (1 spot) whose confirmed bookings exceed its spots.
WITH taken AS (
    SELECT h AS hour, count(*) AS bookings
    FROM booking b
    CROSS JOIN LATERAL generate_series(b.from_hour, b.expires_at - interval '1 hour', interval '1 hour') h
    WHERE b.status = 'confirmed' AND b.level_id = 'race-test' AND (b.from_hour AT TIME ZONE 'UTC')::date IN (:days)
    GROUP BY h
)
SELECT count(*) AS booked_hours, count(*) FILTER (WHERE bookings > 1) AS hours_over_spots,
       coalesce(max(bookings), 0) AS max_bookings_in_hour, sum(bookings) AS bookings
FROM taken;
