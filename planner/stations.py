"""Fuel stations, held in memory, and the search for those along a route."""
import csv
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path

import numpy as np

from .geo import haversine_miles, unit_vectors

STATIONS = Path(__file__).parent / "data" / "stations.csv"
SAMPLE_MILES = 1.0


@dataclass(frozen=True)
class Station:
    id: int | None
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lng: float
    # How precisely it could be placed: "station", "exit" or "town". An "estimate"
    # stands in for a real station where the price list has none.
    located: str


@dataclass(frozen=True)
class RouteStation:
    station: Station
    route_mile: float
    miles_off_route: float


@lru_cache(maxsize=1)
def all_stations():
    with open(STATIONS, encoding="utf-8", newline="") as f:
        stations = [
            Station(int(r["id"]), r["name"], r["address"], r["city"], r["state"],
                    float(r["price"]), float(r["lat"]), float(r["lng"]), r["located"])
            for r in csv.DictReader(f)
        ]
    coords = np.array([(s.lat, s.lng) for s in stations])
    return stations, coords, np.array([s.located == "town" for s in stations])


@cache
def average_price(state):
    """The state's average listed price, or the national one if it has none."""
    stations = all_stations()[0]
    prices = [s.price for s in stations if s.state == state] or [s.price for s in stations]
    return sum(prices) / len(prices)


def stations_along(route, corridor_miles, town_corridor_miles):
    """Stations near the route, in driving order.

    Those placed only at their town get a corridor of their own.
    """
    stations, coords, only_town = all_stations()

    # One point per mile is plenty, and keeps the distance matrix small.
    marks = np.linspace(0, route.miles, max(2, int(route.miles / SAMPLE_MILES) + 1))
    lats = np.interp(marks, route.miles_at, route.points[:, 0])
    lngs = np.interp(marks, route.miles_at, route.points[:, 1])

    pad = max(corridor_miles, town_corridor_miles) / 69
    pad_lng = pad / np.cos(np.radians(min(np.abs(lats).max() + pad, 85)))
    near = np.flatnonzero(
        (coords[:, 0] >= lats.min() - pad) & (coords[:, 0] <= lats.max() + pad)
        & (coords[:, 1] >= lngs.min() - pad_lng) & (coords[:, 1] <= lngs.max() + pad_lng)
    )
    if not near.size:
        return []
    # The nearest point has the largest dot product, so one matrix product finds
    # it without the trigonometry of a distance for every pair.
    closest = (unit_vectors(*coords[near].T) @ unit_vectors(lats, lngs).T).argmax(axis=1)
    offset = haversine_miles(*coords[near].T, lats[closest], lngs[closest])
    found = [
        RouteStation(stations[i], float(marks[c]), float(d))
        for i, c, d in zip(near, closest, offset, strict=True)
        if d <= (town_corridor_miles if only_town[i] else corridor_miles)
    ]
    return sorted(found, key=lambda s: s.route_mile)
