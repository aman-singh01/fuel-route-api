"""Combine geocoding, routing and optimisation into the API's answer."""
import math
from itertools import pairwise

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .errors import NoFeasiblePlan, PlannerError
from .geocoding import geocode, nearest_state
from .optimizer import plan_stops
from .routing import fetch_route
from .stations import RouteStation, Station, average_price, stations_along

MAX_LINE_POINTS = 4000


def _line(points):
    """GeoJSON coordinates (longitude first), thinned for very long routes."""
    if len(points) > MAX_LINE_POINTS:
        points = points[np.linspace(0, len(points) - 1, MAX_LINE_POINTS).astype(int)]
    return [[round(lng, 5), round(lat, 5)] for lat, lng in points.tolist()]


def plan_trip(start_text, finish_text, min_saving):
    """Return (plan, external_calls_made). Plans are cached by coordinates."""
    start, start_name, start_calls = geocode(start_text)
    finish, finish_name, finish_calls = geocode(finish_text)
    calls = start_calls + finish_calls

    key = "plan:" + ":".join(f"{v:.5f}" for v in (*start, *finish, min_saving))
    plan = cache.get(key)
    if plan is None:
        plan, route_calls = _build_plan(start, finish, min_saving)
        calls += route_calls
        cache.set(key, plan, settings.PLAN_CACHE_SECONDS)
    ends = {
        end: {"query": query, "matched": name, "lat": point[0], "lng": point[1]}
        for end, query, name, point in (
            ("start", start_text, start_name, start),
            ("finish", finish_text, finish_name, finish),
        )
    }
    return {**ends, **plan}, calls


def _choose_stops(nearby, route, reserve, min_saving):
    if not nearby:
        raise NoFeasiblePlan("There are no listed fuel stations along this route.")
    # The first fill-up covers the drive to it, so stations in the opening
    # stretch count as being at mile 0. If there are none, use the first there is.
    zone = max(settings.DEPARTURE_ZONE_MILES, nearby[0].route_mile)
    if zone > settings.MAX_MILES_TO_FIRST_STATION:
        raise NoFeasiblePlan("There is no listed fuel station near the start.")
    points = [
        (0.0 if s.route_mile <= zone else s.route_mile, s.station.price) for s in nearby
    ]
    reach = settings.VEHICLE_RANGE_MILES - reserve
    return plan_stops(points, route.miles, reach, settings.VEHICLE_MPG, min_saving)


def _estimated_stop(route, mile):
    """A fill-up at the state's average price, for where no station is listed."""
    lat, lng = (float(np.interp(mile, route.miles_at, route.points[:, i])) for i in (0, 1))
    state = nearest_state(lat, lng)
    station = Station(
        None, "Estimated fill-up (no listed station here)", "", "", state,
        average_price(state), lat, lng, "estimate",
    )
    return RouteStation(station, mile, 0.0)


def _fill_gaps(nearby, route, reach):
    """Add estimated stops wherever listed stations are too far apart."""
    filled = list(nearby)
    if not nearby or nearby[0].route_mile > settings.MAX_MILES_TO_FIRST_STATION:
        filled.append(_estimated_stop(route, 0.0))
    marks = sorted({0.0, route.miles, *(s.route_mile for s in nearby)})
    for here, ahead in pairwise(marks):
        parts = math.ceil((ahead - here) / reach)
        filled += [
            _estimated_stop(route, here + (ahead - here) * i / parts) for i in range(1, parts)
        ]
    return sorted(filled, key=lambda s: s.route_mile)


def _find_stops(route, min_saving):
    """Return (stations considered, stops chosen, reserve miles)."""
    # Ideally: stations close to the route, and fuel in reserve. Relax the
    # corridor first, then the reserve, only if the trip cannot be made.
    near = (settings.STATION_CORRIDOR_MILES, settings.TOWN_CORRIDOR_MILES)
    wide = (settings.WIDE_CORRIDOR_MILES, settings.WIDE_CORRIDOR_MILES)
    reserve = settings.RANGE_RESERVE_MILES
    for corridor, kept in ((near, reserve), (wide, reserve), (wide, 0)):
        nearby = stations_along(route, *corridor)
        try:
            return nearby, _choose_stops(nearby, route, kept, min_saving), kept
        except NoFeasiblePlan:
            continue
    # The price list does not cover this trip, so estimate what it lacks.
    nearby = _fill_gaps(nearby, route, settings.VEHICLE_RANGE_MILES - reserve)
    return nearby, _choose_stops(nearby, route, reserve, min_saving), reserve


def _build_plan(start, finish, min_saving):
    if start == finish:
        raise PlannerError("Start and finish are the same place.")
    route, calls = fetch_route(start, finish)
    nearby, stops, reserve = _find_stops(route, min_saving)

    fuel_stops = []
    for number, stop in enumerate(stops, 1):
        found = nearby[stop.index]
        station = found.station
        fuel_stops.append({
            "stop": number,
            "station_id": station.id,
            "name": station.name,
            "address": station.address,
            "city": station.city,
            "state": station.state,
            "lat": station.lat,
            "lng": station.lng,
            "location_from": station.located,
            "route_mile": round(found.route_mile, 1),
            "miles_off_route": round(found.miles_off_route, 1),
            "price_per_gallon": round(station.price, 3),
            "gallons": round(stop.gallons, 2),
            "cost": round(stop.cost, 2),
        })

    estimated = sum(s["cost"] for s in fuel_stops if s["location_from"] == "estimate")
    warnings = []
    if estimated:
        warnings.append(
            "The price list has no stations on part of this route. Stops marked as "
            "estimates use the state's average listed price (or the national average)."
        )

    return {
        "distance_miles": round(route.miles, 1),
        "duration_hours": round(route.hours, 1),
        "total_gallons": round(sum(s["gallons"] for s in fuel_stops), 2),
        "total_fuel_cost": round(sum(s["cost"] for s in fuel_stops), 2),
        "estimated_portion": round(estimated, 2),
        "warnings": warnings,
        "currency": "USD",
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "reserve_miles": reserve,
            "miles_per_gallon": settings.VEHICLE_MPG,
        },
        "fuel_stops": fuel_stops,
        "route": {"type": "LineString", "coordinates": _line(route.points)},
    }, calls
