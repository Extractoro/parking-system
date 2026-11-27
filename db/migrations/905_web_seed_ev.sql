-- Demo data of C09 (9xx), Web lab 6 (O6.1), step 5: six spots with a charger on mall-1, in addition to its
-- 40 regular spots. Applied after the constraints (013-015); the flag ev-booking is turned on only after the
-- SQL check that no booking has spot_type NULL (README Web lab 6). Until the flag is on, nobody can book them.
-- Owner: Web.
UPDATE level SET ev_spots = 6 WHERE id = 'mall-1';
