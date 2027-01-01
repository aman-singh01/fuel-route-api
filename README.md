# Fuel Route API

[![Tests](https://github.com/aman-singh01/fuel-route-api/actions/workflows/tests.yml/badge.svg)](https://github.com/aman-singh01/fuel-route-api/actions/workflows/tests.yml)

A Django API that plans a drive between two places in the USA. It returns the route, the most cost-effective places to buy fuel along it, the total fuel cost, and a link to a map.

![New York to Los Angeles with eight numbered fuel stops, costing $858.61](docs/map.png)

- **One routing call per trip.** Towns and ZIP codes are looked up locally, and repeat requests make no external calls.
- **Cost-effective stops.** The optimiser finds the lowest fuel cost, checked against brute force in the tests, then skips stops that save under $2.
- **No API keys and no database to set up.**

Built with Django 6.1 and NumPy. Routing is by [OSRM](https://project-osrm.org/), with [Valhalla](https://valhalla.openstreetmap.de/) as a backup. The map uses Leaflet and OpenStreetMap.

## Quick start

Needs Python 3.12 or later.

```
git clone https://github.com/aman-singh01/fuel-route-api.git
cd fuel-route-api
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver
```

Then try it:

- API: [New York to Los Angeles](http://127.0.0.1:8000/api/route/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA)
- Map: [the same trip](http://127.0.0.1:8000/map/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA)
- Postman: import `postman_collection.json`

Run the tests with `python manage.py test`.

## API

`GET /api/route/?start=...&finish=...`

A location can be `City, ST`, a big city without its state, a ZIP code, `lat,lng`, or a street address.

Stops that save under $2 are skipped. Add `&min_saving=0` for the strict minimum cost, or a higher figure for fewer stops.

Example: `GET /api/route/?start=Chicago, IL&finish=Dallas, TX`, shortened to one of its 4 stops and without the route line:

```json
{
  "distance_miles": 966.9,
  "duration_hours": 17.1,
  "total_gallons": 96.7,
  "total_fuel_cost": 286.8,
  "currency": "USD",
  "vehicle": { "range_miles": 500, "reserve_miles": 25, "miles_per_gallon": 10 },
  "fuel_stops": [
    {
      "stop": 2,
      "name": "HUCKS FOOD & FUEL #379",
      "address": "I-57, EXIT 53",
      "city": "Marion",
      "state": "IL",
      "location_from": "station",
      "route_mile": 315.3,
      "miles_off_route": 0.4,
      "price_per_gallon": 2.929,
      "gallons": 47.5,
      "cost": 139.13
    }
  ],
  "map_url": "http://127.0.0.1:8000/map/?start=Chicago%2C+IL&finish=Dallas%2C+TX",
  "meta": { "external_api_calls": 1, "response_ms": 251 }
}
```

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

## Project layout

```
config/                  Django settings and URLs
planner/
  views.py               the two endpoints: /api/route/ and /map/
  services.py            the whole flow, from request to answer
  geocoding.py           start and finish to coordinates
  routing.py             OSRM and Valhalla
  stations.py            stations along a route
  optimizer.py           where to stop and how much to buy
  osm_matching.py        finds real station locations (used only to build the data)
  data/                  the supplied price list and the files built from it
  tests/
postman_collection.json  ready-made requests with checks
```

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

## License

[MIT](LICENSE)
