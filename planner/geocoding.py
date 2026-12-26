"""Turn a start or finish into coordinates, locally whenever possible."""
import csv
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import requests
from django.conf import settings
from django.core.cache import caches

from .errors import PlannerError, UpstreamError
from .geo import haversine_miles
from .http import session
from .names import normalize, state_code

PLACES = Path(__file__).parent / "data" / "places.csv"
COORDINATES = re.compile(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*")
MAX_MILES_FROM_A_TOWN = 100
ELSEWHERE = set(
    "canada mexico alberta britishcolumbia manitoba newbrunswick novascotia ontario quebec "
    "saskatchewan unitedkingdom england france germany india china japan brazil".split()
)


@lru_cache(maxsize=1)
def _places():
    lookup, countries, states, lats, lngs = {}, [], [], [], []
    with open(PLACES, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            point = float(row["lat"]), float(row["lng"])
            if row["key"]:
                lookup[row["key"], row["state"]] = point
            countries.append(row["country"])
            states.append(row["state"])
            lats.append(point[0])
            lngs.append(point[1])
    return tuple([lookup, *map(np.array, (countries, states, lats, lngs))])


def warm_up():
    _places()


def _in_usa(lat, lng):
    """Judge by the nearest known town in the US, Canada or Mexico."""
    _, countries, _, lats, lngs = _places()
    miles = haversine_miles(lat, lng, lats, lngs)
    nearest = miles.argmin()
    return bool(countries[nearest] == "US" and miles[nearest] <= MAX_MILES_FROM_A_TOWN)


def nearest_state(lat, lng):
    _, _, states, lats, lngs = _places()
    named = states != ""
    return str(states[named][haversine_miles(lat, lng, lats[named], lngs[named]).argmin()])


def _lookup_locally(text):
    """Return ((lat, lng), name of the place found), or None."""
    lookup = _places()[0]
    if zip_code := re.fullmatch(r"(\d{5})(?:-\d{4})?", text):
        if point := lookup.get((zip_code[1], "")):
            return point, text
        raise PlannerError(f"'{text}' is not a known US ZIP code.")
    parts = [p.strip() for p in text.split(",")]
    if len(parts) == 3 and normalize(parts[2]) in ("us", "usa", "unitedstates"):
        parts.pop()
    if len(parts) == 2 and (state := state_code(parts[1])):
        point = lookup.get((normalize(parts[0]), state))
        return (point, text) if point else None
    if len(parts) == 1 and (point := lookup.get((normalize(text), ""))):
        return point, f"{text}, {nearest_state(*point)}"
    # Searching for "Toronto, ON" in the USA would find a Toronto in Indiana.
    ending = normalize(parts[-1])
    if len(parts) > 1 and (len(ending) == 2 and not state_code(ending) or ending in ELSEWHERE):
        raise PlannerError(f"'{text}' is not within the USA.")
    return None


def _lookup_online(text):
    cache = caches["external"]
    key = "geocode:" + " ".join(text.lower().split()).encode().hex()
    if (hit := cache.get(key)) is not None:
        return hit
    try:
        response = session.get(
            f"{settings.NOMINATIM_URL}/search",
            params={"q": text, "format": "jsonv2", "limit": 1, "countrycodes": "us"},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError("The geocoding service is unavailable. Try 'City, ST'.") from exc
    if not results:
        raise PlannerError(f"Could not find '{text}' in the USA.")
    found = results[0]
    answer = (float(found["lat"]), float(found["lon"])), found.get("display_name", text)
    cache.set(key, answer)
    return answer


def geocode(text):
    """Return ((lat, lng), name of the place found, external calls made).

    Accepts 'City, ST', a ZIP code, 'lat,lng' or a street address.
    """
    text = text.strip()
    if match := COORDINATES.fullmatch(text):
        point = float(match[1]), float(match[2])
        if abs(point[0]) > 90 or abs(point[1]) > 180 or not _in_usa(*point):
            raise PlannerError(f"'{text}' is not within the USA.")
        return point, text, 0
    if found := _lookup_locally(text):
        return *found, 0
    return *_lookup_online(text), 1
