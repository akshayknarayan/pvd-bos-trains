# PVD ↔ BOS Train Monitor

## Goal

Monitor schedules and real-time delays for trains between Providence, RI (PVD)
and Boston, MA (BOS / South Station), across the three services that run this
corridor:

1. **MBTA Commuter Rail — Providence/Stoughton Line**
2. **Amtrak Northeast Regional**
3. **Amtrak Acela**

The driving question: **when a northbound Amtrak train (Regional or Acela) is
running late, would a traveler have been better off catching an earlier MBTA
Commuter Rail train instead?** The project should produce enough historical
+ real-time data to answer that decision question quantitatively, and
eventually to answer it live ("right now, should I wait for my Acela or hop
the MBTA train that's boarding?").

## Corridor scope

- Primary station pair: **Providence Station (PVD)** → **Boston South
  Station (BOS)**.
- Northbound direction is the focus (PVD → BOS), since that's the direction
  named in the question, but the collector should capture both directions —
  southbound delay patterns are useful context and cost nothing extra to
  store.
- Intermediate stops (e.g. Route 128, Back Bay) are worth recording when
  available since they give an earlier read on whether a train is running
  late before it reaches Boston.

## Data sources

| Service | Source | Notes |
|---|---|---|
| MBTA Commuter Rail | [MBTA V3 API](https://www.mbta.com/developers/v3-api) (`/predictions`, `/schedules`, `/trips`, `/vehicles`) | Official, free. JSON:API format. 20 req/min without a key, 1,000 req/min with a free registered key. Also exposes a GTFS-Realtime feed (TripUpdates/VehiclePositions/Alerts) if we'd rather poll protobuf directly. |
| Amtrak (Northeast Regional & Acela) | [Amtraker v3 API](https://github.com/piemadd/amtrak) (`https://api-v3.amtraker.com/v3/trains`, `/v3/stations`) | Unofficial, free, no auth. Community-maintained, derived from Amtrak's own tracking data. Returns per-train station-by-station scheduled vs. estimated/actual arrival & departure times, which is exactly the delay signal we need. |
| Amtrak (fallback/cross-check) | [TransitDocs](https://asm.transitdocs.com/) or [RailRat](https://railrat.net/) | Backups in case Amtraker has an outage or gets deprecated; useful for spot-checking data quality. |

No scraping of Amtrak.com itself is planned — the unofficial APIs above already
expose structured JSON.

## Data to collect

For every relevant train, at every poll, record:

- `service` (MBTA / Northeast Regional / Acela), `train_id`/`trip_id`, `route_id`
- `direction` (northbound/southbound)
- Per-station: `scheduled_arrival`, `scheduled_departure`, `predicted_or_estimated_arrival`,
  `predicted_or_estimated_departure`, `actual_arrival`/`actual_departure` (once observed),
  `delay_minutes` (derived)
- `status` / free-text status field (e.g. MBTA's `boarding_status`, Amtrak's train status string)
- `poll_timestamp` (when this snapshot was taken — needed because predictions
  change over time and we want to know how far in advance a delay was
  knowable)

Storing every poll (not just final actuals) matters for the analysis: we need
to know what delay information was *available at decision time*, not just
what the delay turned out to be in hindsight.

## Collection approach

- A lightweight poller (Python) hits MBTA V3 `/predictions` + `/schedules`
  for the Providence Line, and Amtraker `/v3/trains` filtered to Regional/Acela
  trains touching PVD and BOS, on a fixed interval (e.g. every 1–2 minutes
  during service hours).
- Append-only writes to a local **SQLite** database (simple, zero-ops, good
  enough for this scale and easy to query with SQL/pandas later).
- Idempotent upserts keyed on `(service, train_id, station, poll_timestamp)`
  so the poller can be safely restarted.
- Run via cron / a simple scheduler; no need for a persistent server.

## Analysis approach

1. **Delay characterization**: for each service/route, distribution of
   `actual_arrival - scheduled_arrival` at Boston (South Station), by time of
   day / day of week.
2. **Decision simulation**: for each historical Amtrak northbound trip,
   reconstruct what was knowable at a plausible decision point (e.g. the
   moment a rider is standing at Providence Station deciding which train to
   board, or the moment their booked Amtrak train's predicted delay first
   appears). Compare:
   - **Actual arrival time at Boston via the booked Amtrak train** (using its
     real-time predicted/actual arrival at that decision point), vs.
   - **Arrival time at Boston via the next MBTA Commuter Rail departure**
     from Providence after that decision point (using *its* typical/actual
     delay).
3. **Decision rule**: derive a simple rule of thumb, e.g. "if your Amtrak
   train is already predicted N+ minutes late and an MBTA train departs
   within M minutes, switching saves time in X% of historical cases."
4. Break results out separately for Acela vs. Northeast Regional, since their
   delay profiles likely differ (Acela is often prioritized/faster when
   on time, but may have different disruption patterns).

## Tech stack (proposed)

- Python 3 for the poller and analysis (`requests`/`httpx`, `sqlite3`, `polars` for analysis, `plotnine` for charts)
- SQLite for storage
- Cron (or `systemd` timer) for scheduling the poller
- Jupyter notebook or plain scripts for the delay analysis once enough data has accumulated

## Open questions / assumptions

- How much historical data is "enough"? Recommend collecting for at least a
  few weeks to get a reasonable sample across weekday/weekend and seasonal
  effects.
- Need to confirm exact MBTA `stop_id`s for Providence Station and South
  Station on the Providence/Stoughton Line, and the Amtraker `station id`
  for Providence Station (`PVD`) and Boston South Station (`BOS`).
- Decision-point definition (how far before departure a rider is assumed to
  be deciding) is a modeling choice that affects results — worth stating
  explicitly and maybe testing a couple of variants (e.g. 15 min vs. 30 min
  before scheduled Amtrak departure).

## Dashboard

`python3 -m poller.dashboard` reads `trains.db` and writes a self-contained
`dashboard.html` (embedded data, no external dependencies, no server needed
-- just open it in a browser). It covers both parts of the analysis
approach above: delay characterization (by service, corridor station, time
of day, weekday/weekend) and the Amtrak-vs-MBTA decision simulation, with a
toggle between the 15-minute and 30-minute decision-point variants. Re-run
it any time to refresh against the latest data; `poller/analysis.py` has the
underlying aggregation logic and `poller/dashboard_template.html` the
charts.

## Next steps

1. Register an MBTA API key (optional but recommended for higher rate limits).
2. ~~Write the poller script and confirm it can pull live data for both MBTA
   and Amtrak for the PVD↔BOS segment.~~ Done.
3. ~~Set up SQLite schema and get the poller running on a schedule.~~ Done.
4. ~~Let data accumulate; build the delay-analysis notebook once a few weeks
   of data exist.~~ Done -- see Dashboard above, covering ~3 weeks of data
   (with gaps) as of this writing.
5. Keep the poller running to fill in gaps and extend coverage across more
   weeks/seasons; revisit the decision-point definition (currently 15 vs.
   30 min before scheduled Amtrak departure) once there's enough data to
   test finer-grained variants.
