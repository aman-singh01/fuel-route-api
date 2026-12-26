"""Find where stations really are, using OpenStreetMap. Used only to build the data.

From most to least certain:
  station  the same brand and store number, or the brand beside the listed exit,
           or the only station of that brand in town
  exit     the highway exit in the address
  town     no match; the station stays at its town
"""
import csv
import re

import numpy as np

from .geo import haversine_miles
from .http import session

NUMBER_MILES = 40  # how far from its town each kind of match may be
EXIT_MILES = 15
BRAND_MILES = 6
BESIDE_EXIT_MILES = 2
SAME_PLACE_MILES = 2.5

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USA = "24.3,-125.1,49.5,-66.8"  # the price list has no stations outside this box
QUERIES = {
    "fuel.tsv": (
        '[out:csv(::lat,::lon,ref,brand,name,operator;true;"\t")][timeout:250];'
        f"nwr[amenity=fuel]({USA});out center;"
    ),
    "junctions.tsv": (
        '[out:csv(::lat,::lon,ref;true;"\t")][timeout:250];'
        f"node[highway=motorway_junction][ref]({USA});out;"
    ),
}

GENERIC = set(
    "travel stop stops center centers centre plaza truck truckstop truckstops convenience "
    "store stores food foods mart country stopping fuel fuels gas station stationstore the "
    "of and dba inc llc co company oil express market shop no".split()
)
ALIASES = {"travelcentersamerica": "ta", "petrostopping": "petro", "flying": "flyingj"}


def brand_key(name):
    """'LOVES TRAVEL STOP #455' and "Love's Travel Stops" -> 'loves'."""
    name = re.sub(r"['’.]", "", name.lower()).replace("7-eleven", "seveneleven")
    name = name.replace("flying j", "flyingj").replace("travelcenters of america", "ta")
    words = [w for w in re.findall(r"[a-z]+", name) if w not in GENERIC]
    key = "".join(words[:2]) if words and len(words[0]) > 2 else "".join(words[:1])
    return ALIASES.get(key, key)


def same_brand(a, b):
    if min(len(a), len(b)) < 4:
        return bool(a) and a == b
    return a.startswith(b) or b.startswith(a)


def exit_number(text):
    match = re.search(r"(?:exit\s*)?(\d+)", text, re.I)
    return int(match[1]) if match else None


class Points:
    """Points sorted by latitude, for a quick search around a place."""

    def __init__(self, rows):
        rows = sorted(rows, key=lambda r: r[0])
        self.lat = np.array([r[0] for r in rows])
        self.lng = np.array([r[1] for r in rows])
        self.data = [r[2] for r in rows]

    def near(self, lat, lng, miles):
        """[(miles away, lat, lng, data)], nearest first."""
        lo, hi = np.searchsorted(self.lat, (lat - miles / 69, lat + miles / 69))
        away = haversine_miles(lat, lng, self.lat[lo:hi], self.lng[lo:hi])
        return [
            (float(away[i]), float(self.lat[lo + i]), float(self.lng[lo + i]), self.data[lo + i])
            for i in np.argsort(away) if away[i] <= miles
        ]


def download(folder):
    """Fetch the raw OpenStreetMap data from the free Overpass API (about 8 MB)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, query in QUERIES.items():
        if (folder / name).exists():
            continue
        response = session.post(OVERPASS_URL, data={"data": query}, timeout=300)
        response.raise_for_status()
        if not response.text.startswith("@lat"):
            raise RuntimeError(f"Overpass did not return {name}. Try again later.")
        (folder / name).write_text(response.text, encoding="utf-8", newline="")


def load(folder):
    def rows(name):
        with open(folder / name, encoding="utf-8", newline="") as f:
            yield from csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)

    fuel = []
    for r in rows("fuel.tsv"):
        labels = [r["brand"] or "", r["name"] or "", r["operator"] or ""]
        keys = {brand_key(label) for label in labels} - {""}
        numbers = {int(n) for text in (r["ref"] or "", labels[1])
                   for n in re.findall(r"\d+", text) if len(n) < 10}
        if keys:
            fuel.append((float(r["@lat"]), float(r["@lon"]), (keys, numbers)))
    exits = [
        (float(r["@lat"]), float(r["@lon"]), n)
        for r in rows("junctions.tsv") if (n := exit_number(r["ref"])) is not None
    ]
    return Points(fuel), Points(exits)


def _one_place(found):
    """The nearest of the candidates, if they are all the same place."""
    if not found:
        return None
    lat, lng = found[0][1:3]
    if all(haversine_miles(lat, lng, f[1], f[2]) <= SAME_PLACE_MILES for f in found):
        return lat, lng
    return None


def match(name, address, town, fuel, exits, use_number=True):
    """Return (lat, lng, how) for a station whose town is at `town`."""
    key = brand_key(name)
    number = re.search(r"#\s*(\d+)", name)
    branded = [f for f in fuel.near(*town, NUMBER_MILES)
               if any(same_brand(key, k) for k in f[3][0])]
    if use_number and number:
        same = [f for f in branded if int(number[1]) in f[3][1]]
        if point := _one_place(same):
            return *point, "station"

    listed = re.search(r"exit\s*(\d+)", address, re.I)
    if listed:
        ramps = [e for e in exits.near(*town, EXIT_MILES) if e[3] == int(listed[1])]
        beside = sorted(
            (min(float(haversine_miles(f[1], f[2], e[1], e[2])) for e in ramps), f[1], f[2])
            for f in branded
        ) if ramps else []
        beside = [b for b in beside if b[0] <= BESIDE_EXIT_MILES]
        if point := _one_place(beside):
            return *point, "station"
        if ramps:
            return *ramps[0][1:3], "exit"

    in_town = [f for f in branded if f[0] <= BRAND_MILES]
    if point := _one_place(in_town):
        return *point, "station"
    return *town, "town"
