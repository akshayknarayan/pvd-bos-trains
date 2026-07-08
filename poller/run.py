import argparse
import datetime
import logging
import time

from . import amtrak, config, db, mbta

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("poller")


def poll_once(conn):
    poll_timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()

    observations = []
    try:
        observations.extend(mbta.fetch_observations(poll_timestamp))
    except Exception:
        log.exception("MBTA fetch failed")

    try:
        observations.extend(amtrak.fetch_observations(poll_timestamp))
    except Exception:
        log.exception("Amtrak fetch failed")

    inserted = db.insert_observations(conn, observations)
    log.info("poll at %s: %d observations (%d new rows)", poll_timestamp, len(observations), inserted)
    return inserted


def main():
    parser = argparse.ArgumentParser(description="Poll MBTA + Amtrak PVD<->BOS train data into SQLite.")
    parser.add_argument(
        "--interval",
        type=int,
        default=0,
        help="Seconds between polls. 0 (default) polls once and exits, for use with cron/systemd timers.",
    )
    args = parser.parse_args()

    conn = db.get_connection()
    db.init_db(conn)

    if args.interval <= 0:
        poll_once(conn)
        return

    log.info("polling every %ds into %s (Ctrl+C to stop)", args.interval, config.DB_PATH)
    while True:
        try:
            poll_once(conn)
        except Exception:
            log.exception("poll failed")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
