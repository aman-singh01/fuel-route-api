from unittest.mock import Mock, patch

import requests
from django.core.cache import caches
from django.test import SimpleTestCase, override_settings

from planner.geocoding import geocode
from planner.names import STATES, state_code
from planner.routing import decode_polyline
from planner.stations import RouteStation, all_stations

# Google's documented example.
POLYLINE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def encode(points, precision=5):
    out, last = "", (0, 0)
    for point in points:
        ints = tuple(round(v * 10**precision) for v in point)
        for now, before in zip(ints, last, strict=True):
            v = (now - before) << 1
            v = ~v if now < before else v
            while v >= 0x20:
                out += chr((0x20 | (v & 0x1F)) + 63)
                v >>= 5
            out += chr(v + 63)
        last = ints
    return out


def osrm(points, miles):
    return Mock(json=lambda: {
        "code": "Ok",
        "routes": [{"geometry": encode(points), "distance": miles * 1609.344, "duration": 36000}],
    })


CHICAGO_TO_DALLAS = [
    (41.88, -87.63), (40.12, -88.24), (39.12, -88.55), (37.73, -88.93),
    (36.88, -89.6), (35.15, -90.2), (34.75, -92.29), (33.44, -94.04), (32.78, -96.8),
]


MEMORY = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
TEST_CACHES = {
    "default": {**MEMORY, "LOCATION": "plans"},
    "external": {**MEMORY, "LOCATION": "external"},
}


@override_settings(ALLOWED_HOSTS=["testserver"], CACHES=TEST_CACHES)
class RouteApiTests(SimpleTestCase):
    def setUp(self):
        caches["default"].clear()
        caches["external"].clear()

    def call(self, path="/api/route/", **params):
        return self.client.get(path, params)

    @patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 967))
    def test_returns_route_stops_and_cost_with_one_external_call(self, get):
        response = self.call(start="Chicago, IL", finish="Dallas, TX")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(get.call_count, 1)
        self.assertEqual(data["meta"]["external_api_calls"], 1)
        self.assertAlmostEqual(data["total_gallons"], 96.7, delta=0.05)
        stops = data["fuel_stops"]
        self.assertAlmostEqual(data["total_fuel_cost"], sum(s["cost"] for s in stops), places=2)
        self.assertTrue(all(s["gallons"] <= 47.5 for s in stops))
        self.assertGreaterEqual(len(stops), 2)
        self.assertEqual(data["route"]["type"], "LineString")
        self.assertAlmostEqual(data["route"]["coordinates"][0][0], -87.63)

    @patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 967))
    def test_repeat_and_map_use_the_cache(self, get):
        first = self.call(start="Chicago, IL", finish="Dallas, TX").json()
        again = self.call(start="chicago, illinois", finish="Dallas, TX").json()
        page = self.client.get(first["map_url"])
        self.assertEqual(get.call_count, 1)
        self.assertEqual(again["meta"]["external_api_calls"], 0)
        self.assertContains(page, "leaflet")
        self.assertEqual(page["Referrer-Policy"], "strict-origin-when-cross-origin")

    def test_street_address_is_geocoded_online_and_escaped_on_the_map(self):
        found = Mock(json=lambda: [{"lat": "32.78", "lon": "-96.8"}])
        address = "<script>x</script> 1 Main St, Dallas"
        replies = [found, osrm(CHICAGO_TO_DALLAS, 967)]
        with patch("planner.http.session.get", side_effect=replies) as get:
            page = self.call("/map/", start="Chicago, IL", finish=address)
        self.assertEqual(get.call_count, 2)
        self.assertContains(page, "&lt;script&gt;x")
        self.assertNotContains(page, "<script>x")

    @patch("planner.http.session.get", return_value=Mock(json=lambda: []))
    def test_unknown_place_is_a_client_error(self, get):
        self.assertEqual(self.call(start="Nowhereville, TX", finish="Dallas, TX").status_code, 400)

    @patch("planner.http.session.get")
    def test_bad_input_never_reaches_an_external_api(self, get):
        for params in (
            {}, {"start": "Chicago, IL"}, {"start": "Dallas, TX", "finish": "Dallas, TX"},
            {"start": "43.65,-79.38", "finish": "Dallas, TX"},  # Toronto
            {"start": "48.85,2.35", "finish": "Dallas, TX"},  # Paris
            {"start": "99,-79", "finish": "Dallas, TX"},
            {"start": "Toronto, ON", "finish": "Dallas, TX"},
            {"start": "Tijuana, Mexico", "finish": "Dallas, TX"},
            {"start": "00000", "finish": "Dallas, TX"},
        ):
            response = self.call(**params)
            self.assertEqual(response.status_code, 400, params)
            self.assertIn("error", response.json())
        get.assert_not_called()

    def test_upstream_problems_are_reported(self):
        with patch("planner.http.session.get", side_effect=requests.Timeout):
            self.assertEqual(self.call(start="Chicago, IL", finish="Dallas, TX").status_code, 502)
        with patch("planner.http.session.get", return_value=Mock(json=lambda: {"code": "NoRoute"})):
            self.assertEqual(self.call(start="Honolulu, HI", finish="Dallas, TX").status_code, 422)

    def test_backup_routing_server_is_used_when_the_first_fails(self):
        trip = {"legs": [{
            "shape": encode(CHICAGO_TO_DALLAS, precision=6),
            "summary": {"length": 967, "time": 36000},
        }]}
        replies = [requests.ConnectionError, Mock(json=lambda: {"trip": trip})]
        with patch("planner.http.session.get", side_effect=replies) as get:
            data = self.call(start="Chicago, IL", finish="Dallas, TX").json()
        self.assertEqual(data["meta"]["external_api_calls"], 2)
        self.assertEqual(data["distance_miles"], 967)
        self.assertAlmostEqual(data["route"]["coordinates"][-1][0], -96.8)
        urls = [call.args[0] for call in get.call_args_list]
        self.assertIn("osrm", urls[0])
        self.assertIn("valhalla", urls[1])
        self.assertNotIn(" ", get.call_args.kwargs["params"]["json"])

    def test_saved_route_survives_a_restart_during_an_outage(self):
        trip = {"start": "Chicago, IL", "finish": "Dallas, TX"}
        with patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 967)):
            before = self.call(**trip).json()
        caches["default"].clear()  # what a restart loses
        with patch("planner.http.session.get", side_effect=requests.ConnectionError):
            after = self.call(**trip).json()
        self.assertEqual(after["total_fuel_cost"], before["total_fuel_cost"])
        self.assertEqual(after["meta"]["external_api_calls"], 0)

    @patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 967))
    def test_min_saving_of_zero_gives_the_cheapest_plan(self, get):
        trip = {"start": "Chicago, IL", "finish": "Dallas, TX"}
        usual = self.call(**trip).json()
        cheapest = self.call(**trip, min_saving="0").json()
        self.assertLess(cheapest["total_fuel_cost"], usual["total_fuel_cost"])
        self.assertGreater(len(cheapest["fuel_stops"]), len(usual["fuel_stops"]))
        self.assertIn("min_saving=0", cheapest["map_url"])
        for bad in ("-1", "nan", "inf", "lots"):
            self.assertEqual(self.call(**trip, min_saving=bad).status_code, 400)

    @patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 940))
    def test_reserve_is_kept_and_given_up_only_when_necessary(self, get):
        for mile, reserve in ((475, 25), (490, 0)):
            caches["default"].clear()
            stations = all_stations()[0]
            along = [RouteStation(stations[0], m, 0.0) for m in (0.0, float(mile))]
            with patch("planner.services.stations_along", return_value=along):
                response = self.call(start="Chicago, IL", finish="Dallas, TX")
            data = response.json()
            self.assertEqual(data["vehicle"]["reserve_miles"], reserve)
            self.assertLessEqual(data["fuel_stops"][0]["gallons"], (500 - reserve) / 10)

    def test_stretches_without_listed_stations_are_estimated(self):
        coast = [(37.77, -122.42), (36.6, -121.6), (35.3, -120.6), (34.05, -118.24)]
        with patch("planner.http.session.get", return_value=osrm(coast, 382)):
            data = self.call(start="San Francisco, CA", finish="Los Angeles, CA").json()
        self.assertEqual([s["location_from"] for s in data["fuel_stops"]], ["estimate"])
        self.assertAlmostEqual(data["total_gallons"], 38.2)
        self.assertEqual(data["estimated_portion"], data["total_fuel_cost"])
        self.assertEqual(len(data["warnings"]), 1)

        caches["default"].clear()
        stations = all_stations()[0]
        along = [RouteStation(stations[0], m, 0.0) for m in (0.0, 600.0)]
        with patch("planner.http.session.get", return_value=osrm(CHICAGO_TO_DALLAS, 967)), \
                patch("planner.services.stations_along", return_value=along):
            data = self.call(start="Chicago, IL", finish="Dallas, TX").json()
        self.assertIn("estimate", [s["location_from"] for s in data["fuel_stops"]])
        self.assertLess(data["estimated_portion"], data["total_fuel_cost"])
        self.assertAlmostEqual(data["total_gallons"], 96.7, delta=0.05)

    def test_post_is_not_allowed(self):
        self.assertEqual(self.client.post("/api/route/").status_code, 405)


