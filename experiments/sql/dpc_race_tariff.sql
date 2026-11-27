-- O6.3 without protection: a tariff of the test garage dpc-race, so the coordinators write it with FENCING=off
-- (decision PC-30). No API creates a tariff: the catalog of garages belongs to the seed data. Removed by dpc_race.sql.
INSERT INTO tariff (garage_id, minor_per_hour) VALUES ('dpc-race', 2750)
ON CONFLICT (garage_id) DO UPDATE SET minor_per_hour = 2750, generation = 0, owner = NULL;
