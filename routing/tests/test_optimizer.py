import math
import random
import unittest

from routing.services.optimizer import InfeasibleRouteError, plan_refuels

MPG = 10.0


def brute_force_min_cost(positions, prices, total, max_range, mpg=MPG):
    """Exact optimum via dynamic programming over integer miles of fuel.

    Only valid for integer positions and integer max_range, where the optimum is
    also attained with integer purchases.
    """
    nodes = sorted(
        [(0, None)] + [(int(p), float(pr)) for p, pr in zip(positions, prices) if 0 <= p <= total],
        key=lambda n: n[0],
    )
    n = len(nodes)
    best = {(0, max_range): 0.0}  # arrival at origin with full tank, cost 0
    answer = math.inf
    for k in range(n):
        pos_k, price_k = nodes[k]
        for fuel in range(max_range + 1):
            cost = best.get((k, fuel))
            if cost is None:
                continue
            max_buy = 0 if price_k is None else max_range - fuel
            for buy in range(max_buy + 1):
                c = cost + (buy * price_k / mpg if price_k is not None else 0.0)
                f2 = fuel + buy
                if total - pos_k <= f2:
                    answer = min(answer, c)
                for j in range(k + 1, n):
                    d = nodes[j][0] - pos_k
                    if d <= f2:
                        key = (j, f2 - d)
                        if c < best.get(key, math.inf):
                            best[key] = c
    return answer


class PlanRefuelsTests(unittest.TestCase):
    def test_short_trip_needs_no_stops(self):
        plan = plan_refuels([100.0], [3.0], total_miles=450.0, max_range=500.0, mpg=MPG)
        self.assertEqual(plan.purchases, [])
        self.assertEqual(plan.total_cost_usd, 0.0)

    def test_buys_only_enough_to_reach_cheaper_station(self):
        # Full tank at start. Station B at 200 is cheaper, so buy nothing at A (origin
        # station at mile 0), arrive at B with 300 miles of fuel, then buy 200 miles
        # to reach the finish at 700.
        plan = plan_refuels(
            positions=[0.0, 200.0],
            prices=[3.50, 3.00],
            total_miles=700.0,
            max_range=500.0,
            mpg=MPG,
        )
        self.assertAlmostEqual(plan.total_cost_usd, 60.0)  # 20 gal at $3.00
        self.assertEqual(len(plan.purchases), 1)
        self.assertEqual(plan.purchases[0].station_index, 1)

    def test_fills_up_at_cheap_station_before_expensive_one(self):
        # Start full (500). Reach mile 100 with 400 left and top up to 500 at $2.50.
        # The only other station is mile 400 at $4.50, so from there we must buy
        # 300 miles (arriving with 200) to reach the finish at 900.
        # Cost: 100 mi = 10 gal * $2.50 = $25; 300 mi = 30 gal * $4.50 = $135.
        plan = plan_refuels(
            positions=[100.0, 400.0],
            prices=[2.50, 4.50],
            total_miles=900.0,
            max_range=500.0,
            mpg=MPG,
        )
        stops = {p.station_index: p.miles_of_range for p in plan.purchases}
        self.assertAlmostEqual(stops[0], 100.0)
        self.assertAlmostEqual(stops[1], 300.0)
        self.assertAlmostEqual(plan.total_cost_usd, 160.0)

    def test_infeasible_gap_raises(self):
        with self.assertRaises(InfeasibleRouteError):
            plan_refuels([100.0], [3.0], total_miles=1200.0, max_range=500.0, mpg=MPG)

    def test_matches_brute_force_on_random_instances(self):
        rng = random.Random(1234)
        checked = 0
        for _ in range(400):
            total = rng.randint(40, 150)
            max_range = rng.randint(15, 40)
            count = rng.randint(3, 12)
            positions = [rng.randint(0, total) for _ in range(count)]
            prices = [round(rng.uniform(2.0, 5.0), 2) for _ in range(count)]

            expected = brute_force_min_cost(positions, prices, total, max_range)
            try:
                plan = plan_refuels(positions, prices, total, max_range, MPG)
            except InfeasibleRouteError:
                self.assertEqual(expected, math.inf, msg=f"{positions=} {total=} {max_range=}")
                continue

            self.assertAlmostEqual(plan.total_cost_usd, expected, places=6, msg=f"{positions=} {prices=} {total=} {max_range=}")
            checked += 1
        self.assertGreater(checked, 100)

    def test_purchases_never_exceed_tank_and_cover_trip(self):
        rng = random.Random(99)
        for _ in range(200):
            total = rng.randint(600, 2800)
            count = rng.randint(20, 60)
            positions = sorted(rng.uniform(0, total) for _ in range(count))
            prices = [rng.uniform(2.6, 4.2) for _ in range(count)]
            try:
                plan = plan_refuels(positions, prices, total, 500.0, MPG)
            except InfeasibleRouteError:
                continue
            fuel = 500.0
            pos_by_index = {i: p for i, p in enumerate(positions)}
            cursor = 0.0
            purchases_by_pos = sorted(
                ((pos_by_index[p.station_index], p.miles_of_range) for p in plan.purchases)
            )
            for pos, miles in purchases_by_pos:
                fuel -= pos - cursor
                self.assertGreaterEqual(fuel, -1e-6)
                fuel = min(500.0, fuel + miles)
                self.assertLessEqual(fuel, 500.0 + 1e-6)
                cursor = pos
            fuel -= total - cursor
            self.assertGreaterEqual(fuel, -1e-6)


if __name__ == "__main__":
    unittest.main()
