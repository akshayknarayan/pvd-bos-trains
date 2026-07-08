"""MBTA Commuter Rail (Providence/Stoughton Line) client.

Merges the static `schedules` endpoint (scheduled times) with the realtime
`predictions` endpoint (predicted times + status), keyed by (trip_id, stop_id).

direction_id on this route: 0 = Outbound (toward Stoughton/Wickford Jct,
i.e. southbound), 1 = Inbound (toward South Station, i.e. northbound).
"""
import datetime

import requests

from . import config

_DIRECTION_BY_ID = {0: "southbound", 1: "northbound"}


def _headers():
    headers = {"Accept": "application/vnd.api+json"}
    if config.MBTA_API_KEY:
        headers["x-api-key"] = config.MBTA_API_KEY
    return headers


def _get(path, params):
    resp = requests.get(
        f"{config.MBTA_API_BASE}{path}",
        params=params,
        headers=_headers(),
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    body = resp.json()
    stop_names = {
        item["id"]: item["attributes"]["name"]
        for item in body.get("included", [])
        if item["type"] == "stop"
    }
    return body.get("data", []), stop_names


def _fetch_schedules():
    today = datetime.date.today().isoformat()
    data, stop_names = _get(
        "/schedules",
        {
            "filter[route]": config.MBTA_ROUTE_ID,
            "filter[stop]": ",".join(config.MBTA_STOP_IDS),
            "filter[date]": today,
            "include": "stop",
        },
    )
    by_key = {}
    for item in data:
        trip_id = item["relationships"]["trip"]["data"]["id"]
        stop_id = item["relationships"]["stop"]["data"]["id"]
        by_key[(trip_id, stop_id)] = item["attributes"]
    return by_key, stop_names


def _fetch_predictions():
    data, stop_names = _get(
        "/predictions",
        {
            "filter[route]": config.MBTA_ROUTE_ID,
            "filter[stop]": ",".join(config.MBTA_STOP_IDS),
            "include": "stop",
        },
    )
    by_key = {}
    for item in data:
        trip_rel = item["relationships"]["trip"]["data"]
        stop_rel = item["relationships"]["stop"]["data"]
        if trip_rel is None or stop_rel is None:
            continue
        by_key[(trip_rel["id"], stop_rel["id"])] = item["attributes"]
    return by_key, stop_names


def fetch_observations(poll_timestamp):
    """Returns a list of observation dicts ready for db.insert_observations.

    `station` is recorded as the human-readable station name (e.g. "Back Bay")
    rather than the raw child stop_id, since the same physical station has a
    different stop_id per platform/track -- using the name keeps all trains
    through a given station groupable regardless of which track they used.
    """
    schedules, sched_stop_names = _fetch_schedules()
    predictions, pred_stop_names = _fetch_predictions()
    stop_names = {**sched_stop_names, **pred_stop_names}

    def station_name(stop_id):
        return stop_names.get(stop_id, stop_id)

    observations = []
    for (trip_id, stop_id), sched_attrs in schedules.items():
        pred_attrs = predictions.get((trip_id, stop_id), {})
        direction_id = sched_attrs.get("direction_id")
        observations.append(
            {
                "poll_timestamp": poll_timestamp,
                "service": "mbta_cr",
                "train_id": trip_id,
                "route_id": config.MBTA_ROUTE_ID,
                "direction": _DIRECTION_BY_ID.get(direction_id),
                "station": station_name(stop_id),
                "scheduled_arrival": sched_attrs.get("arrival_time"),
                "scheduled_departure": sched_attrs.get("departure_time"),
                "predicted_arrival": pred_attrs.get("arrival_time"),
                "predicted_departure": pred_attrs.get("departure_time"),
                "status": pred_attrs.get("status"),
            }
        )

    # Predictions with no matching static schedule (e.g. added/rerouted trips)
    # still carry useful realtime data on their own.
    for (trip_id, stop_id), pred_attrs in predictions.items():
        if (trip_id, stop_id) in schedules:
            continue
        direction_id = pred_attrs.get("direction_id")
        observations.append(
            {
                "poll_timestamp": poll_timestamp,
                "service": "mbta_cr",
                "train_id": trip_id,
                "route_id": config.MBTA_ROUTE_ID,
                "direction": _DIRECTION_BY_ID.get(direction_id),
                "station": station_name(stop_id),
                "scheduled_arrival": None,
                "scheduled_departure": None,
                "predicted_arrival": pred_attrs.get("arrival_time"),
                "predicted_departure": pred_attrs.get("departure_time"),
                "status": pred_attrs.get("status"),
            }
        )

    return observations
