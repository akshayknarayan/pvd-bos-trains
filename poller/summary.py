"""Quick human-readable summary of what's in the SQLite database so far.

Usage:
    python3 -m poller.summary
    python3 -m poller.summary --db /path/to/trains.db
"""
import argparse
import datetime
import statistics
import sqlite3

from . import config

STATION_ORDER = ["Providence", "Route 128", "Back Bay", "South Station"]


def _parse(ts):
    if ts is None:
        return None
    return datetime.datetime.fromisoformat(ts)


def _fmt_dt(ts):
    dt = _parse(ts)
    return dt.strftime("%Y-%m-%d %H:%M %Z") if dt else "?"


def _stats_line(label, values):
    if not values:
        return f"  {label:<18} {'n/a':>28}"
    values_sorted = sorted(values)
    mean = statistics.mean(values_sorted)
    median = statistics.median(values_sorted)
    p90 = values_sorted[min(len(values_sorted) - 1, int(len(values_sorted) * 0.9))]
    return (
        f"  {label:<18} n={len(values_sorted):<4} "
        f"mean={mean:+6.1f}m  median={median:+6.1f}m  p90={p90:+6.1f}m  max={max(values_sorted):+6.1f}m"
    )


def overview(conn, db_path):
    total = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    if total == 0:
        print("No observations yet -- run the poller first (python3 -m poller.run).")
        return False

    n_polls, first_poll, last_poll = conn.execute(
        "SELECT COUNT(DISTINCT poll_timestamp), MIN(poll_timestamp), MAX(poll_timestamp) FROM observations"
    ).fetchone()

    print(f"Database: {db_path}")
    print(f"Total observations: {total}  across {n_polls} poll(s)")
    print(f"Coverage: {_fmt_dt(first_poll)} -> {_fmt_dt(last_poll)}")
    print()

    print("By service:")
    for service, n_trains, n_obs in conn.execute(
        """
        SELECT service, COUNT(DISTINCT train_id), COUNT(*)
        FROM observations GROUP BY service ORDER BY service
        """
    ):
        print(f"  {service:<18} {n_trains:>4} distinct trains, {n_obs:>5} observations")
    print()
    return True


def _latest_per_train_station(conn):
    """Most recent observation for each (service, train_id, station), i.e. the
    freshest prediction we have -- closest thing to 'actual' for past trains."""
    return conn.execute(
        """
        SELECT service, train_id, direction, station, scheduled_arrival, predicted_arrival, status
        FROM (
            SELECT *, ROW_NUMBER() OVER (
                PARTITION BY service, train_id, station ORDER BY poll_timestamp DESC
            ) AS rn
            FROM observations
        )
        WHERE rn = 1
        """
    ).fetchall()


def delay_by_station(conn):
    rows = _latest_per_train_station(conn)
    # delay_minutes[station][service] = [minutes late, ...], northbound only
    by_station = {s: {} for s in STATION_ORDER}
    for service, train_id, direction, station, sched, pred, status in rows:
        if direction != "northbound" or station not in by_station:
            continue
        sched_dt, pred_dt = _parse(sched), _parse(pred)
        if sched_dt is None or pred_dt is None:
            continue
        delay_minutes = (pred_dt - sched_dt).total_seconds() / 60
        by_station[station].setdefault(service, []).append(delay_minutes)

    print("Northbound delay by station (latest known prediction vs. scheduled; +minutes = late):")
    for station in STATION_ORDER:
        services = by_station[station]
        if not services:
            continue
        print(f" {station}:")
        for service in sorted(services):
            print(_stats_line(service, services[service]))
    print()


def in_progress(conn):
    """Trains whose most recent poll shows them not yet arrived at the final
    corridor station in their direction of travel -- a live snapshot."""
    rows = _latest_per_train_station(conn)
    by_train = {}
    for service, train_id, direction, station, sched, pred, status in rows:
        by_train.setdefault((service, train_id, direction), {})[station] = (sched, pred, status)

    print("Currently tracked (most recent poll per train, northbound only):")
    any_rows = False
    for (service, train_id, direction), stations in sorted(by_train.items()):
        if direction != "northbound":
            continue
        final = stations.get("South Station")
        if final and final[2] in ("Departed", "Arrived"):
            continue  # already finished its run through the corridor
        sched, pred, status = next(
            (stations[s] for s in reversed(STATION_ORDER) if s in stations), (None, None, None)
        )
        if pred is None:
            continue  # no live prediction yet (e.g. MBTA trip too far in the future) -- nothing to report
        sched_dt, pred_dt = _parse(sched), _parse(pred)
        delay = f"{(pred_dt - sched_dt).total_seconds() / 60:+.0f}m" if sched_dt and pred_dt else "?"
        print(f"  {service:<18} {train_id:<10} status={status or '?':<12} delay={delay}")
        any_rows = True
    if not any_rows:
        print("  (none)")
    print()


def main():
    parser = argparse.ArgumentParser(description="Summarize collected PVD<->BOS train data.")
    parser.add_argument("--db", type=str, default=str(config.DB_PATH), help="Path to the SQLite database.")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    if not overview(conn, args.db):
        return
    delay_by_station(conn)
    in_progress(conn)


if __name__ == "__main__":
    main()
