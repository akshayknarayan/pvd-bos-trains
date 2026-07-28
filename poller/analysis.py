"""Turns raw `observations` rows into the aggregates the dashboard renders.

Two analyses, matching README.md's "Analysis approach":

1. Delay characterization -- distribution of arrival delay by service, by
   corridor station, by time of day, by weekday/weekend.
2. Decision simulation -- for each historical northbound Amtrak trip, would a
   rider have arrived at Boston sooner by switching to the next MBTA train at
   the moment they had to decide?

Everything here works off "settled" observations: the most recent poll for a
(service, train_id, station), kept only if that poll happened at or after the
station's scheduled/predicted time -- i.e. the poller was still watching once
the train was supposed to have arrived, so its last prediction is the closest
thing we have to the actual time. Trips still in progress as of the most
recent poll are excluded rather than counted with a misleadingly small delay.
"""
import datetime
import statistics
from collections import defaultdict

STATION_ORDER = ["Providence", "Route 128", "Back Bay", "South Station"]
SERVICE_LABELS = {
    "mbta_cr": "MBTA Commuter Rail",
    "amtrak_regional": "Northeast Regional",
    "amtrak_acela": "Acela",
}
SERVICE_ORDER = ["mbta_cr", "amtrak_regional", "amtrak_acela"]
ROUTE_TYPE_BY_SERVICE = {"amtrak_regional": "Regional", "amtrak_acela": "Acela"}

DECISION_POINTS_MIN = [15, 30]

# A rider who'd have to wait longer than this for "the next MBTA train" isn't
# really facing a switching decision -- service has effectively ended for the
# day. Drop those cases rather than let a multi-hour wait (and the resulting
# multi-hour "savings") dominate the simulation.
MAX_WAIT_MINUTES = 90

TIME_BUCKETS = [
    ("Early AM (12-6a)", 0, 6),
    ("AM peak (6-9a)", 6, 9),
    ("Midday (9a-3p)", 9, 15),
    ("PM peak (3-7p)", 15, 19),
    ("Evening (7p-12a)", 19, 24),
]

DELAY_BUCKETS = [
    ("On time (<5m late)", None, 5),
    ("5-15m late", 5, 15),
    ("15-30m late", 15, 30),
    ("30m+ late", 30, None),
]


def _parse(ts):
    if ts is None:
        return None
    return datetime.datetime.fromisoformat(ts)


def _minutes(later, earlier):
    if later is None or earlier is None:
        return None
    return (later - earlier).total_seconds() / 60.0


def _time_bucket(dt):
    for label, lo, hi in TIME_BUCKETS:
        if lo <= dt.hour < hi:
            return label
    return TIME_BUCKETS[0][0]


def _delay_bucket(delay_minutes):
    for label, lo, hi in DELAY_BUCKETS:
        if (lo is None or delay_minutes >= lo) and (hi is None or delay_minutes < hi):
            return label
    return DELAY_BUCKETS[-1][0]


class Obs:
    __slots__ = (
        "poll_ts", "service", "train_id", "direction", "station",
        "sched_arr", "sched_dep", "pred_arr", "pred_dep", "status",
    )

    def __init__(self, row):
        (poll_ts, service, train_id, direction, station,
         sched_arr, sched_dep, pred_arr, pred_dep, status) = row
        self.poll_ts = _parse(poll_ts)
        self.service = service
        self.train_id = train_id
        self.direction = direction
        self.station = station
        self.sched_arr = _parse(sched_arr)
        self.sched_dep = _parse(sched_dep)
        self.pred_arr = _parse(pred_arr)
        self.pred_dep = _parse(pred_dep)
        self.status = status


def load_trips(conn):
    """trips[(service, train_id, service_date)][station] = [Obs, ...], sorted
    by poll_ts.

    `train_id` alone is not a unique trip key: MBTA's V3 API trip_ids are
    recurring schedule-pattern ids that show up again on every date the
    pattern runs (Amtrak's happen to embed the day-of-month and so are
    unique in practice, at least within a single month of data). `service_date`
    disambiguates by clustering each (service, train_id)'s rows around the
    calendar date(s) it actually departed Providence -- the trip's origin --
    then assigning every other station's rows to the closest such date. This
    keeps a single late-night trip (Providence 23:5x, Boston past midnight)
    grouped as one trip rather than split, or merged with the next day's
    identically-numbered occurrence.
    """
    rows = conn.execute(
        """
        SELECT poll_timestamp, service, train_id, direction, station,
               scheduled_arrival, scheduled_departure, predicted_arrival,
               predicted_departure, status
        FROM observations
        WHERE direction = 'northbound'
        ORDER BY poll_timestamp
        """
    ).fetchall()

    raw = defaultdict(lambda: defaultdict(list))
    for row in rows:
        obs = Obs(row)
        raw[(obs.service, obs.train_id)][obs.station].append(obs)

    trips = defaultdict(lambda: defaultdict(list))
    for (service, train_id), stations in raw.items():
        pvd_rows = stations.get("Providence", [])
        occurrence_dates = sorted({
            (o.sched_dep or o.pred_dep).date()
            for o in pvd_rows if (o.sched_dep or o.pred_dep) is not None
        })
        if not occurrence_dates:
            continue  # no Providence departure info at all -- can't date this trip

        for station, obs_list in stations.items():
            for obs in obs_list:
                row_dt = obs.sched_arr or obs.sched_dep or obs.pred_arr or obs.pred_dep
                if row_dt is None:
                    continue
                row_date = row_dt.date()
                if row_date in occurrence_dates:
                    match = row_date
                elif (row_date - datetime.timedelta(days=1)) in occurrence_dates:
                    match = row_date - datetime.timedelta(days=1)  # crossed midnight
                else:
                    continue  # can't confidently associate with a known departure
                trips[(service, train_id, match)][station].append(obs)

    for stations in trips.values():
        for obs_list in stations.values():
            obs_list.sort(key=lambda o: o.poll_ts)

    return trips


