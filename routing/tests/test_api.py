from unittest import mock

import numpy as np
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from routing.models import FuelStation
from routing.services.geo import haversine_miles
from routing.services.places import (
    load_place_index,
    normalize_gazetteer_name,
    normalize_query_city,
    parse_city_state,
)
from routing.services.router import RouteResult
from routing.services.stations import reset_station_store

from django.conf import settings

DALLAS = (32.7767, -96.7970)
DENVER = (39.7392, -104.9903)


def straight_route_lonlat(start, finish, points=400):
    lats = np.linspace(start[0], finish[0], points)
    lons = np.linspace(start[1], finish[1], points)
    return np.column_stack((lons, lats))


def route_result_for(start, finish):
    lonlat = straight_route_lonlat(start, finish)
    distance = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(lonlat[:-1], lonlat[1:]):
        distance += haversine_miles(lat1, lon1, lat2, lon2)
    return RouteResult(
        lonlat=lonlat,
        distance_miles=distance,
        duration_seconds=distance / 55 * 3600,  # 55 mph average
        provider="osrm",
        cache_hit=False,
        external_calls=1,
    )


class PlaceNormalizationTests(TestCase):
    def test_saint_and_st_match(self):
        self.assertEqual(normalize_query_city("SAINT PAUL"), normalize_gazetteer_name("Saint Paul city"))
        self.assertEqual(normalize_query_city("St. Louis"), normalize_gazetteer_name("St. Louis city"))

    def test_city_suffix_is_not_stripped_from_query(self):
        self.assertEqual(normalize_query_city("Oklahoma City"), normalize_gazetteer_name("Oklahoma City city"))

    def test_parse_inputs(self):
        self.assertEqual(parse_city_state("Dallas, TX"), ("Dallas", "TX"))
        self.assertEqual(parse_city_state("Dallas TX"), ("Dallas", "TX"))
        self.assertEqual(parse_city_state("Dallas, Texas"), ("Dallas", "TX"))
        self.assertEqual(parse_city_state("123 Main St, Dallas, TX 75201"), ("Dallas", "TX"))
        self.assertIsNone(parse_city_state("Toronto, ON"))
        self.assertIsNone(parse_city_state("75201"))

    def test_gazetteer_loads_us_places(self):
        index = load_place_index(settings.FUEL_ROUTE["PLACES_PATH"])
        self.assertIn((normalize_gazetteer_name("Dallas city"), "TX"), index)
        self.assertNotIn(("sanjuan", "PR"), index)


class CorridorTests(TestCase):
    def test_corridor_width_controls_candidates(self):
        from routing.services.corridor import find_candidate_stops
        from routing.services.geo import cumulative_miles, to_unit_vectors
        from routing.services.stations import StationStore

        route = straight_route_lonlat(DALLAS, DENVER, points=2000)
        total = haversine_miles(DALLAS[0], DALLAS[1], DENVER[0], DENVER[1])
        mileposts = cumulative_miles(route, total)
        route_xyz = to_unit_vectors(route[:, 1], route[:, 0])

        # Station 0 sits on the route, station 1 is ~30 miles north of it.
        on_route_lat, on_route_lon = route[1000][1], route[1000][0]
        off_lat = on_route_lat + 30 / 69.0
        lat = np.array([on_route_lat, off_lat])
        lon = np.array([on_route_lon, on_route_lon])
        store = StationStore(
            ids=np.array([1, 2]),
            names=np.array(["on", "off"], dtype=object),
            addresses=np.array(["", ""], dtype=object),
            cities=np.array(["", ""], dtype=object),
            states=np.array(["TX", "TX"], dtype=object),
            prices=np.array([3.0, 2.5]),
            lat=lat,
            lon=lon,
            xyz=to_unit_vectors(lat, lon),
        )

        narrow = find_candidate_stops(store, route_xyz, mileposts, corridor_miles=10)
        wide = find_candidate_stops(store, route_xyz, mileposts, corridor_miles=50)
        self.assertEqual(list(narrow.station_indices), [0])
        self.assertEqual(sorted(wide.station_indices), [0, 1])
        # The route is diagonal, so compare against the brute-force nearest vertex.
        brute = min(
            haversine_miles(off_lat, on_route_lon, lat_v, lon_v) for lon_v, lat_v in route
        )
        self.assertAlmostEqual(float(wide.detour_miles[1]), brute, delta=0.5)


class RoutePlanApiTests(TestCase):
    def setUp(self):
        cache.clear()
        reset_station_store()
        FuelStation.objects.all().delete()
        # Stations placed near the straight Dallas -> Denver route.
        fractions = [0.10, 0.25, 0.40, 0.55, 0.70, 0.85]
        prices = [3.40, 2.90, 3.80, 2.70, 3.20, 3.60]
        route = straight_route_lonlat(DALLAS, DENVER, points=500)
        for i, (fraction, price) in enumerate(zip(fractions, prices), start=1):
            idx = int(fraction * (len(route) - 1))
            lon, lat = route[idx]
            FuelStation.objects.create(
                opis_id=i,
                name=f"Stop {i}",
                address=f"I-25, EXIT {i}",
                city="Test",
                state="TX",
                retail_price=price,
                latitude=lat,
                longitude=lon,
            )
        self.client = APIClient()

    def tearDown(self):
        reset_station_store()

    @mock.patch("routing.services.planner.fetch_route")
    def test_plan_returns_map_stops_and_cost(self, fetch_route):
        fetch_route.return_value = route_result_for(DALLAS, DENVER)

        response = self.client.post(
            "/api/v1/route/",
            {"start": "Dallas, TX", "finish": "Denver, CO"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertGreater(body["route"]["distance_miles"], 600)
        self.assertEqual(body["meta"]["external_api_calls"], 1)
        self.assertEqual(body["geojson"]["type"], "FeatureCollection")
        self.assertTrue(body["fuel_stops"])
        total = sum(stop["cost_usd"] for stop in body["fuel_stops"])
        self.assertAlmostEqual(body["fuel_summary"]["total_fuel_cost_usd"], round(total, 2), places=1)
        for stop in body["fuel_stops"]:
            self.assertLessEqual(stop["gallons_purchased"], 50.0 + 1e-6)

        # The plan is retrievable and has a map page.
        result_id = body["result_id"]
        detail = self.client.get(f"/api/v1/route/{result_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["result_id"], result_id)
        self.assertIn("map", detail.json()["links"])
        map_response = self.client.get(f"/api/v1/route/{result_id}/map/")
        self.assertEqual(map_response.status_code, 200)
        self.assertContains(map_response, "leaflet")

    @mock.patch("routing.services.planner.fetch_route")
    def test_second_request_uses_route_cache(self, fetch_route):
        fetch_route.return_value = route_result_for(DALLAS, DENVER)
        self.client.post("/api/v1/route/", {"start": "Dallas, TX", "finish": "Denver, CO"}, format="json")
        self.assertEqual(fetch_route.call_count, 1)

    def test_same_start_and_finish_rejected(self):
        response = self.client.post(
            "/api/v1/route/", {"start": "Dallas, TX", "finish": "dallas, tx"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_missing_fields_rejected(self):
        response = self.client.post("/api/v1/route/", {"start": "Dallas, TX"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_unknown_result_id_returns_404(self):
        response = self.client.get("/api/v1/route/doesnotexist/")
        self.assertEqual(response.status_code, 404)
