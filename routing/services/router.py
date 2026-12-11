"""Routing provider adapters. Each route request costs exactly one HTTP call.

Providers:
  * osrm (default): public OSRM demo server, no API key.
  * ors: OpenRouteService, requires ORS_API_KEY (free tier).

Responses are cached per (provider, origin, destination), so repeated requests
for the same pair make zero external calls.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache


class RoutingError(Exception):
    """The routing provider failed or returned no usable route."""


@dataclass(frozen=True)
class Point:
    lat: float
    lon: float


@dataclass(frozen=True)
class RouteResult:
    lonlat: np.ndarray  # (N, 2) polyline vertices, [lon, lat]
    distance_miles: float
    duration_seconds: float
    provider: str
    cache_hit: bool
    external_calls: int


_METERS_PER_MILE = 1609.344
_SESSION = requests.Session()


def fetch_route(origin: Point, destination: Point) -> RouteResult:
    cfg = settings.FUEL_ROUTE
    provider = cfg["ROUTING_PROVIDER"]
    key = (
        f"route:{provider}:{origin.lat:.5f},{origin.lon:.5f}:"
        f"{destination.lat:.5f},{destination.lon:.5f}"
    )
    cached = cache.get(key)
    if cached is not None:
        return RouteResult(
            lonlat=cached["lonlat"],
            distance_miles=cached["distance_miles"],
            duration_seconds=cached["duration_seconds"],
            provider=provider,
            cache_hit=True,
            external_calls=0,
        )

    if provider == "ors":
        raw = _fetch_ors(origin, destination)
    elif provider == "osrm":
        raw = _fetch_osrm(origin, destination)
    else:
        raise RoutingError(f"Unknown routing provider: {provider}")

    cache.set(key, raw, cfg["ROUTE_CACHE_SECONDS"])
    return RouteResult(
        lonlat=raw["lonlat"],
        distance_miles=raw["distance_miles"],
        duration_seconds=raw["duration_seconds"],
        provider=provider,
        cache_hit=False,
        external_calls=1,
    )


def _fetch_osrm(origin: Point, destination: Point) -> dict:
    cfg = settings.FUEL_ROUTE
    coords = f"{origin.lon:.6f},{origin.lat:.6f};{destination.lon:.6f},{destination.lat:.6f}"
    url = f"{cfg['OSRM_BASE_URL'].rstrip('/')}/route/v1/driving/{coords}"
    try:
        response = _SESSION.get(
            url,
            params={"overview": "simplified", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"OSRM request failed: {exc}") from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RoutingError(f"OSRM returned no route: {payload.get('code')}")

    route = payload["routes"][0]
    return {
        "lonlat": np.asarray(route["geometry"]["coordinates"], dtype=np.float64),
        "distance_miles": route["distance"] / _METERS_PER_MILE,
        "duration_seconds": float(route["duration"]),
    }


def _fetch_ors(origin: Point, destination: Point) -> dict:
    cfg = settings.FUEL_ROUTE
    if not cfg["ORS_API_KEY"]:
        raise RoutingError("ROUTING_PROVIDER=ors requires ORS_API_KEY")
    url = "https://api.openrouteservice.org/v2/directions/driving-car/geojson"
    body = {"coordinates": [[origin.lon, origin.lat], [destination.lon, destination.lat]]}
    try:
        response = _SESSION.post(
            url,
            json=body,
            headers={
                "Authorization": cfg["ORS_API_KEY"],
                "User-Agent": cfg["HTTP_USER_AGENT"],
            },
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"OpenRouteService request failed: {exc}") from exc

    features = payload.get("features") or []
    if not features:
        raise RoutingError("OpenRouteService returned no route")
    feature = features[0]
    summary = feature["properties"]["summary"]
    return {
        "lonlat": np.asarray(feature["geometry"]["coordinates"], dtype=np.float64),
        "distance_miles": summary["distance"] / _METERS_PER_MILE,
        "duration_seconds": float(summary["duration"]),
    }
