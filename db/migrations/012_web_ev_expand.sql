-- Web lab 6 (O6.1), step 1 of the planned change "spots with an EV charger" (card C09, section 6): EXPAND.
-- Only additions: version N (tag web-lr5) does not read any of them and keeps working on this schema.
-- The regular capacity keeps its meaning: level.spots and level_hour.free are the spots WITHOUT a charger.
-- Owner: Web.

-- spots with a charger on a level, in addition to level.spots; 0 = the level has none
ALTER TABLE level ADD COLUMN ev_spots int NOT NULL DEFAULT 0 CHECK (ev_spots >= 0);

-- free EV spots per level and hour: the same model as level_hour (rows are created lazily by the booking
-- transaction with free = level.ev_spots), so invariants 1 and 2 hold for EV spots by the same algorithm
CREATE TABLE level_hour_ev (
    level_id text NOT NULL REFERENCES level (id),
    hour     timestamptz NOT NULL CHECK (date_trunc('hour', hour) = hour),
    free     int NOT NULL CHECK (free >= 0),
    PRIMARY KEY (level_id, hour)
);

-- the type of the booked spot: 'regular' | 'ev'. NULL while version N may still insert rows (it does not
-- know the column); version N+1 always writes it and reads COALESCE(spot_type, 'regular').
-- NOT NULL comes later in steps (013 NOT VALID, 014 VALIDATE), after the backfill.
ALTER TABLE booking ADD COLUMN spot_type text NULL;