def _settled_arrival(obs_list):
    """Returns (scheduled_arrival, actual_arrival), or (None, None) if we
    can't be confident the trip had finished.

    "Finished" means the poller kept polling this station at/after the time
    the train was expected there (the last poll overall, regardless of
    whether it carried a live prediction). The *estimate* of the actual
    arrival, though, comes from the last poll that still had a non-null
    predicted_arrival: some feeds (MBTA in particular) stop returning a
    prediction for a stop once the train has essentially reached it, so the
    literal last row is often schedule-only and would understate delay as 0.
    """
    if not obs_list:
        return None, None
    last = obs_list[-1]
    expected = last.sched_arr or last.pred_arr
    if expected is None or last.poll_ts < expected:
        return None, None
    last_live = next((o for o in reversed(obs_list) if o.pred_arr is not None), None)
    actual = last_live.pred_arr if last_live is not None else expected
    sched = last.sched_arr or (last_live.sched_arr if last_live is not None else None)
    return sched, actual


def _obs_before(obs_list, cutoff):
    """Latest Obs with poll_ts <= cutoff, or None."""
    chosen = None
    for obs in obs_list:
        if obs.poll_ts <= cutoff:
            chosen = obs
        else:
            break
    return chosen


def delay_characterization(trips):
    """Per-service delay stats at each corridor station, plus breakdowns by
    time-of-day and weekday/weekend, all measured at South Station (the
    destination), northbound only."""
    by_station = {s: defaultdict(list) for s in STATION_ORDER}
    by_time_bucket = defaultdict(lambda: defaultdict(list))
    by_daytype = defaultdict(lambda: defaultdict(list))

    for (service, train_id, service_date), stations in trips.items():
        dep_obs = stations.get("Providence")
        dep_time = None
        if dep_obs:
            first_dep = dep_obs[0]
            dep_time = first_dep.sched_dep or first_dep.pred_dep

        for station in STATION_ORDER:
            sched, actual = _settled_arrival(stations.get(station, []))
            delay = _minutes(actual, sched)
            if delay is None:
                continue
            by_station[station][service].append(delay)

            if station == "South Station" and dep_time is not None:
                by_time_bucket[_time_bucket(dep_time)][service].append(delay)
                is_weekend = dep_time.weekday() >= 5
                by_daytype["Weekend" if is_weekend else "Weekday"][service].append(delay)

    def stats(values):
        if not values:
            return None
        values = sorted(values)
        n = len(values)
        return {
            "n": n,
            "mean": round(statistics.mean(values), 1),
            "median": round(statistics.median(values), 1),
            "p10": round(values[max(0, int(n * 0.10))], 1),
            "p90": round(values[min(n - 1, int(n * 0.90))], 1),
            "max": round(max(values), 1),
        }

    return {
        "by_station": {
            station: {
                service: stats(values)
                for service, values in services.items()
                if stats(values)
            }
            for station, services in by_station.items()
        },
        "by_time_bucket": {
            label: {service: stats(vals) for service, vals in services.items() if stats(vals)}
            for label, services in by_time_bucket.items()
        },
        "by_daytype": {
            label: {service: stats(vals) for service, vals in services.items() if stats(vals)}
            for label, services in by_daytype.items()
        },
    }


def _mbta_departures_by_date(trips):
    """date -> sorted list of (departure_time, train_id) for every MBTA
    northbound trip with a known Providence departure time."""
    by_date = defaultdict(list)
    for (service, train_id, service_date), stations in trips.items():
        if service != "mbta_cr":
            continue
        pvd = stations.get("Providence")
        if not pvd:
            continue
        dep_time = pvd[0].sched_dep or pvd[0].pred_dep
        if dep_time is None:
            continue
        by_date[service_date].append((dep_time, train_id))
    for date in by_date:
        by_date[date].sort()
    return by_date


