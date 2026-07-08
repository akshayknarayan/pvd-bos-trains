"""Amtrak Northeast Regional / Acela client, via the unofficial Amtraker v3 API
(https://github.com/piemadd/amtrak). No auth required.

/v3/trains returns a dict keyed by train number, each value a list of active
instances of that train number (usually one, occasionally more e.g. across
midnight). We keep only instances whose route is Northeast Regional or Acela
and whose station list includes both PVD and BOS (i.e. they actually run our
corridor), then record scheduled vs. estimated/actual times at each corridor
station (PVD, RTE, BBY, BOS) that appears in that train's stop list.
"""
import requests

from . import config


def _get(path):
    resp = requests.get(
        f"{config.AMTRAK_API_BASE}{path}",
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return resp.json()


def _service_for_route(route_name):
    if not route_name:
        return None
    for needle, service in config.AMTRAK_ROUTES.items():
        if needle in route_name:
            return service
    return None


def _direction_for_stations(stations):
    codes = [s.get("code") for s in stations]
    try:
        pvd_idx = codes.index("PVD")
        bos_idx = codes.index("BOS")
    except ValueError:
        return None
    if pvd_idx < bos_idx:
        return "northbound"
    if bos_idx < pvd_idx:
        return "southbound"
    return None


def fetch_observations(poll_timestamp):
    """Returns a list of observation dicts ready for db.insert_observations."""
    trains_by_number = _get("/trains")

    observations = []
    for train_instances in trains_by_number.values():
        for train in train_instances:
            service = _service_for_route(train.get("routeName"))
            if service is None:
                continue

            stations = train.get("stations", [])
            codes_present = {s.get("code") for s in stations}
            if not {"PVD", "BOS"} <= codes_present:
                continue  # doesn't run our corridor

            direction = _direction_for_stations(stations)
            train_id = train.get("trainID") or str(train.get("trainNum"))

            for station in stations:
                code = station.get("code")
                if code not in config.AMTRAK_STATION_CODES:
                    continue
                observations.append(
                    {
                        "poll_timestamp": poll_timestamp,
                        "service": service,
                        "train_id": train_id,
                        "route_id": train.get("routeName"),
                        "direction": direction,
                        "station": config.AMTRAK_STATION_NAMES_BY_CODE[code],
                        "scheduled_arrival": station.get("schArr"),
                        "scheduled_departure": station.get("schDep"),
                        "predicted_arrival": station.get("arr"),
                        "predicted_departure": station.get("dep"),
                        "status": station.get("status"),
                    }
                )

    return observations
