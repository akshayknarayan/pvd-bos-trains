import sqlite3

from . import config


def get_connection():
    conn = sqlite3.connect(config.DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn):
    with open(config.SCHEMA_PATH) as f:
        conn.executescript(f.read())
    conn.commit()


def insert_observations(conn, observations):
    """observations: iterable of dicts matching the `observations` table columns
    (minus `id`). Duplicate (service, train_id, station, poll_timestamp) rows
    are silently ignored so re-running a poll is safe.
    """
    rows = [
        (
            obs["poll_timestamp"],
            obs["service"],
            obs["train_id"],
            obs.get("route_id"),
            obs.get("direction"),
            obs["station"],
            obs.get("scheduled_arrival"),
            obs.get("scheduled_departure"),
            obs.get("predicted_arrival"),
            obs.get("predicted_departure"),
            obs.get("status"),
        )
        for obs in observations
    ]
    conn.executemany(
        """
        INSERT OR IGNORE INTO observations (
            poll_timestamp, service, train_id, route_id, direction, station,
            scheduled_arrival, scheduled_departure,
            predicted_arrival, predicted_departure, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return len(rows)
