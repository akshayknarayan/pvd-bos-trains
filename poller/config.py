import os
from pathlib import Path

DB_PATH = Path(os.environ.get("PVD_BOS_DB", Path(__file__).resolve().parent.parent / "trains.db"))
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# --- MBTA (Providence/Stoughton Line) ---
MBTA_API_BASE = "https://api-v3.mbta.com"
MBTA_API_KEY = os.environ.get("MBTA_API_KEY")  # optional; raises rate limit from 20/min to 1000/min
MBTA_ROUTE_ID = "CR-Providence"

# Corridor stops we care about, PVD -> BOS order. Also used to infer direction:
# a trip whose stop sequence index increases through this list is northbound.
MBTA_STOPS = [
    ("place-NEC-1851", "Providence"),
    ("place-NEC-2173", "Route 128"),
    ("place-bbsta", "Back Bay"),
    ("place-sstat", "South Station"),
]
MBTA_STOP_IDS = [stop_id for stop_id, _ in MBTA_STOPS]

# --- Amtrak (Amtraker v3, unofficial) ---
AMTRAK_API_BASE = "https://api-v3.amtraker.com/v3"

# Corridor stations we care about, PVD -> BOS order. Names match MBTA_STOPS
# names above so the two services can be grouped/joined by station name.
AMTRAK_STATIONS = [
    ("PVD", "Providence"),
    ("RTE", "Route 128"),
    ("BBY", "Back Bay"),
    ("BOS", "South Station"),
]
AMTRAK_STATION_NAMES_BY_CODE = dict(AMTRAK_STATIONS)
AMTRAK_STATION_CODES = {code for code, _ in AMTRAK_STATIONS}

# Amtraker routeName values we care about (case-sensitive substring match).
AMTRAK_ROUTES = {
    "Northeast Regional": "amtrak_regional",
    "Acela": "amtrak_acela",
}

HTTP_TIMEOUT_SECONDS = 15
