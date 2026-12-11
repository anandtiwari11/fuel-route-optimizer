"""Orchestrates one trip plan: geocode -> route (1 API call) -> corridor -> optimize -> respond."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from django.conf import settings

from routing.services.corridor import find_candidate_stops
from routing.services.geo import cumulative_miles, densify_polyline, to_unit_vectors
from routing.services.geocoder import ResolvedLocation, geocode
from routing.services.optimizer import (
    InfeasibleRouteError,
    Purchase,
    RefuelPlan,
    max_gap,
    plan_refuels,
)
from routing.services.router import RouteResult, fetch_route
from routing.services.stations import StationStore, get_station_store


class TripPlanningError(Exception):
    """No feasible fuel plan exists for the requested trip."""


@dataclass
class PlanContext:
    start: ResolvedLocation
    finish: ResolvedLocation
    route: RouteResult
    corridor_miles_used: float
    candidate_count: int
    timings_ms: dict[str, float] = field(default_factory=dict)


def plan_trip(start_text: str, finish_text: str) -> dict:
    cfg = settings.FUEL_ROUTE
    timings: dict[str, float] = {}
    t0 = time.perf_counter()

    start = geocode(start_text)
    finish = geocode(finish_text)
    timings["geocode_ms"] = _ms(t0)

    t1 = time.perf_counter()
    route = fetch_route(start.point, finish.point)
    timings["routing_ms"] = _ms(t1)

    t2 = time.perf_counter()
    store = get_station_store()
    dense_lonlat = densify_polyline(route.lonlat, max_segment_miles=5.0)
    mileposts = cumulative_miles(dense_lonlat, route.distance_miles)
    route_xyz = to_unit_vectors(dense_lonlat[:, 1], dense_lonlat[:, 0])
    max_range = cfg["MAX_RANGE_MILES"]
    mpg = cfg["MPG"]

    plan = None
    candidates = None
    corridor_used = cfg["CORRIDOR_MILES_STEPS"][-1]
    for corridor in cfg["CORRIDOR_MILES_STEPS"]:
        candidates = find_candidate_stops(store, route_xyz, mileposts, corridor)
        try:
            plan = plan_refuels(
                positions=candidates.mileposts,
                prices=store.prices[candidates.station_indices],
                total_miles=route.distance_miles,
                max_range=max_range,
                mpg=mpg,
            )
            corridor_used = corridor
            break
        except InfeasibleRouteError:
            continue
    timings["corridor_and_optimize_ms"] = _ms(t2)

    if plan is None or candidates is None:
        gap = max_gap(
            candidates.mileposts if candidates is not None else [],
            route.distance_miles,
        )
        raise TripPlanningError(
            "No feasible fuel plan: the largest stretch without a station is "
            f"{gap:.0f} miles (range {max_range:.0f} miles), even with a "
            f"{cfg['CORRIDOR_MILES_STEPS'][-1]:.0f}-mile search corridor."
        )

    ctx = PlanContext(
        start=start,
        finish=finish,
        route=route,
        corridor_miles_used=corridor_used,
        candidate_count=len(candidates.station_indices),
        timings_ms=timings,
    )
    timings["total_ms"] = _ms(t0)
    return _build_response(ctx, store, candidates, plan, start_text, finish_text)


def _build_response(ctx, store: StationStore, candidates, plan: RefuelPlan, start_text, finish_text) -> dict:
    cfg = settings.FUEL_ROUTE
    total_miles = ctx.route.distance_miles
    mpg = cfg["MPG"]

    stops = []
    for order, purchase in enumerate(plan.purchases, start=1):
        stops.append(_stop_payload(order, purchase, store, candidates, mpg))

    route_coords = ctx.route.lonlat.round(6).tolist()
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"kind": "route", "distance_miles": round(total_miles, 2)},
                "geometry": {"type": "LineString", "coordinates": route_coords},
            },
            {
                "type": "Feature",
                "properties": {"kind": "start", "label": ctx.start.label},
                "geometry": {"type": "Point", "coordinates": [ctx.start.point.lon, ctx.start.point.lat]},
            },
            {
                "type": "Feature",
                "properties": {"kind": "finish", "label": ctx.finish.label},
                "geometry": {"type": "Point", "coordinates": [ctx.finish.point.lon, ctx.finish.point.lat]},
            },
            *[
                {
                    "type": "Feature",
                    "properties": {"kind": "fuel_stop", **stop},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [stop["longitude"], stop["latitude"]],
                    },
                }
                for stop in stops
            ],
        ],
    }

    total_gallons_consumed = total_miles / mpg
    return {
        "request": {"start": start_text, "finish": finish_text},
        "start": _location_payload(ctx.start),
        "finish": _location_payload(ctx.finish),
        "route": {
            "distance_miles": round(total_miles, 2),
            "duration_minutes": round(ctx.route.duration_seconds / 60, 1),
            "provider": ctx.route.provider,
        },
        "vehicle": {
            "max_range_miles": cfg["MAX_RANGE_MILES"],
            "mpg": mpg,
            "tank_gallons": cfg["MAX_RANGE_MILES"] / mpg,
        },
        "fuel_stops": stops,
        "fuel_summary": {
            "total_gallons_consumed": round(total_gallons_consumed, 2),
            "total_gallons_purchased": round(plan.total_gallons, 2),
            "total_fuel_cost_usd": round(plan.total_cost_usd, 2),
            "assumptions": [
                f"Vehicle starts with a full {cfg['MAX_RANGE_MILES']:.0f}-mile tank at the start location.",
                f"Fuel economy is {mpg:.0f} MPG.",
                "Only fuel bought at stops on the route is costed; the starting tank is free.",
                "Stop prices are the lowest retail price per truck stop in the provided dataset.",
            ],
        },
        "geojson": geojson,
        "meta": {
            "external_api_calls": ctx.start.external_calls + ctx.finish.external_calls + (0 if ctx.route.cache_hit else 1),
            "route_cache_hit": ctx.route.cache_hit,
            "corridor_miles_used": ctx.corridor_miles_used,
            "candidate_stations": ctx.candidate_count,
            "timings_ms": {k: round(v, 2) for k, v in ctx.timings_ms.items()},
        },
    }


def _stop_payload(order: int, purchase: Purchase, store: StationStore, candidates, mpg: float) -> dict:
    station_index = int(candidates.station_indices[purchase.station_index])
    gallons = purchase.miles_of_range / mpg
    price = float(store.prices[station_index])
    return {
        "order": order,
        "station_id": int(store.ids[station_index]),
        "name": str(store.names[station_index]),
        "address": str(store.addresses[station_index]),
        "city": str(store.cities[station_index]),
        "state": str(store.states[station_index]),
        "latitude": float(store.lat[station_index]),
        "longitude": float(store.lon[station_index]),
        "milepost_miles": round(float(candidates.mileposts[purchase.station_index]), 2),
        "detour_miles": round(float(candidates.detour_miles[purchase.station_index]), 2),
        "price_per_gallon": round(price, 4),
        "gallons_purchased": round(gallons, 2),
        "cost_usd": round(gallons * price, 2),
    }


def _location_payload(loc: ResolvedLocation) -> dict:
    return {
        "label": loc.label,
        "latitude": loc.point.lat,
        "longitude": loc.point.lon,
        "source": loc.source,
    }


def _ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0
