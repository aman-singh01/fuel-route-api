import random

from django.test import SimpleTestCase

from planner.errors import NoFeasiblePlan
from planner.optimizer import cheapest_plan, plan_stops


def cost(stops):
    return sum(s.cost for s in stops)


def brute_force(stations, total, reach, step):
    """Cheapest cost by trying every fuel level, in units of `step` miles."""
    best = {0: 0.0}
    for i, (mile, price) in enumerate(stations):
        after = {}
        for fuel, spent in best.items():
            for level in range(fuel, reach // step + 1):
                total_spent = spent + (level - fuel) * step / 10 * price
                if total_spent < after.get(level, float("inf")):
                    after[level] = total_spent
        ahead = stations[i + 1][0] if i + 1 < len(stations) else total
        used = (ahead - mile) // step
        best = {f - used: c for f, c in after.items() if f >= used}
    return min(best.values(), default=None)


class OptimizerTests(SimpleTestCase):
    def test_buys_only_enough_to_reach_a_cheaper_station(self):
        stops = cheapest_plan([(0, 4.0), (200, 3.0)], 600, 500, 10)
        self.assertEqual([(s.index, s.gallons) for s in stops], [(0, 20), (1, 40)])

    def test_fills_up_before_a_dearer_stretch(self):
        stops = cheapest_plan([(0, 3.0), (400, 4.0)], 700, 500, 10)
        self.assertEqual([(s.index, s.gallons) for s in stops], [(0, 50), (1, 20)])

    def test_gap_longer_than_the_range_is_infeasible(self):
        with self.assertRaises(NoFeasiblePlan):
            cheapest_plan([(0, 3.0), (501, 3.0)], 900, 500, 10)
        with self.assertRaises(NoFeasiblePlan):
            cheapest_plan([(0, 3.0)], 501, 500, 10)

    def test_exactly_the_range_is_feasible(self):
        self.assertEqual(cheapest_plan([(0, 3.0)], 500, 500, 10)[0].gallons, 50)

    def test_drops_a_stop_that_saves_almost_nothing(self):
        stations = [(0, 3.0), (100, 2.99)]
        self.assertEqual(len(plan_stops(stations, 200, 500, 10, 0)), 2)
        self.assertEqual(len(plan_stops(stations, 200, 500, 10, 2)), 1)

    def test_matches_brute_force_on_random_routes(self):
        rng = random.Random(7)
        solved = 0
        for _ in range(150):
            miles = sorted({0, *(rng.randrange(0, 1500, 50) for _ in range(9))})
            stations = [(m, round(rng.uniform(2.5, 5), 2)) for m in miles]
            total = 1500
            expected = brute_force(stations, total, 500, 50)
            if expected is None:
                with self.assertRaises(NoFeasiblePlan):
                    cheapest_plan(stations, total, 500, 10)
            else:
                solved += 1
                stops = cheapest_plan(stations, total, 500, 10)
                self.assertAlmostEqual(cost(stops), expected, places=6)
                self.assertAlmostEqual(sum(s.gallons for s in stops), total / 10)
        self.assertGreater(solved, 50)
