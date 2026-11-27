-- Web lab 6 (O6.1), step 4c: only the known spot types. Every row is 'regular' after the backfill.
-- Owner: Web.
ALTER TABLE booking ADD CONSTRAINT booking_spot_type_check CHECK (spot_type IN ('regular', 'ev'));