def _next_mbta_after(mbta_by_date, service_date, cutoff):
    candidates = mbta_by_date.get(service_date, [])
    for dep_time, train_id in candidates:
        if dep_time > cutoff:
            return service_date, dep_time, train_id
    # Fall through to the next calendar day's first departure (late-night decision points).
    next_day = service_date + datetime.timedelta(days=1)
    candidates = mbta_by_date.get(next_day, [])
    if candidates:
        dep_time, train_id = candidates[0]
        return next_day, dep_time, train_id
    return None, None, None


def decision_simulation(trips):
    mbta_by_date = _mbta_departures_by_date(trips)
    # (train_id, service_date) -> settled South Station arrival.
    mbta_arrival = {}
    for (service, train_id, service_date), stations in trips.items():
        if service != "mbta_cr":
            continue
        sched, actual = _settled_arrival(stations.get("South Station", []))
        if actual is not None:
            mbta_arrival[(train_id, service_date)] = (sched, actual)

    cases = {m: [] for m in DECISION_POINTS_MIN}

    for (service, train_id, service_date), stations in trips.items():
        if service not in ROUTE_TYPE_BY_SERVICE:
            continue
        pvd = stations.get("Providence")
        if not pvd:
            continue
        sched_dep = pvd[0].sched_dep
        if sched_dep is None:
            continue
        sched_arr_bos, actual_arr_bos = _settled_arrival(stations.get("South Station", []))
        if actual_arr_bos is None:
            continue

        route_type = ROUTE_TYPE_BY_SERVICE[service]

        for m in DECISION_POINTS_MIN:
            decision_time = sched_dep - datetime.timedelta(minutes=m)
            at_decision = _obs_before(pvd, decision_time)
            if at_decision is None:
                continue  # no visibility this far ahead of departure -- can't simulate the decision
            predicted_dep = at_decision.pred_dep or at_decision.sched_dep or sched_dep
            known_delay = _minutes(predicted_dep, sched_dep)
            if known_delay is None:
                continue

            mbta_date, mbta_dep_time, mbta_train_id = _next_mbta_after(mbta_by_date, service_date, decision_time)
            key = (mbta_train_id, mbta_date)
            if mbta_dep_time is None or key not in mbta_arrival:
                continue
            _, mbta_actual_arr = mbta_arrival[key]

            wait = _minutes(mbta_dep_time, decision_time)
            if wait > MAX_WAIT_MINUTES:
                continue

            savings = _minutes(actual_arr_bos, mbta_actual_arr)  # + means MBTA arrived first

            cases[m].append({
                "route_type": route_type,
                "known_delay": round(known_delay, 1),
                "savings": round(savings, 1),
                "wait": round(wait, 1),
                "bucket": _delay_bucket(known_delay),
                "date": service_date.isoformat(),
                "train_id": train_id,
            })

    return cases


def summarize_decision_cases(cases_for_m):
    """cases_for_m: list of case dicts for one decision-point variant.
    Returns per-route-type overall stats and per-(route_type, bucket) stats."""

    def agg(items):
        if not items:
            return None
        savings = [c["savings"] for c in items]
        wins = sum(1 for s in savings if s > 0)
        return {
            "n": len(items),
            "pct_mbta_wins": round(100 * wins / len(items), 1),
            "median_savings": round(statistics.median(savings), 1),
            "median_wait": round(statistics.median([c["wait"] for c in items]), 1),
        }

    by_route = defaultdict(list)
    by_route_bucket = defaultdict(list)
    for c in cases_for_m:
        by_route[c["route_type"]].append(c)
        by_route_bucket[(c["route_type"], c["bucket"])].append(c)

    return {
        "overall": {rt: agg(items) for rt, items in by_route.items()},
        "by_bucket": {
            rt: {
                label: agg(by_route_bucket.get((rt, label), []))
                for label, _, _ in DELAY_BUCKETS
            }
            for rt in by_route
        },
    }


def build_dataset(conn):
    trips = load_trips(conn)

    n_polls, first_poll, last_poll = conn.execute(
        "SELECT COUNT(DISTINCT poll_timestamp), MIN(poll_timestamp), MAX(poll_timestamp) FROM observations"
    ).fetchone()
    n_days = conn.execute(
        "SELECT COUNT(DISTINCT substr(poll_timestamp, 1, 10)) FROM observations"
    ).fetchone()[0]

    cases = decision_simulation(trips)

    return {
        "generated_at": None,  # filled in by the caller (Date.now() unavailable here)
        "coverage": {
            "first_poll": first_poll,
            "last_poll": last_poll,
            "n_polls": n_polls,
            "n_days": n_days,
        },
        "service_labels": SERVICE_LABELS,
        "service_order": SERVICE_ORDER,
        "station_order": STATION_ORDER,
        "delay": delay_characterization(trips),
        "decision": {
            str(m): {
                "cases": cases[m],
                "summary": summarize_decision_cases(cases[m]),
            }
            for m in DECISION_POINTS_MIN
        },
        "decision_points": DECISION_POINTS_MIN,
        "delay_buckets": [label for label, _, _ in DELAY_BUCKETS],
    }
