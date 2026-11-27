-- The test garage dpc-race (5 spots, migration 903) back to empty: its requests, entries and effects, occupied = 0,
-- and no tariff. Fixture of experiments only (experiments/run.sh): no API resets a garage, because only entries and
-- exits change its occupancy; the unsafe mode of O1.4 breaks occupied = inside on purpose and only this can undo it.
DELETE FROM effect WHERE request_id IN (SELECT id FROM entry_request WHERE garage_id = 'dpc-race');
DELETE FROM entry WHERE garage_id = 'dpc-race';
DELETE FROM entry_request WHERE garage_id = 'dpc-race';
UPDATE garage_state SET occupied = 0 WHERE garage_id = 'dpc-race';
DELETE FROM tariff_history WHERE garage_id = 'dpc-race';
DELETE FROM fence WHERE resource = 'tariff/dpc-race';
DELETE FROM tariff WHERE garage_id = 'dpc-race';
