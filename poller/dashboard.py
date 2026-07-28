"""Generate a static, self-contained HTML dashboard summarizing collected
PVD<->BOS train data: delay characterization plus the Amtrak-vs-MBTA
decision simulation described in README.md.

Usage:
    python3 -m poller.dashboard
    python3 -m poller.dashboard --db /path/to/trains.db --out dashboard.html
"""
import argparse
import datetime
import json
import sqlite3
from pathlib import Path

from . import config
from .analysis import build_dataset

TEMPLATE_PATH = Path(__file__).resolve().parent / "dashboard_template.html"


def render(conn):
    data = build_dataset(conn)
    data["generated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

    payload = json.dumps(data).replace("</", "<\\/")
    template = TEMPLATE_PATH.read_text()
    return template.replace("__DATA_JSON__", payload)


def main():
    parser = argparse.ArgumentParser(description="Generate the PVD<->BOS delay dashboard.")
    parser.add_argument("--db", type=str, default=str(config.DB_PATH), help="Path to the SQLite database.")
    parser.add_argument("--out", type=str, default="dashboard.html", help="Output HTML file path.")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    total = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    if total == 0:
        print("No observations yet -- run the poller first (python3 -m poller.run).")
        return

    html = render(conn)
    out_path = Path(args.out)
    out_path.write_text(html)
    print(f"Wrote {out_path} ({len(html) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
