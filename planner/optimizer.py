"""Choose where to buy fuel, and how much, for the lowest total cost.

The vehicle starts empty and fills up near the start, so every gallon the trip
burns is paid for. From each station:
  * if a cheaper one is within range, buy just enough to reach the nearest such;
  * otherwise buy enough to finish, or fill the tank and go to the cheapest
    station within range.
This greedy rule gives the minimum cost. Stops that save next to nothing are
then dropped, because a driver would not make them.
"""
from dataclasses import dataclass

from .errors import NoFeasiblePlan


@dataclass(frozen=True)
class Stop:
    index: int  # position in the list of stations passed in
    gallons: float
    cost: float


def cheapest_plan(stations, total_miles, range_miles, mpg):
    """stations: [(mile, price)] sorted by mile, the first at mile 0."""
    if not stations or stations[0][0] > 0:
        raise NoFeasiblePlan("There is no fuel station near the start of this route.")
    here = min((i for i, s in enumerate(stations) if s[0] <= 0), key=lambda i: stations[i][1])
    fuel = 0.0  # in miles
    stops = []
    while True:
        mile, price = stations[here]
        cheaper = best = None
        for i in range(here + 1, len(stations)):
            if stations[i][0] - mile > range_miles:
                break
            if stations[i][0] <= mile:
                continue
            if stations[i][1] < price:
                cheaper = i
                break
            if best is None or stations[i][1] <= stations[best][1]:
                best = i

        to_finish = total_miles - mile
        if cheaper is not None:
            target, needed = cheaper, stations[cheaper][0] - mile
        elif to_finish <= range_miles:
            target, needed = None, to_finish
        elif best is not None:
            target, needed = best, range_miles
        else:
            raise NoFeasiblePlan(
                f"No fuel station within {range_miles:g} miles after mile {mile:.0f} of the route."
            )

        bought = max(0.0, needed - fuel)
        if bought > 1e-9:
            stops.append(Stop(here, bought / mpg, bought / mpg * price))
        if target is None:
            return stops
        fuel += bought - (stations[target][0] - mile)
        here = target


def plan_stops(stations, total_miles, range_miles, mpg, min_saving=0.0):
    """The cheapest plan, less any stop that saves under min_saving dollars."""
    stops = cheapest_plan(stations, total_miles, range_miles, mpg)
    cost = sum(s.cost for s in stops)
    while len(stops) > 1:
        options = []
        for dropped in stops:
            kept = [s.index for s in stops if s is not dropped]
            try:
                plan = cheapest_plan([stations[i] for i in kept], total_miles, range_miles, mpg)
            except NoFeasiblePlan:
                continue
            plan = [Stop(kept[s.index], s.gallons, s.cost) for s in plan]
            options.append((sum(s.cost for s in plan), plan))
        if not options:
            break
        new_cost, plan = min(options, key=lambda o: o[0])
        if new_cost - cost >= min_saving:
            break
        stops, cost = plan, new_cost
    return stops