@override_settings(CACHES=TEST_CACHES)
class DataTests(SimpleTestCase):
    def test_polyline(self):
        self.assertEqual(
            decode_polyline(POLYLINE).round(5).tolist(),
            [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]],
        )

    def test_local_geocoding_accepts_common_spellings(self):
        for text in ("St. Louis, MO", "saint louis, Missouri", "St Louis, MO, USA", "63101"):
            (lat, lng), _, calls = geocode(text)
            self.assertEqual(calls, 0)
            self.assertAlmostEqual(lat, 38.63, delta=0.1)
            self.assertAlmostEqual(lng, -90.2, delta=0.15)

    def test_big_cities_do_not_need_a_state(self):
        for text, matched in (
            ("Chicago", "Chicago, IL"), ("new york", "new york, NY"), ("Portland", "Portland, OR"),
        ):
            _, name, calls = geocode(text)
            self.assertEqual((name, calls), (matched, 0))

    def test_every_state_code_is_recognised(self):
        for name, code in STATES.items():
            self.assertEqual(state_code(code.lower()), code)
            self.assertEqual(state_code(name), code)
        self.assertEqual(geocode("Glasgow, MT")[2], 0)

    def test_stations_are_unique_priced_and_in_the_usa(self):
        stations = all_stations()[0]
        self.assertGreater(len(stations), 6000)
        self.assertEqual(len({s.id for s in stations}), len(stations))
        for s in stations:
            self.assertTrue(1 < s.price < 10 and 18 < s.lat < 72 and -180 < s.lng < -66, s)

    def test_lowest_listed_price_is_used(self):
        stations = all_stations()[0]
        prices = [s.price for s in stations if s.name.startswith("TA SAGINAW I 75")]
        self.assertEqual(prices, [3.269])
