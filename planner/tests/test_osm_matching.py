from django.test import SimpleTestCase

from planner.osm_matching import Points, brand_key, match, same_brand

TOWN = (40.0, -90.0)


def fuel(*rows):
    return Points([(lat, lng, ({brand}, numbers)) for lat, lng, brand, numbers in rows])


class MatchingTests(SimpleTestCase):
    def test_brand_names(self):
        for ours, theirs in (
            ("LOVES TRAVEL STOP #455", "Love's"), ("7-ELEVEN #40084", "7-Eleven"),
            ("FLYING J TRAVEL PLAZA #612", "Flying J"), ("CASEYS #3686", "Casey's General Store"),
            ("TA SAGINAW", "TA Saginaw"),
        ):
            self.assertTrue(same_brand(brand_key(ours), brand_key(theirs)), ours)
        self.assertFalse(same_brand(brand_key("SHELL"), brand_key("Sheetz")))
        self.assertFalse(same_brand(brand_key("BP"), brand_key("Bpetro")))

    def test_store_number_beats_a_nearer_station_of_the_brand(self):
        stations = fuel((40.01, -90.0, "pilot", {7}), (40.2, -90.0, "pilot", {455}))
        found = match("PILOT #455", "US-1", TOWN, stations, Points([]))
        self.assertEqual(found, (40.2, -90.0, "station"))

    def test_brand_beside_the_listed_exit(self):
        stations = fuel((40.01, -90.0, "pilot", set()), (40.1, -90.01, "pilot", set()))
        exits = Points([(40.1, -90.0, 12)])
        found = match("PILOT", "I-1, EXIT 12", TOWN, stations, exits)
        self.assertEqual(found, (40.1, -90.01, "station"))

    def test_exit_alone(self):
        exits = Points([(40.1, -90.0, 12), (40.15, -90.2, 12), (40.0, -90.0, 13)])
        found = match("JOES", "I-1, EXIT 12", TOWN, fuel(), exits)
        self.assertEqual(found, (40.1, -90.0, "exit"))

    def test_ambiguous_or_unknown_stays_at_the_town(self):
        two = fuel((40.05, -90.0, "pilot", set()), (39.95, -90.0, "pilot", set()))
        self.assertEqual(match("PILOT", "US-1", TOWN, two, Points([])), (*TOWN, "town"))
        self.assertEqual(match("JOES", "US-1", TOWN, two, Points([])), (*TOWN, "town"))
