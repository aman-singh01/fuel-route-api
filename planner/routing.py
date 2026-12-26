"""Driving routes: one request to OSRM, or to Valhalla if OSRM fails."""
import json
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import caches

from .errors import NoFeasiblePlan, UpstreamError
from .geo import haversine_miles
from .http import session

METERS_PER_MILE = 1609.344
VALHALLA_NO_PATH = 442


class ServerFailed(Exception):
    pass


@dataclass(frozen=True)
class Route:
    points: np.ndarray  # (n, 2) latitude, longitude
    miles_at: np.ndarray  # driving miles from the start at each point
    miles: float
    hours: float


def decode_polyline(encoded, precision=5):
    """Decode Google's polyline format."""
    values, value, shift = [], 0, 0
    for char in encoded:
        chunk = ord(char) - 63
        value |= (chunk & 0x1F) << shift
        shift += 5
        if chunk < 0x20:
            values.append(~(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    return np.array(values, dtype=float).reshape(-1, 2).cumsum(axis=0) / 10**precision


def _get(url, params):
    try:
        data = session.get(url, params=params, timeout=settings.HTTP_TIMEOUT_SECONDS).json()
    except (requests.RequestException, ValueError) as exc:
        raise ServerFailed from exc
    if not isinstance(data, dict):
        raise ServerFailed
    return data


def _ask_osrm(start, finish):
    path = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in (start, finish))
    data = _get(
        f"{settings.OSRM_URL}/route/v1/driving/{path}",
        {"overview": "full", "geometries": "polyline"},
    )
    if data.get("code") == "NoRoute":
        return None
    if data.get("code") != "Ok":
        raise ServerFailed
    route = data["routes"][0]
    return (
        decode_polyline(route["geometry"]),
        route["distance"] / METERS_PER_MILE,
        route["duration"] / 3600,
    )


def _ask_valhalla(start, finish):
    query = {
        "locations": [{"lat": lat, "lon": lng} for lat, lng in (start, finish)],
        "costing": "auto",
        "directions_type": "none",
        "units": "miles",
    }
    # No spaces: they would be sent as "+", which Valhalla does not decode.
    query = json.dumps(query, separators=(",", ":"))
    data = _get(f"{settings.VALHALLA_URL}/route", {"json": query})
    if data.get("error_code") == VALHALLA_NO_PATH:
        return None
    if "trip" not in data:
        raise ServerFailed
    leg = data["trip"]["legs"][0]
    return (
        decode_polyline(leg["shape"], precision=6),
        leg["summary"]["length"],
        leg["summary"]["time"] / 3600,
    )


def fetch_route(start, finish):
    """Return (route, external requests made)."""
    cache = caches["external"]
    key = "route:" + ":".join(f"{v:.5f}" for v in (*start, *finish))
    if (route := cache.get(key)) is not None:
        return route, 0

    for calls, ask in enumerate((_ask_osrm, _ask_valhalla), 1):
        try:
            answer = ask(start, finish)
            break
        except ServerFailed:
            continue
    else:
        raise UpstreamError("The routing services are unavailable. Please try again shortly.")
    if answer is None:
        raise NoFeasiblePlan("There is no driving route between these locations.")

    points, miles, hours = answer
    steps = haversine_miles(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])
    miles_at = np.concatenate(([0.0], np.cumsum(steps)))
    if miles_at[-1] > 0:
        miles_at *= miles / miles_at[-1]
    route = Route(points, miles_at, miles, hours)
    cache.set(key, route)
    return route, calls
