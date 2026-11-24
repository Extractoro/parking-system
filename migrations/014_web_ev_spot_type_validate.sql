-- Web lab 6 (O6.1), step 4b: check the existing rows against booking_spot_type_not_null (013).
-- VALIDATE CONSTRAINT takes SHARE UPDATE EXCLUSIVE: bookings are inserted and changed meanwhile.
-- Fails if a NULL is left (the backfill was not finished) - then run the backfill again and repeat.
-- Owner: Web.
ALTER TABLE booking VALIDATE CONSTRAINT booking_spot_type_not_null;
