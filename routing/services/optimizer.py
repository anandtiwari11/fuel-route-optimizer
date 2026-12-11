"""Minimum-cost refueling plan for a vehicle with a fixed maximum range.

Model
-----
* The vehicle starts at mile 0 with a full tank (``max_range`` miles of fuel).
* Fuel is bought in units of miles-of-range (1 mile of range = 1/MPG gallon).
* Each station i sells fuel at ``prices[i]`` per gallon, located at ``positions[i]`` miles.
* The tank can never hold more than ``max_range`` miles of fuel.

Algorithm (O(n) after an O(n) "next cheaper station" pass)
----------------------------------------------------------
At the current station i with ``fuel`` miles in the tank:

1. If the destination is reachable on current fuel, stop. Buying more is pointless.
2. Let j be the next station ahead that is strictly cheaper than i.
   If j is within ``max_range``, buy only enough at i to reach j, then move to j.
   Any extra fuel bought at i would cost more than buying it at j.
3. If the destination is within ``max_range``, buy only enough to reach it and stop.
4. Otherwise no cheaper station is reachable, so i is the cheapest fuel for the
   next ``max_range`` miles. Fill the tank here, then move to the cheapest station
   within range (ties go to the farthest one, to minimize stops).

This is the standard optimal "gas station" greedy with a cheaper-station lookahead.
It is verified against an exhaustive dynamic program in the test suite.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

EPS = 1e-9


class InfeasibleRouteError(Exception):
    """Raised when some stretch of the route is longer than the vehicle's range."""


@dataclass(frozen=True)
class Purchase:
    station_index: int
    miles_of_range: float


@dataclass(frozen=True)
class RefuelPlan:
    purchases: list[Purchase]
    total_cost_usd: float
    total_gallons: float


def max_gap(positions: Sequence[float], total_miles: float) -> float:
    """Largest distance the vehicle must cover without any refuel opportunity."""
    points = [0.0, *sorted(positions), total_miles]
    return max(b - a for a, b in zip(points, points[1:]))


def plan_refuels(
    positions: Sequence[float],
    prices: Sequence[float],
    total_miles: float,
    max_range: float,
    mpg: float,
) -> RefuelPlan:
    """Return the cheapest refuel plan for stations at ``positions`` (miles) with ``prices``.

    ``positions`` and ``prices`` must be the same length. Stations outside
    ``[0, total_miles]`` are ignored.
    """
    if len(positions) != len(prices):
        raise ValueError("positions and prices must have the same length")
    if total_miles < 0 or max_range <= 0 or mpg <= 0:
        raise ValueError("total_miles must be >= 0; max_range and mpg must be > 0")

    # Work on stations sorted by position; remember each one's original index.
    order = sorted(
        (idx for idx, pos in enumerate(positions) if 0.0 <= float(pos) <= total_miles),
        key=lambda idx: (float(positions[idx]), float(prices[idx])),
    )
    pos = [float(positions[idx]) for idx in order]
    price = [float(prices[idx]) for idx in order]
    n = len(order)

    if total_miles <= max_range + EPS:
        return RefuelPlan(purchases=[], total_cost_usd=0.0, total_gallons=0.0)

    if max_gap(pos, total_miles) > max_range + EPS:
        raise InfeasibleRouteError("A stretch of the route exceeds the vehicle range")

    next_cheaper = _next_strictly_cheaper(price)

    purchases: list[Purchase] = []  # station_index refers to the sorted list here
    fuel = max_range  # full tank at mile 0
    i = _first_station_index(pos, total_miles, n)
    if i is None:
        # Unreachable: the gap check above already rejects a trip longer than range
        # with no stations.
        raise InfeasibleRouteError("No refuel stations on a route longer than range")
    fuel -= pos[i]  # drive from origin to the first station

    while True:
        remaining = total_miles - pos[i]
        if remaining <= fuel + EPS:
            break  # destination reachable on current fuel

        j = next_cheaper[i]
        if j is not None and pos[j] - pos[i] <= max_range + EPS:
            needed = max(0.0, (pos[j] - pos[i]) - fuel)
            if needed > EPS:
                purchases.append(Purchase(i, needed))
                fuel += needed
            fuel -= pos[j] - pos[i]
            i = j
            continue

        if remaining <= max_range + EPS:
            needed = remaining - fuel
            purchases.append(Purchase(i, needed))
            fuel += needed
            break

        # Fill the tank here, then move to the cheapest station in range.
        fill = max_range - fuel
        if fill > EPS:
            purchases.append(Purchase(i, fill))
        fuel = max_range

        k = _cheapest_in_range(pos, price, i, max_range)
        fuel -= pos[k] - pos[i]
        i = k

    total_cost = 0.0
    total_gallons = 0.0
    for purchase in purchases:
        gallons = purchase.miles_of_range / mpg
        total_gallons += gallons
        total_cost += gallons * price[purchase.station_index]

    # Translate back to the caller's original station indices.
    remapped = [Purchase(order[p.station_index], p.miles_of_range) for p in _merge_same_station(purchases)]
    return RefuelPlan(
        purchases=remapped,
        total_cost_usd=total_cost,
        total_gallons=total_gallons,
    )


def _next_strictly_cheaper(price: Sequence[float]) -> list[int | None]:
    """For each index i, the smallest j > i with price[j] < price[i] (monotonic stack)."""
    result: list[int | None] = [None] * len(price)
    stack: list[int] = []
    for idx, p in enumerate(price):
        while stack and price[stack[-1]] > p:
            result[stack.pop()] = idx
        stack.append(idx)
    return result


def _first_station_index(pos: Sequence[float], total_miles: float, n: int) -> int | None:
    for idx in range(n):
        if pos[idx] <= total_miles + EPS:
            return idx
    return None


def _cheapest_in_range(pos: Sequence[float], price: Sequence[float], i: int, max_range: float) -> int:
    best = i + 1
    limit = pos[i] + max_range + EPS
    for k in range(i + 1, len(pos)):
        if pos[k] > limit:
            break
        if price[k] <= price[best]:
            best = k
    return best


def _merge_same_station(purchases: list[Purchase]) -> list[Purchase]:
    merged: list[Purchase] = []
    for purchase in purchases:
        if merged and merged[-1].station_index == purchase.station_index:
            last = merged.pop()
            merged.append(Purchase(purchase.station_index, last.miles_of_range + purchase.miles_of_range))
        else:
            merged.append(purchase)
    return merged
