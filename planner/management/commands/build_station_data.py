"""Give every station coordinates, once, so requests never have to geocode them.

Reads the supplied price list and writes:
  stations.csv  one row per US station, with coordinates and how they were found
  places.csv    towns and ZIP codes used to resolve start and finish locally
"""
import csv
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from django.core.management.base import BaseCommand

from planner import osm_matching
from planner.geo import haversine_miles
from planner.names import normalize

DATA = Path(__file__).resolve().parents[2] / "data"
SOURCE = DATA / "fuel-prices-for-be-assessment.csv"
AGREEMENT_MILES = 25
BIG_CITY_POPULATION = 100_000
# The ZIP code covers a huge area of desert; the town is on I-80 at the state line.
CORRECTIONS = {("wendover", "UT"): (40.73715, -114.03751)}


class Command(BaseCommand):
    help = "Rebuild stations.csv and places.csv from the supplied price list."

    def add_arguments(self, parser):
        parser.add_argument(
            "--osm-dir", type=Path, default=DATA / "osm",
            help="Where the raw OpenStreetMap files are, or should be downloaded to.",
        )

    def handle(self, *args, **options):
        import geonamescache
        import zipcodes

        states = set(geonamescache.GeonamesCache().get_us_states())
        towns = defaultdict(list)  # (name, state) -> [(population, lat, lng)]
        foreign = []
        for c in geonamescache.GeonamesCache(min_city_population=500).get_cities().values():
            point = (c["population"], c["latitude"], c["longitude"])
            if c["countrycode"] == "US":
                towns[normalize(c["name"]), c["admin1code"]].append(point)
            elif c["countrycode"] in ("CA", "MX"):
                foreign.append((c["countrycode"], *point[1:]))

        primary, alternate, zips = defaultdict(list), defaultdict(list), []
        for z in zipcodes.list_all():
            if z["state"] not in states or not z["lat"] or not float(z["lat"]):
                continue
            point = (float(z["lat"]), float(z["long"]))
            zips.append((z["zip_code"], *point))
            primary[normalize(z["city"]), z["state"]].append(point)
            for name in z["acceptable_cities"]:
                alternate[normalize(name), z["state"]].append(point)

        disputed = {}

        def locate(key):
            if key in CORRECTIONS:
                return CORRECTIONS[key]
            postal = primary.get(key) or alternate.get(key)
            if not postal:
                return max(towns[key])[1:] if key in towns else None
            lats, lngs = np.array(postal).T
            # The most central ZIP code, not an average that may be nowhere.
            i = haversine_miles(lats[:, None], lngs[:, None], lats, lngs).sum(axis=1).argmin()
            centre = (float(lats[i]), float(lngs[i]))
            if key not in towns:
                return centre
            gap = [float(haversine_miles(t[1], t[2], lats, lngs).min()) for t in towns[key]]
            best = int(np.argmin(gap))
            if gap[best] <= AGREEMENT_MILES:
                return towns[key][best][1:]
            disputed[key] = round(gap[best])
            return centre

        stations, skipped, unplaced = {}, 0, []
        with open(SOURCE, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                row = {k: " ".join(v.split()) for k, v in row.items()}
                if row["State"] not in states:
                    skipped += 1
                    continue
                point = locate((normalize(row["City"]), row["State"]))
                if point is None:
                    unplaced.append(f"{row['City']}, {row['State']}")
                    continue
                price = float(row["Retail Price"])
                known = stations.get(row["OPIS Truckstop ID"])
                if known is None or price < known[5]:
                    stations[row["OPIS Truckstop ID"]] = (
                        row["OPIS Truckstop ID"], row["Truckstop Name"], row["Address"],
                        row["City"], row["State"], price, *point,
                    )

        osm_matching.download(options["osm_dir"])
        fuel, exits = osm_matching.load(options["osm_dir"])
        stations = {
            id_: (*s[:6], *osm_matching.match(s[1], s[2], s[6:], fuel, exits))
            for id_, s in stations.items()
        }

        with open(DATA / "stations.csv", "w", encoding="utf-8", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(
                ["id", "name", "address", "city", "state", "price", "lat", "lng", "located"]
            )
            out.writerows(stations.values())

        station_disputes = sorted(
            {(s[3], s[4], disputed[k]) for s in stations.values()
             if (k := (normalize(s[3]), s[4])) in disputed}
        )
        with open(DATA / "places.csv", "w", encoding="utf-8", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(["country", "state", "key", "lat", "lng"])
            for key in sorted(set(towns) | set(primary) | set(alternate)):
                # Prefer the biggest town of that name: it is what people mean.
                point = max(towns[key])[1:] if key in towns else locate(key)
                out.writerow(["US", key[1], key[0], *point])
            # Big cities can be given without a state; the biggest of a name wins.
            big = {}
            for (name, _), found in towns.items():
                name = "newyork" if name == "newyorkcity" else name
                if max(found)[0] >= BIG_CITY_POPULATION:
                    big[name] = max(big.get(name, (0,)), max(found))
            out.writerows(["US", "", name, *city[1:]] for name, city in sorted(big.items()))
            out.writerows(["US", "", *z] for z in sorted(zips))
            out.writerows([c, "", "", lat, lng] for c, lat, lng in sorted(foreign))

        self.stdout.write(f"{len(stations)} US stations written, {skipped} non-US rows skipped")
        self.stdout.write(f"Located by: {dict(Counter(s[8] for s in stations.values()))}")
        self.stdout.write(f"Unplaced: {unplaced or 'none'}")
        self.stdout.write(f"Sources disagree, ZIP location used: {station_disputes or 'none'}")
