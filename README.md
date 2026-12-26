# Fuel Route API

Give it a start and a finish in the USA. It returns the driving route, the cheapest places to buy fuel along it, the total fuel cost, and a link to a map.

Built with Django 6.1. Routing is by [OSRM](https://project-osrm.org/) (free, no key), with [Valhalla](https://valhalla.openstreetmap.de/) as a free backup. The map uses Leaflet and OpenStreetMap.

## Run it

Needs Python 3.12 or later. There is no database to set up and no API key.

```
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver
```

Then open <http://127.0.0.1:8000/api/route/?start=New York, NY&finish=Los Angeles, CA>, or import `postman_collection.json` into Postman.

Run the tests with `python manage.py test`.

## API

`GET /api/route/?start=...&finish=...`

A location can be `City, ST`, a big city without its state, a ZIP code, `lat,lng`, or a street address.

Stops that save under $2 are skipped. Add `&min_saving=0` for the strict minimum cost, or a higher figure for fewer stops.

| Field | Meaning |
| --- | --- |
| `total_fuel_cost`, `total_gallons` | Fuel for the whole trip |
| `distance_miles`, `duration_hours` | The driving route |
| `fuel_stops` | Each stop in order: station, price, gallons, cost, mile on the route |
| `warnings`, `estimated_portion` | Set when part of the cost had to be estimated |
| `map_url` | The route and stops on an interactive map |
| `route` | The route as a GeoJSON LineString |
| `meta` | External API calls made, and response time |

Errors return `{"error": "..."}` with status 400 (bad input), 422 (no possible trip) or 502 (a routing or geocoding failure).

## How it works

1. **Geocoding** (`geocoding.py`): towns and ZIP codes are looked up in a local file. Only a street address or an unknown name makes a call, to Nominatim.
2. **Routing** (`routing.py`): one OSRM request returns the full route. If OSRM fails, Valhalla, on a different server, is tried (trips up to about 930 miles). Routes are saved to disk for 30 days, so known trips keep working through outages and restarts.
3. **Stations** (`stations.py`): finds stations within 3 miles of the route, using NumPy on data held in memory.
4. **Optimising** (`optimizer.py`): if a cheaper station is within range, buy just enough to reach it. Otherwise fill up, or buy enough to finish. This gives the minimum cost, and the tests check it against brute force. Stops that save under `min_saving` are then dropped.

A trip between towns makes **one** external call. A repeat, or opening the map, makes none, because results are cached.

## Assumptions

- **The tank starts empty** and is filled near the start, within the first 30 miles where possible. Every gallon burned is therefore paid for, and the total is the cost of the whole trip.
- **Station locations come from OpenStreetMap.** The price list has no coordinates. 68% of stations were matched to the real station or to the highway exit in their address; the rest are placed at their town and must be within 5 miles of the route. Each stop's `location_from` says which: `station`, `exit` or `town`.
- **Detours are not in the cost.** To allow for them, plans keep 25 of the 500 miles in reserve. If a trip is otherwise impossible, the search widens to 10 miles from the route, and then the reserve is given up (`vehicle.reserve_miles` shows this).
- **Areas missing from the price list are estimated.** It has only 8 stations in California, all in the southeast, and none in Alaska or Hawaii. There, a stop is marked `estimate` and priced at the state's average listed price (or the national average). `warnings` says so, and `estimated_portion` is that share of the cost.
- **Repeated stations use their lowest listed price.** The list gives some stations several prices without saying why.
- **Canadian stations are left out**, since trips are within the USA.

The limits (range, MPG, corridor and so on) are in `config/settings.py`.

## Rebuilding the data

`stations.csv` and `places.csv` are generated from the supplied price list:

```
pip install -r requirements-dev.txt
python manage.py build_station_data
```

The first run downloads about 8 MB from OpenStreetMap. The matching rules are in `planner/osm_matching.py`.

Station locations are © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the ODbL. Place data comes from [GeoNames](https://www.geonames.org/) (CC BY 4.0) and the `zipcodes` package.
