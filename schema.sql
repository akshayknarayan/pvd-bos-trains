-- One row per (service, train, station) per poll. Append-only: every poll
-- gets its own rows, so we can see how predictions evolved over time, not
-- just the final actual arrival.
CREATE TABLE IF NOT EXISTS observations (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_timestamp        TEXT NOT NULL,  -- ISO8601 UTC, when this snapshot was taken
    service               TEXT NOT NULL,  -- 'mbta_cr' | 'amtrak_regional' | 'amtrak_acela'
    train_id              TEXT NOT NULL,  -- MBTA trip_id or Amtrak trainID
    route_id              TEXT,
    direction             TEXT,           -- 'northbound' | 'southbound'
    station               TEXT NOT NULL,  -- MBTA stop_id or Amtrak station code
    scheduled_arrival     TEXT,
    scheduled_departure   TEXT,
    predicted_arrival     TEXT,           -- MBTA prediction / Amtrak estimate-or-actual
    predicted_departure   TEXT,
    status                TEXT,           -- free-text status field from the source API
    UNIQUE(service, train_id, station, poll_timestamp)
);

CREATE INDEX IF NOT EXISTS idx_obs_service_train ON observations(service, train_id);
CREATE INDEX IF NOT EXISTS idx_obs_poll_time ON observations(poll_timestamp);
CREATE INDEX IF NOT EXISTS idx_obs_station ON observations(station);
