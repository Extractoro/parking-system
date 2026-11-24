-- Web lab 6 (O6.1), step 4a: spot_type must be set - for NEW rows at once, for the old ones after 014.
-- Applied after the backfill (scripts/backfill_spot_type.py), when every writer is version N+1.
-- Owner: Web.

-- Version N (tag web-lr5) inserts bookings without the column. With this default its new rows get
-- 'regular' (the only type it knows) instead of breaking the constraint below, so version N can still be
-- started on this schema (the rollback boundary, README Web lab 6). N+1 always writes the value itself.
ALTER TABLE booking ALTER COLUMN spot_type SET DEFAULT 'regular';

-- NOT VALID: checked for every INSERT / UPDATE from now on, existing rows are not scanned here
-- (no long lock of the whole table); VALIDATE CONSTRAINT in 014 checks them.
ALTER TABLE booking ADD CONSTRAINT booking_spot_type_not_null CHECK (spot_type IS NOT NULL) NOT VALID;
